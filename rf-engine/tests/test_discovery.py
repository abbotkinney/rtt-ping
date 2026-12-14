import base64
import numpy as np
from learning_mcp.discovery import discover, _chirp_reference


def test_discovery_detects_repeated_up_chirps_without_claiming_protocol():
    sf = 8
    symbol = _chirp_reference(sf, "up")
    iq = np.tile(symbol, 6).astype(np.complex64)
    result = discover(iq, 125000.0)
    assert result["chirp_like_signal_detected"] is True
    assert result["protocol_identified"] is False
    assert any(c["detected"] and c["spreading_factor_hypothesis"] == sf
               and c["direction_hypothesis"] == "up" for c in result["candidates"])


def test_discovery_detects_down_chirp():
    sf = 9
    iq = np.tile(_chirp_reference(sf, "down"), 4).astype(np.complex64)
    result = discover(iq, 125000.0)
    assert any(c["detected"] and c["spreading_factor_hypothesis"] == sf
               and c["direction_hypothesis"] == "down" for c in result["candidates"])


def test_noise_does_not_force_protocol_classification():
    rng = np.random.default_rng(77)
    iq = (rng.standard_normal(8192) + 1j*rng.standard_normal(8192)).astype(np.complex64)
    result = discover(iq, 125000.0)
    assert result["protocol_identified"] is False
    assert result["classification"] in ("candidate_chirp", "no_confident_chirp_candidate")


def test_analyze_iq_saves_caller_declared_provenance(tmp_path, monkeypatch):
    import learning_mcp.evidence as evidence
    from learning_mcp.discovery import analyze_iq
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    iq = np.tile(_chirp_reference(8, "up"), 4).astype("<c8")
    result = analyze_iq(base64.b64encode(iq.tobytes()).decode(), source_origin="synthetic")
    assert result["evidence"]["origin"] == "synthetic"
    assert result["source_origin_is_caller_declared"] is True
    assert evidence.verify_artifact(result["evidence"]["artifact_id"])["payload_valid"]
