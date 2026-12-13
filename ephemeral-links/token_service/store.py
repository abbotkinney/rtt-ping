"""SQLite-backed opaque session tokens. Raw bearer tokens are never stored."""
import hashlib
import secrets
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "sessions.sqlite3"

def _db(path=DB_PATH):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY, view_hash TEXT, owner_hash TEXT NOT NULL,
        visibility TEXT NOT NULL CHECK(visibility IN ('public','private')),
        created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
        revoked INTEGER NOT NULL DEFAULT 0
    )""")
    conn.commit()
    return conn

def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def create_session(ttl_seconds, visibility, path=DB_PATH):
    if visibility not in ("public", "private"):
        raise ValueError("visibility must be public or private")
    if not 60 <= ttl_seconds <= 86400:
        raise ValueError("ttl_seconds must be 60..86400")
    now = int(time.time())
    session_id = secrets.token_urlsafe(12)
    owner = secrets.token_urlsafe(32)
    viewer = secrets.token_urlsafe(32) if visibility == "public" else None
    with _db(path) as conn:
        conn.execute(
            "INSERT INTO sessions(id,view_hash,owner_hash,visibility,created_at,expires_at) VALUES(?,?,?,?,?,?)",
            (session_id, _hash(viewer) if viewer else None, _hash(owner), visibility, now, now + ttl_seconds)
        )
    return {"id": session_id, "owner_token": owner, "view_token": viewer, "expires_at": now + ttl_seconds}

def authorize(session_id, token, owner_only=False, path=DB_PATH):
    if not token:
        return None
    with _db(path) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None or row["revoked"] or row["expires_at"] <= int(time.time()):
        return None
    digest = _hash(token)
    if secrets.compare_digest(digest, row["owner_hash"]):
        return dict(row) | {"role": "owner"}
    if not owner_only and row["view_hash"] and secrets.compare_digest(digest, row["view_hash"]):
        return dict(row) | {"role": "viewer"}
    return None

def revoke(session_id, owner_token, path=DB_PATH):
    if not authorize(session_id, owner_token, owner_only=True, path=path):
        return False
    with _db(path) as conn:
        conn.execute("UPDATE sessions SET revoked=1 WHERE id=?", (session_id,))
    return True
