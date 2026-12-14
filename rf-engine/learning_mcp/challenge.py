"""Offline encoder/decoder challenge loop and shared corpus MCP."""
from __future__ import annotations
import os,sys,tempfile
from pathlib import Path
import numpy as np
from mcp.server.fastmcp import FastMCP
ENGINE=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ENGINE))
import level1_rf_daemon as rf
from .evidence import store_artifact,evidence_summary,list_artifacts,verify_artifact
mcp=FastMCP("rtt-ping-learning-challenge")
def _channel(samples,snr_db,cfo_bins,seed):
    rng=np.random.default_rng(seed); lead=int(rng.integers(256,2048))
    power=10.0**(-snr_db/10.0)
    out=(rng.standard_normal(lead+len(samples)+2048)+1j*rng.standard_normal(lead+len(samples)+2048))*np.sqrt(power/2)
    n=np.arange(len(samples)); phase=rng.uniform(-np.pi,np.pi)
    out[lead:lead+len(samples)]+=samples*np.exp(1j*(2*np.pi*cfo_bins*n/(1<<rf.BASE_SF)+phase))
    return out.astype(np.complex64)
@mcp.tool()
def run_round_trip(payload_hex="01a55ac3",spreading_factor=8,snr_db=20.0,cfo_bins=0.0,seed=7):
    """Generate a frame, modulate, simulate channel impairments, decode and authenticate; save synthetic evidence."""
    payload=bytes.fromhex(payload_hex)
    if len(payload)!=4: raise ValueError("payload_hex must encode exactly four bytes")
    if spreading_factor not in (8,9,10,11,12): raise ValueError("spreading_factor must be 8 through 12")
    if not -5<=snr_db<=50: raise ValueError("snr_db must be between -5 and 50")
    if not -64<=cfo_bins<=64: raise ValueError("cfo_bins must be between -64 and 64")
    if not 0<=seed<=2**32-1: raise ValueError("seed must be unsigned 32-bit")
    key=bytes((i*29+seed)&255 for i in range(32))
    with tempfile.TemporaryDirectory() as d:
        tx=rf.Mac(key,os.path.join(d,"tx.json"),1); rx=rf.Mac(key,os.path.join(d,"rx.json"),2)
        frame=tx.seal(payload); clean=rf.modulate(frame,spreading_factor)
        iq=_channel(clean,snr_db,cfo_bins,seed); events=rf.decode_stream(iq,rx.accept)
    accepted=[e for e in events if e.get("status")=="ok"]
    recovered=accepted[0].get("payload") if accepted else None
    passed=recovered==payload.hex(); raw=iq.astype("<c8",copy=False).tobytes()
    rec=store_artifact("round_trip_challenge","synthetic",{"payload_hex":payload.hex(),"frame_hex":frame.hex(),"spreading_factor":spreading_factor,"sample_rate_hz":rf.BW,"sample_format":"complex64_le","sample_count":int(len(iq)),"snr_db":snr_db,"cfo_bins":cfo_bins,"seed":seed,"encoder":"level1_rf_daemon.py:modulate","decoder":"level1_rf_daemon.py:decode_stream","accepted_frame_count":len(accepted),"recovered_payload_hex":recovered,"round_trip_passed":passed,"provenance_note":"Synthetic software channel; not an RF capture."},raw)
    return {"passed":passed,"expected_payload_hex":payload.hex(),"recovered_payload_hex":recovered,"candidate_count":len(events),"accepted_frame_count":len(accepted),"evidence":evidence_summary(rec)}
@mcp.tool()
def search_evidence(kind="",origin="",limit=50):
    """List evidence manifests filtered by kind and/or provenance."""
    return list_artifacts(kind,origin,limit)
@mcp.tool()
def verify_evidence(artifact_id):
    """Verify a corpus artifact payload against its SHA-256 manifest."""
    return verify_artifact(artifact_id)
if __name__=="__main__": mcp.run()
