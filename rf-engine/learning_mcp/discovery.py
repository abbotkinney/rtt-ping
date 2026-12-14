"""Conservative, protocol-agnostic chirp discovery over complex64 baseband IQ.

This is a signal-shape detector, not a LoRa decoder or protocol classifier.
It searches for windows that become spectrally concentrated after dechirping
with candidate quadratic chirp references. All matches are hypotheses.
"""
from __future__ import annotations

import base64
import hashlib
import math
import sys
from pathlib import Path

import numpy as np
from mcp.server.fastmcp import FastMCP

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import level1_rf_daemon as rf
from .evidence import evidence_summary, store_artifact, verify_artifact

mcp = FastMCP("rtt-ping-chirp-discovery")
MIN_SF, MAX_SF = 5, 14
MAX_IQ_BYTES = 32 * 1024 * 1024


def _decode_iq(iq_base64: str) -> tuple[np.ndarray, bytes]:
    try:
        raw = base64.b64decode(iq_base64, validate=True)
    except Exception as exc:
        raise ValueError("iq_base64 must be valid base64") from exc
    if not raw or len(raw) > MAX_IQ_BYTES:
        raise ValueError("IQ payload must be non-empty and at most 32 MiB")
    if len(raw) % 8:
        raise ValueError("complex64 IQ payload length must be divisible by 8")
    x = np.frombuffer(raw, dtype="<c8").astype(np.complex64, copy=False)
    if not np.isfinite(x.real).all() or not np.isfinite(x.imag).all():
        raise ValueError("IQ contains NaN or infinite samples")
    return x, raw


def _chirp_reference(sf: int, direction: str) -> np.ndarray:
    n = np.arange(1 << sf)
    ref = np.exp(1j * (np.pi * n * n / (1 << sf) - np.pi * n)).astype(np.complex64)
    return ref if direction == "up" else np.conj(ref)


def _bandwidth_estimate(x: np.ndarray, sample_rate_hz: float) -> dict:
    # Occupied bandwidth estimate from a bounded periodogram. It is descriptive,
    # not a calibrated measurement of the transmitter's configured bandwidth.
    n = min(len(x), 65536)
    if n < 32:
        return {"occupied_99pct_hz": None, "method": "insufficient_samples"}
    window = np.hanning(n)
    spectrum = np.abs(np.fft.fftshift(np.fft.fft(x[:n] * window))) ** 2
    total = float(spectrum.sum())
    if total <= 0:
        return {"occupied_99pct_hz": 0.0, "method": "periodogram_99pct_energy"}
    order = np.argsort(spectrum)[::-1]
    cumulative = np.cumsum(spectrum[order])
    chosen = order[:int(np.searchsorted(cumulative, 0.99 * total)) + 1]
    occupied = float(len(chosen) * sample_rate_hz / n)
    return {"occupied_99pct_hz": min(occupied, sample_rate_hz),
            "method": "periodogram_99pct_energy"}


def discover(x: np.ndarray, sample_rate_hz: float, max_candidates: int = 5) -> dict:
    if not math.isfinite(sample_rate_hz) or not 1 <= sample_rate_hz <= 100_000_000:
        raise ValueError("sample_rate_hz must be finite and between 1 and 100000000")
    if not 1 <= max_candidates <= 10:
        raise ValueError("max_candidates must be between 1 and 10")
    if len(x) < (1 << MIN_SF):
        raise ValueError(f"at least {1 << MIN_SF} complex samples are required")

    candidates = []
    for sf in range(MIN_SF, MAX_SF + 1):
        n = 1 << sf
        if len(x) < n:
            continue
        # Non-overlapping symbol windows reduce duplicate evidence and make
        # the bin sequence easier to interpret.
        count = min(len(x) // n, 128)
        if count < 1:
            continue
        starts = np.linspace(0, len(x) - n, count, dtype=int) if len(x) // n > count else np.arange(count) * n
        for direction in ("up", "down"):
            ref = np.conj(_chirp_reference(sf, direction))
            fractions, ratios, bins = [], [], []
            for start in starts:
                segment = x[start:start + n]
                if len(segment) != n:
                    continue
                power = np.abs(np.fft.fft(segment * ref)) ** 2
                total = float(power.sum()) + 1e-30
                peak = int(np.argmax(power))
                fractions.append(float(power[peak] / total))
                ratios.append(float(power[peak] / (np.median(power) + 1e-30)))
                bins.append(peak)
            if not fractions:
                continue
            modal = max(bins.count(k) for k in set(bins)) / len(bins)
            concentration = float(np.median(fractions))
            peak_ratio = float(np.median(ratios))
            # Conservative threshold suppresses ordinary noise-like windows.
            detected = concentration >= 0.12 and peak_ratio >= 8.0
            candidates.append({
                "family_hypothesis": "linear_frequency_chirp",
                "spreading_factor_hypothesis": sf,
                "samples_per_symbol_hypothesis": n,
                "direction_hypothesis": direction,
                "windows_examined": len(fractions),
                "median_dechirped_peak_fraction": round(concentration, 5),
                "median_peak_to_median_power": round(peak_ratio, 2),
                "dominant_bin_consistency": round(float(modal), 4),
                "dominant_dechirped_bin_median": int(np.median(bins)),
                "dechirped_bin_hz": round(sample_rate_hz / n, 4),
                "detected": bool(detected),
                "confidence": round(min(0.99, max(0.0, (concentration - 0.03) / 0.5)), 3),
                "interpretation": "candidate waveform resemblance only; not protocol identification"
            })
    candidates.sort(key=lambda c: (c["detected"], c["median_dechirped_peak_fraction"],
                                  c["dominant_bin_consistency"]), reverse=True)
    detected = [c for c in candidates if c["detected"]]
    return {
        "detector": "quadratic_chirp_dechirp_v1",
        "sample_count": int(len(x)),
        "sample_rate_hz": sample_rate_hz,
        "bandwidth_estimate": _bandwidth_estimate(x, sample_rate_hz),
        "chirp_like_signal_detected": bool(detected),
        "classification": "candidate_chirp" if detected else "no_confident_chirp_candidate",
        "protocol_identified": False,
        "protocol_note": "No protocol is assigned by this detector. RTT-Ping/LoRa compatibility requires separate framing and PHY verification.",
        "candidates": candidates[:max_candidates],
        "limitations": [
            "Assumes complex baseband IQ with a known sample rate.",
            "Searches quadratic up/down chirps with power-of-two symbol lengths SF5-SF14.",
            "Does not tune, frequency-shift, synchronize, decode payloads, estimate a calibrated RF bandwidth, or authenticate frames.",
            "Strong tones, interference, clipping, partial symbols and multipath can create misleading candidates.",
            "Candidate scores are heuristic and are not calibrated probabilities."
        ]
    }


@mcp.tool()
def analyze_iq(iq_base64: str, sample_rate_hz: float = 125000.0,
               source_origin: str = "derived", max_candidates: int = 5) -> dict:
    """Analyze complex64 little-endian IQ and save a provenance-labelled observation.

    source_origin is the caller's declaration (synthetic, captured, or derived);
    the tool cannot independently verify hardware provenance.
    """
    if source_origin not in ("synthetic", "captured", "derived"):
        raise ValueError("source_origin must be synthetic, captured, or derived")
    x, raw = _decode_iq(iq_base64)
    result = discover(x, float(sample_rate_hz), max_candidates)
    rec = store_artifact("chirp_discovery_observation", source_origin, {
        "detector": result["detector"], "sample_rate_hz": float(sample_rate_hz),
        "sample_count": int(len(x)), "sha256_input_iq": hashlib.sha256(raw).hexdigest(),
        "chirp_like_signal_detected": result["chirp_like_signal_detected"],
        "protocol_identified": False,
        "provenance_note": "Origin is caller-declared and is not independently hardware-verified."
    }, raw)
    result["evidence"] = evidence_summary(rec)
    result["source_origin_is_caller_declared"] = True
    return result


@mcp.tool()
def verify_discovery_evidence(artifact_id: str) -> dict:
    """Verify the stored IQ payload for a discovery observation."""
    return verify_artifact(artifact_id)


@mcp.tool()
def inspect_known_profile(iq_base64: str, sample_rate_hz: float = 125000.0) -> dict:
    """Compare IQ against RTT-Ping's existing chirp symbol template as a hypothesis only."""
    x, _ = _decode_iq(iq_base64)
    result = discover(x, float(sample_rate_hz), 10)
    matches = [c for c in result["candidates"]
               if c["detected"] and c["spreading_factor_hypothesis"] in (8, 9, 10, 11, 12)]
    return {
        "profile": "rtt_ping_current_quadratic_chirp_template",
        "candidate_match": bool(matches),
        "matching_hypotheses": matches,
        "verified_rtt_ping_frame": False,
        "verification_requirement": "A complete canonical PHY decode plus successful MAC authentication is required.",
        "warning": "Template resemblance is not proof of RTT-Ping, LoRa, device identity, or message contents."
    }


if __name__ == "__main__":
    mcp.run()
