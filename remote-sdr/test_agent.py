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
    assert response.json()["iq_stream"] is True


def test_iq_stream_capability_requires_receive_configuration(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    monkeypatch.setenv("RTTPING_RTL", "")
    response = client.get("/v1/radio/capabilities", headers=auth())
    assert response.status_code == 200
    assert response.json()["rx"] is False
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
            return b'{"returned":true,"rtt_ms":12.5,"sf":8}', b""

    async def fake_exec(*args, **kwargs):
        assert args[0] == agent.sys.executable
        assert str(agent.RF_ENGINE) in args
        assert "--rtl" in args and "10.8.0.20:1234" in args
        assert "--freq" in args and "903900000" in args
        assert "--sf" in args and "8" in args
        assert "--count" in args and "1" in args
        assert "--state" in args and "/var/lib/rtt-ping/agent-state.json" in args
        return FakeProcess()

    monkeypatch.setattr(agent.asyncio, "create_subprocess_exec", fake_exec)
    response = client.post("/v1/radio/tests/ping", json={"sf": 8, "timeout_s": 6},
                           headers=auth())
    assert response.status_code == 200
    assert response.json()["rf_result"]["rtt_ms"] == 12.5


def test_iq_session_is_bounded_authenticated_and_one_shot(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    create = client.post("/v1/radio/iq/sessions", json={"duration_s": 2}, headers=auth())
    assert create.status_code == 201
    session = create.json()
    assert session["format"] == "rtl_tcp-cu8"
    assert session["max_bytes"] <= 2 * 250000 * 2
    assert client.get(f"/v1/radio/iq/sessions/{session['id']}").status_code == 401
    assert client.get(f"/v1/radio/iq/sessions/{session['id']}", headers=auth()).status_code == 200
    assert client.delete(f"/v1/radio/iq/sessions/{session['id']}", headers=auth()).status_code == 202
    assert client.get(f"/v1/radio/iq/sessions/{session['id']}/stream",
                      headers=auth()).status_code == 409


def test_iq_stream_reads_configured_rtl_tcp_source(monkeypatch, tmp_path):
    import asyncio
    configure(monkeypatch, tmp_path)

    class Reader:
        def __init__(self):
            self.parts = [b"\x80\x80" * 32768, b""]
        async def readexactly(self, n):
            return b"RTL0" + b"\x00" * 8
        async def read(self, n):
            return self.parts.pop(0)[:n]

    class Writer:
        def __init__(self):
            self.written = bytearray()
        def write(self, data):
            self.written.extend(data)
        async def drain(self):
            pass
        def close(self):
            pass
        async def wait_closed(self):
            pass

    reader, writer = Reader(), Writer()
    async def fake_open_connection(host, port):
        assert host == "10.8.0.20" and port == 1234
        return reader, writer
    monkeypatch.setattr(agent.asyncio, "open_connection", fake_open_connection)

    session = client.post("/v1/radio/iq/sessions", json={"duration_s": 0.5},
                          headers=auth()).json()
    response = client.get(f"/v1/radio/iq/sessions/{session['id']}/stream",
                          headers=auth())
    assert response.status_code == 200
    assert response.headers["x-iq-format"] == "rtl_tcp-cu8"
    assert len(response.content) <= session["max_bytes"]
    assert response.content
    assert len(writer.written) == 25
