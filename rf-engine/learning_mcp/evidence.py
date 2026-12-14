"""Shared, provenance-aware evidence storage for the two learning MCPs."""
from __future__ import annotations
import hashlib, json, os, time, uuid
from pathlib import Path

ROOT = Path(os.environ.get("RTTPING_CORPUS", "learning-corpus")).resolve()
ALLOWED_ORIGINS = {"synthetic", "captured", "derived"}

def store_artifact(kind: str, origin: str, metadata: dict, payload: bytes | None = None) -> dict:
    if origin not in ALLOWED_ORIGINS:
        raise ValueError(f"origin must be one of {sorted(ALLOWED_ORIGINS)}")
    ROOT.mkdir(parents=True, exist_ok=True)
    artifact_id = str(uuid.uuid4())
    digest = hashlib.sha256(payload or b"").hexdigest()
    record = {
        "schema": "rttping.evidence.v1", "artifact_id": artifact_id,
        "kind": kind, "origin": origin, "sha256": digest,
        "created_unix": time.time(), "metadata": metadata,
    }
    if payload is not None:
        data_path = ROOT / f"{artifact_id}.bin"
        data_path.write_bytes(payload)
        record["data_file"] = data_path.name
    (ROOT / f"{artifact_id}.json").write_text(json.dumps(record, sort_keys=True, indent=2) + "\\n")
    return record

def evidence_summary(record: dict) -> dict:
    return {k: v for k, v in record.items() if k != "data_file"}
