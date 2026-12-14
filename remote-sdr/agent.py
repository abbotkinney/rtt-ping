"""Narrow remote SDR agent for the existing RTT-Ping RF engine.

No caller-controlled shell commands, device paths, frequency or gain are accepted.
Transmit is disabled unless both operator authorization flags are enabled.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import shutil
import sys
import time
import uuid
import struct
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
import httpx
from pydantic import BaseModel, Field

app = FastAPI(title="RTT-Ping SDR Site Agent", version="1.0.0")
_ping_lock = asyncio.Lock()
_iq_sessions: dict[str, dict] = {}
_iq_lock = asyncio.Lock()
ROOT = Path(__file__).resolve().parents[1]
RF_ENGINE = ROOT / "rf-engine" / "rtt_ping.py"


def config() -> dict:
    freq = os.environ.get("RTTPING_FREQ_HZ", "")
    try:
        freq_hz = int(freq) if freq else None
    except ValueError:
        freq_hz = None
    try:
        sample_rate = int(os.environ.get("RTTPING_SAMPLE_RATE", "250000"))
        node_id = int(os.environ.get("RTTPING_NODE_ID", "1"))
        tx_gain = int(os.environ.get("RTTPING_TX_GAIN", "0"))
    except ValueError:
        sample_rate, node_id, tx_gain = 0, 0, 0
    rtl = os.environ.get("RTTPING_RTL", "")
    try:
        rx_gain = int(os.environ.get("RTTPING_RX_GAIN", "30"))
    except ValueError:
        rx_gain = 30
    key_file = os.environ.get("RTTPING_KEY_FILE", "")
    allow_tx = (
        os.environ.get("RTTPING_ALLOW_TX", "").lower() == "true"
        and os.environ.get("RTTPING_TX_AUTHORIZED", "").lower() == "true"
        and shutil.which("hackrf_transfer") is not None
    )
    try:
        iq_max_bytes = max(65536, min(int(os.environ.get("RTTPING_IQ_MAX_BYTES", str(8 * 1024 * 1024))), 64 * 1024 * 1024))
    except ValueError:
        iq_max_bytes = 8 * 1024 * 1024
    return {
        "iq_max_bytes": iq_max_bytes,
        "registry_url": os.environ.get("RTTPING_REGISTRY_URL", "").rstrip("/"),
        "registry_token": os.environ.get("RTTPING_REGISTRY_TOKEN", ""),
        "registry_endpoint_id": os.environ.get("RTTPING_REGISTRY_ENDPOINT_ID", ""),
        "token": os.environ.get("RTTPING_AGENT_TOKEN", ""),
        "rtl": rtl,
        "rx_gain": rx_gain,
        "freq_hz": freq_hz,
        "sample_rate": sample_rate,
        "node_id": node_id,
        "tx_gain": tx_gain,
        "key_file": key_file,
        "state_file": os.environ.get("RTTPING_STATE_FILE", "/var/lib/rtt-ping/agent-state.json"),
        "allow_tx": allow_tx,
    }


def require_agent_token(authorization: str | None) -> dict:
    cfg = config()
    scheme, _, token = (authorization or "").partition(" ")
    if not cfg["token"] or scheme.lower() != "bearer" or not hmac.compare_digest(token, cfg["token"]):
        raise HTTPException(401, "Invalid SDR agent credentials")
    return cfg


class PingRequest(BaseModel):
    sf: int = Field(default=8, ge=8, le=12)
    timeout_s: float = Field(default=6.0, ge=1.0, le=30.0)



_heartbeat_task: asyncio.Task | None = None


async def _heartbeat_loop():
    while True:
        cfg = config()
        if (cfg["registry_url"].startswith("https://") and cfg["registry_token"]
                and cfg["registry_endpoint_id"]):
            payload = {
                "health": "online" if cfg["rtl"] and cfg["freq_hz"] else "degraded",
                "rx_clients": 0,
            }
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    await client.put(
                        cfg["registry_url"] + "/v1/endpoints/" +
                        cfg["registry_endpoint_id"] + "/heartbeat",
                        headers={"Authorization": "Bearer " + cfg["registry_token"]},
                        json=payload,
                    )
            except httpx.HTTPError:
                pass
        await asyncio.sleep(15)


@app.on_event("startup")
async def start_registry_heartbeat():
    global _heartbeat_task
    if not _heartbeat_task or _heartbeat_task.done():
        _heartbeat_task = asyncio.create_task(_heartbeat_loop())


@app.on_event("shutdown")
async def stop_registry_heartbeat():
    global _heartbeat_task
    if _heartbeat_task:
        _heartbeat_task.cancel()
        try:
            await _heartbeat_task
        except asyncio.CancelledError:
            pass
        _heartbeat_task = None


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "rtt-ping-sdr-agent", "version": "1.0.0"}


@app.get("/v1/radio/capabilities")
def capabilities(authorization: str | None = Header(default=None)):
    cfg = require_agent_token(authorization)
    receive_configured = bool(cfg["rtl"] and cfg["freq_hz"] and cfg["sample_rate"] > 0)
    ping_configured = receive_configured and bool(cfg["key_file"])
    return {
        "rx": receive_configured,
        "tx": cfg["allow_tx"],
        "iq_stream": receive_configured,
        "chirp_ping": ping_configured and cfg["allow_tx"],
        "modulations": ["RTT-Ping-Chirp"] if ping_configured else [],
        "frequencies_hz": [cfg["freq_hz"]] if receive_configured else [],
        "sample_rates_hz": [cfg["sample_rate"]] if receive_configured else [],
        "bandwidths_hz": [125000] if receive_configured else [],
        "tx_authorized": cfg["allow_tx"],
    }


@app.get("/v1/radio/status")
def status(authorization: str | None = Header(default=None)):
    cfg = require_agent_token(authorization)
    return {
        "configured": bool(cfg["rtl"] and cfg["freq_hz"] and cfg["key_file"]),
        "ping_busy": _ping_lock.locked(),
        "rtl_tcp_target": cfg["rtl"] or None,
        "frequency_hz": cfg["freq_hz"],
        "tx_enabled": cfg["allow_tx"],
    }



class IQSessionRequest(BaseModel):
    duration_s: float = Field(default=5.0, ge=0.5, le=30.0)


def _purge_iq_sessions():
    cutoff = time.time() - 120
    for key, value in list(_iq_sessions.items()):
        if value["created_at"] < cutoff and value["state"] != "streaming":
            _iq_sessions.pop(key, None)


def _session_or_404(session_id: str) -> dict:
    session = _iq_sessions.get(session_id)
    if not session:
        raise HTTPException(404, "IQ session not found or expired")
    return session


@app.post("/v1/radio/iq/sessions", status_code=201)
async def create_iq_session(body: IQSessionRequest, authorization: str | None = Header(default=None)):
    cfg = require_agent_token(authorization)
    if not cfg["rtl"] or not cfg["freq_hz"] or cfg["sample_rate"] <= 0:
        raise HTTPException(503, "Configured RTL receive path is unavailable")
    byte_budget = min(int(body.duration_s * cfg["sample_rate"] * 2), cfg["iq_max_bytes"])
    if byte_budget < 65536:
        raise HTTPException(413, "Requested capture exceeds configured IQ budget")
    async with _iq_lock:
        _purge_iq_sessions()
        active = sum(1 for item in _iq_sessions.values() if item["state"] in ("created", "streaming"))
        if active >= 2:
            raise HTTPException(429, "Maximum concurrent IQ sessions reached")
        session_id = uuid.uuid4().hex
        session = {
            "id": session_id, "state": "created", "created_at": int(time.time()),
            "duration_s": body.duration_s, "sample_rate_hz": cfg["sample_rate"],
            "center_frequency_hz": cfg["freq_hz"], "format": "rtl_tcp-cu8",
            "max_bytes": byte_budget, "bytes_sent": 0, "stop": asyncio.Event(),
            "stream_started": False, "error": None,
        }
        _iq_sessions[session_id] = session
    return {k: v for k, v in session.items() if k != "stop"}


@app.get("/v1/radio/iq/sessions/{session_id}")
def get_iq_session(session_id: str, authorization: str | None = Header(default=None)):
    require_agent_token(authorization)
    session = _session_or_404(session_id)
    return {k: v for k, v in session.items() if k not in ("stop", "stream_started")}


@app.delete("/v1/radio/iq/sessions/{session_id}", status_code=202)
def stop_iq_session(session_id: str, authorization: str | None = Header(default=None)):
    require_agent_token(authorization)
    session = _session_or_404(session_id)
    session["stop"].set()
    if session["state"] == "created":
        session["state"] = "stopped"
    return {"id": session_id, "state": session["state"]}


@app.get("/v1/radio/iq/sessions/{session_id}/stream")
async def stream_iq_session(session_id: str, authorization: str | None = Header(default=None)):
    cfg = require_agent_token(authorization)
    session = _session_or_404(session_id)
    if session["stream_started"]:
        raise HTTPException(409, "IQ stream can only be opened once")
    if session["state"] != "created":
        raise HTTPException(409, "IQ session is not available")
    session["stream_started"] = True
    session["state"] = "streaming"

    async def chunks():
        writer = None
        started = time.monotonic()
        try:
            host, port = cfg["rtl"].rsplit(":", 1)
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, int(port)), timeout=5.0
            )
            header = await asyncio.wait_for(reader.readexactly(12), timeout=5.0)
            if header[:4] != b"RTL0":
                raise RuntimeError("Configured source is not an rtl_tcp server")
            commands = (
                (0x02, cfg["sample_rate"]),
                (0x01, int(cfg["freq_hz"])),
                (0x03, 1),
                (0x04, int(cfg["rx_gain"] * 10)),
                (0x08, 0),
            )
            for command, value in commands:
                writer.write(struct.pack(">BI", command, value))
            await writer.drain()
            while (not session["stop"].is_set()
                   and session["bytes_sent"] < session["max_bytes"]
                   and time.monotonic() - started < session["duration_s"]):
                remaining = session["max_bytes"] - session["bytes_sent"]
                try:
                    data = await asyncio.wait_for(reader.read(min(32768, remaining)), timeout=1.5)
                except asyncio.TimeoutError:
                    continue
                if not data:
                    break
                session["bytes_sent"] += len(data)
                yield data
            session["state"] = "stopped" if session["stop"].is_set() else "complete"
        except Exception as exc:
            session["state"] = "error"
            session["error"] = str(exc)[:300]
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
            if session["state"] == "streaming":
                session["state"] = "complete"

    headers = {
        "Cache-Control": "no-store",
        "X-IQ-Format": "rtl_tcp-cu8",
        "X-IQ-Sample-Rate": str(session["sample_rate_hz"]),
        "X-IQ-Center-Frequency-Hz": str(session["center_frequency_hz"]),
        "X-IQ-Max-Bytes": str(session["max_bytes"]),
    }
    return StreamingResponse(chunks(), media_type="application/octet-stream", headers=headers)


@app.post("/v1/radio/tests/ping")
async def ping(body: PingRequest, authorization: str | None = Header(default=None)):
    cfg = require_agent_token(authorization)
    if not cfg["rtl"] or not cfg["freq_hz"] or not cfg["key_file"]:
        raise HTTPException(503, "SDR receive path is not configured")
    if not Path(cfg["key_file"]).is_file():
        raise HTTPException(503, "RF key file is unavailable on this site")
    if not cfg["allow_tx"]:
        raise HTTPException(403, "Transmit is disabled by site operator policy")
    if not RF_ENGINE.is_file():
        raise HTTPException(503, "RTT-Ping RF engine is missing on this site")
    if _ping_lock.locked():
        raise HTTPException(409, "This SDR site is already running a ping")

    async with _ping_lock:
        args = [
            sys.executable, str(RF_ENGINE),
            "--rtl", cfg["rtl"],
            "--fs", str(cfg["sample_rate"]),
            "--freq", str(cfg["freq_hz"]),
            "--node", str(cfg["node_id"]),
            "--key", cfg["key_file"],
            "--state", cfg["state_file"],
            "--sf", str(body.sf),
            "--count", "1",
            "--timeout", str(body.timeout_s),
            "--tx-gain", str(cfg["tx_gain"]),
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *args, cwd=str(RF_ENGINE.parent),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=body.timeout_s + 20.0
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise HTTPException(504, "RF ping process timed out")
        except OSError as exc:
            raise HTTPException(503, f"Could not start RF engine: {exc}")

        lines = [line for line in stdout.decode(errors="replace").splitlines() if line.strip()]
        result = None
        for line in reversed(lines):
            try:
                candidate = json.loads(line)
                if isinstance(candidate, dict) and "returned" in candidate:
                    result = candidate
                    break
            except json.JSONDecodeError:
                continue
        if proc.returncode != 0 and result is None:
            raise HTTPException(502, "RF engine failed: " + stderr.decode(errors="replace")[-1000:])
        if result is None:
            raise HTTPException(502, "RF engine returned no ping result")
        return {"site_frequency_hz": cfg["freq_hz"], "rf_result": result}
