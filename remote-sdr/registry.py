"""Remote SDR registry API.

The registry stores endpoint metadata only. It does not proxy IQ samples or
issue RF commands. Run behind TLS; keep the admin token out of URLs.
"""
from __future__ import annotations

import os
import re
import secrets
import sqlite3
import json
import time
from typing import Literal
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="RTT-Ping Remote SDR Registry", version="1.0.0")
ADMIN_TOKEN = os.environ.get("RTTPING_REGISTRY_TOKEN", "")
STALE_AFTER_S = int(os.environ.get("RTTPING_STALE_AFTER_S", "45"))
ENDPOINTS: dict[str, dict] = {}
DB_PATH = os.environ.get("RTTPING_REGISTRY_DB", "rttping-registry.sqlite3")

def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS endpoints (id TEXT PRIMARY KEY, record_json TEXT NOT NULL)")
    return conn

def _persist_endpoints():
    with _db() as conn:
        conn.execute("DELETE FROM endpoints")
        conn.executemany("INSERT INTO endpoints(id, record_json) VALUES (?, ?)",
                         [(key, json.dumps(value, separators=(",", ":"))) for key, value in ENDPOINTS.items()])

def _load_endpoints():
    with _db() as conn:
        rows = conn.execute("SELECT id, record_json FROM endpoints").fetchall()
    for endpoint_id, raw in rows:
        try:
            ENDPOINTS[endpoint_id] = json.loads(raw)
        except (ValueError, TypeError):
            continue

_load_endpoints()


class Capabilities(BaseModel):
    rx: bool = True
    tx: bool = False
    iq_stream: bool = False
    chirp_ping: bool = False
    modulations: list[str] = Field(default_factory=list)
    frequencies_hz: list[int] = Field(default_factory=list)
    sample_rates_hz: list[int] = Field(default_factory=list)
    bandwidths_hz: list[int] = Field(default_factory=list)
    max_iq_rate_sps: int | None = Field(default=None, ge=0)
    tx_authorized: bool = False


class EndpointIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=8, max_length=512)
    transport: Literal["direct", "wireguard", "lan", "tailscale", "other"] = "direct"
    site_id: str = Field(min_length=1, max_length=80)
    capabilities: Capabilities
    labels: list[str] = Field(default_factory=list, max_length=20)


class Heartbeat(BaseModel):
    health: Literal["online", "degraded", "offline"] = "online"
    load_pct: float | None = Field(default=None, ge=0, le=100)
    temperature_c: float | None = Field(default=None, ge=-50, le=150)
    rx_clients: int = Field(default=0, ge=0)


def require_admin(authorization: str | None = Header(default=None)):
    if not ADMIN_TOKEN:
        raise HTTPException(503, "Registry admin token is not configured")
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(401, "Invalid registry credentials")
    return True


def validate_base_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(422, "base_url must be an HTTPS URL without embedded credentials")
    if parsed.query or parsed.fragment:
        raise HTTPException(422, "base_url must not contain query or fragment")
    return value.rstrip("/")


def public_record(record: dict) -> dict:
    result = dict(record)
    result["online"] = (
        record.get("health") != "offline"
        and time.time() - record["last_seen"] <= STALE_AFTER_S
    )
    result.pop("last_seen", None)
    return result


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "rtt-ping-registry", "version": "1.0.0"}


@app.get("/v1/endpoints")
def list_endpoints(authorization: str | None = Header(default=None)):
    require_admin(authorization)
    return {"endpoints": [public_record(v) for v in ENDPOINTS.values()]}


@app.get("/v1/endpoints/{endpoint_id}")
def get_endpoint(endpoint_id: str, authorization: str | None = Header(default=None)):
    require_admin(authorization)
    record = ENDPOINTS.get(endpoint_id)
    if not record:
        raise HTTPException(404, "Endpoint not found")
    return public_record(record)


@app.post("/v1/endpoints", status_code=201)
def register_endpoint(body: EndpointIn, _: bool = Depends(require_admin)):
    base_url = validate_base_url(body.base_url)
    endpoint_id = secrets.token_urlsafe(12)
    record = body.model_dump()
    record.update({
        "id": endpoint_id,
        "base_url": base_url,
        "health": "online",
        "last_seen": time.time(),
        "created_at": int(time.time()),
        "load_pct": None,
        "temperature_c": None,
        "rx_clients": 0,
    })
    # TX is never implied by a driver capability alone.
    if not record["capabilities"]["tx_authorized"]:
        record["capabilities"]["tx"] = False
        record["capabilities"]["chirp_ping"] = False
    ENDPOINTS[endpoint_id] = record
    _persist_endpoints()
    return public_record(record)


@app.put("/v1/endpoints/{endpoint_id}/heartbeat")
def heartbeat(endpoint_id: str, body: Heartbeat, _: bool = Depends(require_admin)):
    record = ENDPOINTS.get(endpoint_id)
    if not record:
        raise HTTPException(404, "Endpoint not found")
    record.update(body.model_dump())
    record["last_seen"] = time.time()
    _persist_endpoints()
    return public_record(record)


@app.delete("/v1/endpoints/{endpoint_id}", status_code=204)
def delete_endpoint(endpoint_id: str, _: bool = Depends(require_admin)):
    if endpoint_id not in ENDPOINTS:
        raise HTTPException(404, "Endpoint not found")
    del ENDPOINTS[endpoint_id]
    _persist_endpoints()
    return None
