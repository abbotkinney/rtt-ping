import os
import tempfile
import level1_rf_daemon as rf

META = {"sf": 8, "snr_db": 0.0, "cfo_hz": 0.0, "start": 0}

def test_authenticated_frame_round_trip():
    key = os.urandom(32)
    with tempfile.TemporaryDirectory() as d:
        tx = rf.Mac(key, os.path.join(d, "tx.json"), 1)
        rx = rf.Mac(key, os.path.join(d, "rx.json"), 2)
        frame = tx.seal(bytes([1, 2, 3, 4]))
        result = rx.accept(frame, META)
        assert result["status"] == "ok"
        assert result["payload"] == "01020304"

def test_replay_is_rejected():
    key = os.urandom(32)
    with tempfile.TemporaryDirectory() as d:
        tx = rf.Mac(key, os.path.join(d, "tx.json"), 1)
        rx = rf.Mac(key, os.path.join(d, "rx.json"), 2)
        frame = tx.seal(bytes([1, 2, 3, 4]))
        assert rx.accept(frame, META)["status"] == "ok"
        assert rx.accept(frame, META)["status"] == "replay"

def test_tampered_frame_is_rejected():
    key = os.urandom(32)
    with tempfile.TemporaryDirectory() as d:
        tx = rf.Mac(key, os.path.join(d, "tx.json"), 1)
        rx = rf.Mac(key, os.path.join(d, "rx.json"), 2)
        frame = bytearray(tx.seal(bytes([1, 2, 3, 4])))
        frame[6] ^= 0x80
        assert rx.accept(bytes(frame), META) is None
