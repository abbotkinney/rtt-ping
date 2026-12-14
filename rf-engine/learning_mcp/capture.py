"""Receive-only IQ capture intake and normalization MCP."""
from __future__ import annotations
import base64, hashlib, sys
from pathlib import Path
import numpy as np
from mcp.server.fastmcp import FastMCP
ENGINE=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ENGINE))
import level1_rf_daemon as rf
from .evidence import store_artifact,evidence_summary
mcp=FastMCP("rtt-ping-capture-intake")

@mcp.tool()
def ingest_capture(iq_base64: str, sample_format: str, sample_rate_hz: int,
                   center_frequency_hz: float = 0.0, source_description: str = "unspecified receiver") -> dict:
    """Preserve a real CU8/CS8/CF32 capture and derive 125 kHz complex64 IQ for the decoder.

    This is file intake only: it does not connect to a radio, tune hardware, or assert
    that the supplied metadata is correct. Input must already be centered on the signal.
    """
    if sample_format not in ("cu8","cs8","cf32"):
        raise ValueError("sample_format must be cu8, cs8, or cf32")
    if not isinstance(sample_rate_hz,int) or sample_rate_hz < rf.BW or sample_rate_hz % rf.BW:
        raise ValueError(f"sample_rate_hz must be an integer multiple of {rf.BW}")
    raw=base64.b64decode(iq_base64,validate=True)
    width=8 if sample_format=="cf32" else 2
    if not raw or len(raw)%width:
        raise ValueError(f"capture must be non-empty and aligned to {width}-byte complex samples")
    original=store_artifact("iq_capture", "captured", {
        "sample_format":sample_format,"sample_rate_hz":sample_rate_hz,
        "center_frequency_hz":center_frequency_hz,"source_description":source_description,
        "sample_count":len(raw)//width,
        "capture_note":"User-supplied capture bytes and metadata; not independently hardware-verified."
    },raw)
    samples=rf.to_complex(raw,sample_format)
    decimator=rf.Decimator(sample_rate_hz)
    normalized=decimator.push(samples).astype("<c8",copy=False)
    if len(normalized)==0:
        raise ValueError("capture is too short to produce normalized samples")
    derived_bytes=normalized.tobytes()
    derived=store_artifact("normalized_iq","derived",{
        "derived_from_artifact_id":original["artifact_id"],
        "input_sample_format":sample_format,"input_sample_rate_hz":sample_rate_hz,
        "sample_format":"complex64_le","sample_rate_hz":rf.BW,
        "sample_count":int(len(normalized)),"decimator":"level1_rf_daemon.py:Decimator",
        "center_frequency_hz":center_frequency_hz,
        "normalization_note":"Integer-ratio low-pass decimation only; no frequency translation or carrier correction."
    },derived_bytes)
    return {"captured_evidence":evidence_summary(original),
            "derived_evidence":evidence_summary(derived),
            "normalized_sample_format":"complex64_le","normalized_sample_rate_hz":rf.BW,
            "normalized_sample_count":len(normalized),
            "normalized_iq_base64":base64.b64encode(derived_bytes).decode("ascii"),
            "sha256_normalized_iq":hashlib.sha256(derived_bytes).hexdigest(),
            "decoder_ready":True}

if __name__=="__main__": mcp.run()
