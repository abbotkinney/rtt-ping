import os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT.parent))
import level1_rf_daemon as rf
from learning_mcp.challenge import run_round_trip
def test_current_phy_modulation_is_deterministic():
    frame=bytes(range(rf.FRAME_LEN)); a=rf.modulate(frame,8); b=rf.modulate(frame,8)
    assert a.dtype==b.dtype and (a==b).all()
    assert len(a)==8*(1<<8)+2*(1<<8)+(1<<8)+rf.n_symbols(8)*(1<<8)
def test_evidence_provenance_and_integrity(tmp_path,monkeypatch):
    import learning_mcp.evidence as ev
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    rec=ev.store_artifact("iq","synthetic",{"sample_rate_hz":rf.BW},b"test")
    assert rec["origin"]=="synthetic" and ev.verify_artifact(rec["artifact_id"])["payload_valid"]
    (tmp_path/rec["data_file"]).write_bytes(b"tampered")
    assert ev.verify_artifact(rec["artifact_id"])["payload_valid"] is False
def test_invalid_provenance_rejected(tmp_path,monkeypatch):
    import learning_mcp.evidence as ev
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    try: ev.store_artifact("iq","official",{},b"x")
    except ValueError: pass
    else: raise AssertionError("unknown provenance accepted")
def test_evidence_listing_filters(tmp_path,monkeypatch):
    import learning_mcp.evidence as ev
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    rec=ev.store_artifact("iq_capture","captured",{},b"raw")
    assert ev.list_artifacts(origin="captured")[0]["artifact_id"]==rec["artifact_id"]
def test_existing_phy_round_trip():
    import tempfile
    key=os.urandom(32)
    with tempfile.TemporaryDirectory() as d:
        tx=rf.Mac(key,os.path.join(d,"tx"),1); rx=rf.Mac(key,os.path.join(d,"rx"),2)
        payload=bytes([1,0xa5,0x5a,0xc3]); frame=tx.seal(payload)
        decoded=rf.decode_stream(rf.modulate(frame,8),rx.accept)
        assert len(decoded)==1 and decoded[0]["status"]=="ok" and decoded[0]["payload"]==payload.hex()
def test_challenge_loop_records_authenticated_round_trip(tmp_path,monkeypatch):
    import learning_mcp.evidence as ev
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    result=run_round_trip(seed=19)
    assert result["passed"] and result["recovered_payload_hex"]=="01a55ac3"
    assert result["evidence"]["origin"]=="synthetic"
    assert ev.verify_artifact(result["evidence"]["artifact_id"])["payload_valid"]
def test_challenge_seed_reproducible(tmp_path,monkeypatch):
    import learning_mcp.evidence as ev
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    a=run_round_trip(seed=23); b=run_round_trip(seed=23)
    assert a["passed"] and b["passed"]
    assert a["recovered_payload_hex"]==b["recovered_payload_hex"]

def test_benchmark_matrix_records_sweep_results(tmp_path,monkeypatch):
    import learning_mcp.evidence as ev
    from learning_mcp.challenge import benchmark_matrix
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    result=benchmark_matrix(spreading_factors=[8],snr_points_db=[20.0],trials_per_point=1,seed=91)
    assert result["simulation_only"] and result["total_trials"]==1
    assert result["results"][0]["passed"]==1
    assert len(ev.list_artifacts(kind="round_trip_challenge"))==1

def test_capture_intake_preserves_original_and_derives_decoder_iq(tmp_path,monkeypatch):
    import base64
    import learning_mcp.evidence as ev
    from learning_mcp.capture import ingest_capture
    monkeypatch.setattr(ev,"ROOT",tmp_path)
    raw=bytes([128,128])*4096
    result=ingest_capture(base64.b64encode(raw).decode(),"cu8",250000,center_frequency_hz=903900000.0)
    assert result["decoder_ready"] is True
    assert result["normalized_sample_rate_hz"]==rf.BW
    assert result["captured_evidence"]["origin"]=="captured"
    assert result["derived_evidence"]["origin"]=="derived"
    assert ev.verify_artifact(result["captured_evidence"]["artifact_id"])["payload_valid"]
    assert ev.verify_artifact(result["derived_evidence"]["artifact_id"])["payload_valid"]
