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
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="RTT-Ping SDR Site Agent", version="1.0.0")
_ping_lock = asyncio.Lock()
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
    key_file = os.environ.get("RTTPING_KEY_FILE", "")
    allow_tx = (
        os.environ.get("RTTPING_ALLOW_TX", "").lower() == "true"
        and os.environ.get("RTTPING_TX_AUTHORIZED", "").lower() == "true"
        and shutil.which("hackrf_transfer") is not None
    )
    return {
        "token": os.environ.get("RTTPING_AGENT_TOKEN", ""),
        "rtl": rtl,
        "freq_hz": freq_hz,
        "sample_rate": sample_rate,
        "node_id": node_id,
        "tx_gain": tx_gain,
        "key_file": key_file,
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


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "rtt-ping-sdr-agent", "version": "1.0.0"}


@app.get("/v1/radio/capabilities")
def capabilities(authorization: str | None = Header(default=None)):
    cfg = require_agent_token(authorization)
    configured = bool(cfg["rtl"] and cfg["freq_hz"] and cfg["key_file"])
    return {
        "rx": configured,
        "tx": cfg["allow_tx"],
        "iq_stream": False,
        "chirp_ping": configured and cfg["allow_tx"],
        "modulations": ["RTT-Ping-Chirp"] if configured else [],
        "frequencies_hz": [cfg["freq_hz"]] if configured else [],
        "sample_rates_hz": [cfg["sample_rate"]] if configured else [],
        "bandwidths_hz": [125000] if configured else [],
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
