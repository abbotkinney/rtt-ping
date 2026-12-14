import base64, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
import level1_rf_daemon as rf
from learning_mcp.evidence import store_artifact


def test_current_phy_modulation_is_deterministic():
    frame = bytes(range(rf.FRAME_LEN))
    a = rf.modulate(frame, 8)
    b = rf.modulate(frame, 8)
    assert a.dtype == b.dtype
    assert (a == b).all()
    assert len(a) == 8 * (1 << 8) + 2 * (1 << 8) + (1 << 8) + rf.n_symbols(8) * (1 << 8)


def test_evidence_keeps_synthetic_provenance(tmp_path, monkeypatch):
    monkeypatch.setenv("RTTPING_CORPUS", str(tmp_path))
    import learning_mcp.evidence as evidence
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    rec = evidence.store_artifact("baseband_iq", "synthetic", {"sample_rate_hz": rf.BW}, b"test")
    assert rec["origin"] == "synthetic"
    assert rec["sha256"]
    assert (tmp_path / rec["data_file"]).read_bytes() == b"test"


def test_invalid_provenance_is_rejected(tmp_path, monkeypatch):
    import learning_mcp.evidence as evidence
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    try:
        evidence.store_artifact("iq", "official", {}, b"x")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown provenance must not be accepted")


def test_synthetic_phy_round_trip_through_authenticated_decoder(tmp_path):
    key = os.urandom(32)
    tx = rf.Mac(key, str(tmp_path / "tx.json"), 1)
    rx = rf.Mac(key, str(tmp_path / "rx.json"), 2)
    payload = bytes([1, 0xA5, 0x5A, 0xC3])
    frame = tx.seal(payload)
    iq = rf.modulate(frame, 8)
    decoded = rf.decode_stream(iq, rx.accept)
    assert len(decoded) == 1
    assert decoded[0]["status"] == "ok"
    assert decoded[0]["payload"] == payload.hex()
