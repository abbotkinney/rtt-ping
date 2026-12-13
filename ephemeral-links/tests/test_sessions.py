import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from token_service.store import create_session, authorize, revoke

def test_public_view_is_read_only():
    with tempfile.TemporaryDirectory() as directory:
        db = os.path.join(directory, "sessions.db")
        session = create_session(300, "public", db)
        assert authorize(session["id"], session["view_token"], path=db)["role"] == "viewer"
        assert authorize(session["id"], session["view_token"], owner_only=True, path=db) is None
        assert authorize(session["id"], session["owner_token"], path=db)["role"] == "owner"

def test_private_session_has_no_viewer_token():
    with tempfile.TemporaryDirectory() as directory:
        db = os.path.join(directory, "sessions.db")
        session = create_session(300, "private", db)
        assert session["view_token"] is None
        assert authorize(session["id"], session["owner_token"], path=db)["role"] == "owner"

def test_owner_can_revoke():
    with tempfile.TemporaryDirectory() as directory:
        db = os.path.join(directory, "sessions.db")
        session = create_session(300, "public", db)
        assert revoke(session["id"], session["owner_token"], db)
        assert authorize(session["id"], session["owner_token"], path=db) is None
