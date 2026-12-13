import os
os.environ["RTTPING_REGISTRY_TOKEN"] = "test-secret"

from fastapi.testclient import TestClient
import registry
from registry import app, ENDPOINTS

client = TestClient(app)
AUTH = {"Authorization": "Bearer test-secret"}


def setup_function():
    ENDPOINTS.clear()
    registry._persist_endpoints()


def test_health_and_empty_list():
    assert client.get("/healthz").json()["ok"] is True
    assert client.get("/v1/endpoints", headers=AUTH).json() == {"endpoints": []}


def test_registration_requires_auth():
    payload = {
        "name": "WG roof SDR",
        "base_url": "https://10.8.0.4:9443",
        "transport": "wireguard",
        "site_id": "roof-site",
        "capabilities": {"rx": True, "tx": True, "iq_stream": True,
                         "chirp_ping": True, "tx_authorized": False}
    }
    assert client.get("/v1/endpoints").status_code == 401
    assert client.post("/v1/endpoints", json=payload).status_code == 401
    response = client.post("/v1/endpoints", json=payload, headers=AUTH)
    assert response.status_code == 201
    data = response.json()
    assert data["online"] is True
    assert data["capabilities"]["rx"] is True
    assert data["capabilities"]["tx"] is False
    assert data["capabilities"]["chirp_ping"] is False


def test_tx_requires_explicit_authorization():
    payload = {
        "name": "Authorized lab SDR",
        "base_url": "https://sdr.example.net",
        "site_id": "lab",
        "capabilities": {"rx": True, "tx": True, "chirp_ping": True,
                         "tx_authorized": True}
    }
    data = client.post("/v1/endpoints", json=payload, headers=AUTH).json()
    assert data["capabilities"]["tx"] is True
    assert data["capabilities"]["chirp_ping"] is True


def test_rejects_plain_http_and_embedded_credentials():
    base = {"name": "bad", "site_id": "x", "capabilities": {"rx": True}}
    assert client.post("/v1/endpoints", json={**base, "base_url": "http://10.0.0.1"},
                       headers=AUTH).status_code == 422
    assert client.post("/v1/endpoints", json={**base, "base_url": "https://u:p@example.net"},
                       headers=AUTH).status_code == 422


def test_heartbeat_and_delete():
    payload = {"name": "local", "base_url": "https://sdr.example.net",
               "site_id": "local", "capabilities": {"rx": True}}
    endpoint = client.post("/v1/endpoints", json=payload, headers=AUTH).json()
    endpoint_id = endpoint["id"]
    beat = client.put(f"/v1/endpoints/{endpoint_id}/heartbeat",
                      json={"health": "degraded", "load_pct": 24.5}, headers=AUTH)
    assert beat.status_code == 200
    assert beat.json()["health"] == "degraded"
    assert client.delete(f"/v1/endpoints/{endpoint_id}", headers=AUTH).status_code == 204
    assert client.get(f"/v1/endpoints/{endpoint_id}", headers=AUTH).status_code == 404


def test_endpoint_records_survive_registry_reload(monkeypatch, tmp_path):
    db = tmp_path / "registry.sqlite3"
    monkeypatch.setattr(registry, "DB_PATH", str(db))
    ENDPOINTS.clear()
    registry._persist_endpoints()
    payload = {"name": "persistent", "base_url": "https://sdr.example.net",
               "site_id": "persist", "capabilities": {"rx": True}}
    created = client.post("/v1/endpoints", json=payload, headers=AUTH)
    assert created.status_code == 201
    endpoint_id = created.json()["id"]
    ENDPOINTS.clear()
    registry._load_endpoints()
    assert endpoint_id in ENDPOINTS
    assert ENDPOINTS[endpoint_id]["name"] == "persistent"
