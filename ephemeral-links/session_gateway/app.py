"""Temporary session API: public links are read-only; owner token can publish/revoke."""
import json
import sys
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from token_service.store import create_session, authorize, revoke
from event_stream.hub import EventHub

app = FastAPI(title="RTT Ping ephemeral session gateway", version="0.1.0")
hub = EventHub()

class CreateRequest(BaseModel):
    ttl_seconds: int = Field(default=900, ge=60, le=86400)
    visibility: str = "public"

class EventRequest(BaseModel):
    event: dict

def _bearer(header):
    if not header or not header.startswith("Bearer "):
        return ""
    return header[7:].strip()

def _auth(session_id, header, owner_only=False):
    record = authorize(session_id, _bearer(header), owner_only=owner_only)
    if not record:
        raise HTTPException(403, "invalid, expired, or revoked session token")
    return record

@app.get("/health")
def health():
    return {"ok": True, "service": "rtt-ping-session-gateway"}

@app.post("/v1/sessions")
def new_session(body: CreateRequest):
    try:
        result = create_session(body.ttl_seconds, body.visibility)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    viewer = result.pop("view_token")
    result["view_url"] = f"/v1/sessions/{result['id']}/events?token={viewer}" if viewer else None
    result["access_model"] = "public read-only; owner publish/revoke" if viewer else "private owner-only"
    return result

@app.get("/v1/sessions/{session_id}")
def session_info(session_id, authorization: str = Header(default="")):
    record = _auth(session_id, authorization)
    return {"id": record["id"], "visibility": record["visibility"],
            "expires_at": record["expires_at"], "role": record["role"]}

@app.post("/v1/sessions/{session_id}/events")
async def publish_event(session_id, body: EventRequest, authorization: str = Header(default="")):
    _auth(session_id, authorization, owner_only=True)
    await hub.publish(session_id, body.event)
    return {"accepted": True}

@app.get("/v1/sessions/{session_id}/events")
async def events(session_id, token: str = "", authorization: str = Header(default="")):
    record = authorize(session_id, token or _bearer(authorization))
    if not record:
        raise HTTPException(403, "invalid, expired, or revoked session token")
    async def stream():
        async for event in hub.subscribe(session_id):
            yield "data: " + json.dumps(event, separators=(",", ":")) + "\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

@app.delete("/v1/sessions/{session_id}")
def delete_session(session_id, authorization: str = Header(default="")):
    if not revoke(session_id, _bearer(authorization)):
        raise HTTPException(403, "owner token required")
    return {"revoked": True}
