"""Encoding-path MCP. Uses level1_rf_daemon as the sole PHY implementation."""
from __future__ import annotations
import base64, hashlib, sys
from pathlib import Path
from mcp.server.fastmcp import FastMCP

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import level1_rf_daemon as rf
from .evidence import store_artifact, evidence_summary

mcp = FastMCP("rtt-ping-encoding-learner")

@mcp.tool()
def encode_frame(frame_hex: str, spreading_factor: int = 8, origin: str = "synthetic") -> dict:
    """Modulate one existing 25-byte RTT-Ping MAC frame into complex64 baseband IQ.

    The frame must already be formed by the canonical MAC layer. Synthetic is the
    default provenance; use captured only for data genuinely captured from hardware.
    """
    if spreading_factor not in (8, 9, 10, 11, 12):
        raise ValueError("spreading_factor must be 8 through 12")
    frame = bytes.fromhex(frame_hex)
    if len(frame) != rf.FRAME_LEN:
        raise ValueError(f"frame must be exactly {rf.FRAME_LEN} bytes")
    samples = rf.modulate(frame, spreading_factor).astype("<c8", copy=False)
    raw = samples.tobytes()
    record = store_artifact("baseband_iq", origin, {
        "sample_format": "complex64_le", "sample_rate_hz": rf.BW,
        "bandwidth_hz": rf.BW, "spreading_factor": spreading_factor,
        "frame_hex": frame.hex(), "sample_count": int(len(samples)),
        "generator": "rf-engine/level1_rf_daemon.py:modulate",
        "synthetic_warning": "This is a software-generated baseband artifact, not an RF capture." if origin == "synthetic" else None,
    }, raw)
    return {"evidence": evidence_summary(record), "sample_count": len(samples),
            "sample_format": "complex64_le", "sample_rate_hz": rf.BW,
            "iq_base64": base64.b64encode(raw).decode("ascii"),
            "sha256_iq": hashlib.sha256(raw).hexdigest()}

@mcp.tool()
def explain_frame_layout(frame_hex: str) -> dict:
    """Describe the current 25-byte MAC frame fields without changing the wire format."""
    frame = bytes.fromhex(frame_hex)
    if len(frame) != rf.FRAME_LEN:
        raise ValueError(f"frame must be exactly {rf.FRAME_LEN} bytes")
    return {"frame_length": len(frame), "node_id_hex": frame[:1].hex(),
            "counter_u32_be": int.from_bytes(frame[1:5], "big"),
            "ciphertext_and_tag_hex": frame[5:].hex(),
            "note": "The 4-byte plaintext is encrypted inside the 20-byte AEAD output; this tool does not infer it."}

if __name__ == "__main__":
    mcp.run()
