"""Recognition/decoding MCP for baseband IQ using the canonical PHY decoder."""
from __future__ import annotations
import base64, os, sys, tempfile
from pathlib import Path
from mcp.server.fastmcp import FastMCP

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import level1_rf_daemon as rf
from .evidence import store_artifact, evidence_summary

mcp = FastMCP("rtt-ping-recognition-decoder")

@mcp.tool()
def inspect_iq(iq_base64: str, sample_rate_hz: int = rf.BW,
               sample_format: str = "complex64_le", origin: str = "synthetic",
               key_hex: str = "", receiver_node_id: int = 255) -> dict:
    """Inspect/decode supplied IQ. Requires the shared 32-byte MAC key to authenticate frames.

    Input IQ is interleaved complex64 baseband samples, base64 encoded. This does not
    perform RF tuning or claim to identify arbitrary chirp systems.
    """
    if sample_format != "complex64_le":
        raise ValueError("only complex64_le is supported in this first increment")
    if sample_rate_hz != rf.BW:
        raise ValueError(f"sample_rate_hz must be {rf.BW} for the current decoder")
    raw = base64.b64decode(iq_base64, validate=True)
    if len(raw) == 0 or len(raw) % 8:
        raise ValueError("IQ bytes must be a non-empty multiple of 8")
    samples = __import__("numpy").frombuffer(raw, dtype="<c8").astype("complex64", copy=False)
    record = store_artifact("iq_input", origin, {"sample_format": sample_format,
        "sample_rate_hz": sample_rate_hz, "sample_count": int(len(samples)),
        "decoder": "rf-engine/level1_rf_daemon.py:try_decode"}, raw)
    if len(key_hex) == 0:
        return {"evidence": evidence_summary(record), "classification": "iq_received_not_decoded",
                "reason": "A 32-byte MAC key is required to authenticate and accept decoded frames.",
                "candidate_protocol": "RTT-Ping PHY candidate only; not confirmed"}
    key = bytes.fromhex(key_hex)
    if len(key) != 32:
        raise ValueError("key_hex must encode exactly 32 bytes")
    if not 0 <= receiver_node_id <= 255:
        raise ValueError("receiver_node_id must be one byte")
    with tempfile.TemporaryDirectory() as d:
        mac = rf.Mac(key, os.path.join(d, "rx-state.json"), receiver_node_id)
        events = rf.decode_stream(samples, mac.accept)
    accepted = [e for e in events if e.get("status") == "ok"]
    return {"evidence": evidence_summary(record), "classification": "authenticated_frames_found" if accepted else "no_authenticated_frames",
            "frames": accepted, "candidate_count": len(events),
            "confidence_note": "A frame is reported only when PHY detection and ChaCha20-Poly1305 authentication both succeed. No detection is not proof that the signal is not a chirp."}

if __name__ == "__main__":
    mcp.run()
