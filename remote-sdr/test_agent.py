import pytest
from fastapi.testclient import TestClient

import agent

client = TestClient(agent.app)


def auth():
    return {"Authorization": "Bearer agent-test-token"}


def configure(monkeypatch, tmp_path, *, allow=False, authorized=False):
    key = tmp_path / "rf.key"
    key.write_bytes(b"x" * 32)
    monkeypatch.setenv("RTTPING_AGENT_TOKEN", "agent-test-token")
    monkeypatch.setenv("RTTPING_RTL", "10.8.0.20:1234")
    monkeypatch.setenv("RTTPING_FREQ_HZ", "903900000")
    monkeypatch.setenv("RTTPING_KEY_FILE", str(key))
    monkeypatch.setenv("RTTPING_ALLOW_TX", str(allow).lower())
    monkeypatch.setenv("RTTPING_TX_AUTHORIZED", str(authorized).lower())


def test_capabilities_require_auth(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    assert client.get("/v1/radio/capabilities").status_code == 401
    response = client.get("/v1/radio/capabilities", headers=auth())
    assert response.status_code == 200
    assert response.json()["rx"] is True
    assert response.json()["tx"] is False
    assert response.json()["iq_stream"] is False


def test_transmit_stays_disabled_without_both_operator_flags(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path, allow=True, authorized=False)
    monkeypatch.setattr(agent.shutil, "which", lambda _: "/usr/bin/hackrf_transfer")
    response = client.get("/v1/radio/capabilities", headers=auth())
    assert response.json()["tx"] is False


def test_ping_is_denied_when_transmit_disabled(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    response = client.post("/v1/radio/tests/ping", json={"sf": 8}, headers=auth())
    assert response.status_code == 403

def test_ping_invokes_fixed_rf_engine_command(monkeypatch, tmp_path):
    import asyncio

    configure(monkeypatch, tmp_path, allow=True, authorized=True)
    monkeypatch.setattr(agent.shutil, "which", lambda _: "/usr/bin/hackrf_transfer")

    class FakeProcess:
        returncode = 0
        async def communicate(self):
            return b'{"returned":true,"rtt_ms":12.5,"sf":8}\\n', b""

    async def fake_exec(*args, **kwargs):
        assert args[0] == agent.sys.executable
        assert str(agent.RF_ENGINE) in args
        assert "--rtl" in args and "10.8.0.20:1234" in args
        assert "--freq" in args and "903900000" in args
        assert "--sf" in args and "8" in args
        assert "--count" in args and "1" in args
        return FakeProcess()

    monkeypatch.setattr(agent.asyncio, "create_subprocess_exec", fake_exec)
    response = client.post("/v1/radio/tests/ping", json={"sf": 8, "timeout_s": 6},
                           headers=auth())
    assert response.status_code == 200
    assert response.json()["rf_result"]["rtt_ms"] == 12.5
