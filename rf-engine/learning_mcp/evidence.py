"""Shared provenance-aware evidence corpus."""
from __future__ import annotations
import hashlib,json,os,time,uuid
from pathlib import Path
ROOT=Path(os.environ.get("RTTPING_CORPUS","learning-corpus")).resolve()
ALLOWED_ORIGINS={"synthetic","captured","derived"}
def _manifest_path(artifact_id):
    try:
        if str(uuid.UUID(artifact_id)) != artifact_id: raise ValueError
    except (ValueError,AttributeError): raise ValueError("artifact_id must be a UUID")
    return ROOT/f"{artifact_id}.json"
def store_artifact(kind,origin,metadata,payload=None):
    if origin not in ALLOWED_ORIGINS: raise ValueError(f"origin must be one of {sorted(ALLOWED_ORIGINS)}")
    ROOT.mkdir(parents=True,exist_ok=True); aid=str(uuid.uuid4())
    digest=hashlib.sha256(payload if payload is not None else b"").hexdigest()
    rec={"schema":"rttping.evidence.v1","artifact_id":aid,"kind":kind,"origin":origin,"sha256":digest,"payload_present":payload is not None,"created_unix":time.time(),"metadata":metadata}
    if payload is not None:
        (ROOT/f"{aid}.bin").write_bytes(payload); rec["data_file"]=f"{aid}.bin"
    _manifest_path(aid).write_text(json.dumps(rec,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    return rec
def evidence_summary(rec): return {k:v for k,v in rec.items() if k!="data_file"}
def list_artifacts(kind="",origin="",limit=50):
    if not 1<=limit<=200: raise ValueError("limit must be between 1 and 200")
    if origin and origin not in ALLOWED_ORIGINS: raise ValueError("unsupported provenance filter")
    if not ROOT.exists(): return []
    out=[]
    for p in sorted(ROOT.glob("*.json"),key=lambda p:p.stat().st_mtime,reverse=True):
        try: rec=json.loads(p.read_text(encoding="utf-8"))
        except (OSError,json.JSONDecodeError): continue
        if (not kind or rec.get("kind")==kind) and (not origin or rec.get("origin")==origin):
            out.append(evidence_summary(rec))
            if len(out)>=limit: break
    return out
def verify_artifact(artifact_id):
    p=_manifest_path(artifact_id)
    if not p.is_file(): raise FileNotFoundError("evidence record not found")
    rec=json.loads(p.read_text(encoding="utf-8"))
    if rec.get("artifact_id")!=artifact_id: raise ValueError("manifest identity mismatch")
    if not rec.get("payload_present"): return {"artifact_id":artifact_id,"manifest_valid":True,"payload_present":False}
    if rec.get("data_file")!=f"{artifact_id}.bin": raise ValueError("invalid evidence data filename")
    data=ROOT/f"{artifact_id}.bin"
    if not data.is_file(): return {"artifact_id":artifact_id,"manifest_valid":True,"payload_present":True,"payload_valid":False}
    digest=hashlib.sha256(data.read_bytes()).hexdigest()
    return {"artifact_id":artifact_id,"manifest_valid":True,"payload_present":True,"payload_valid":digest==rec.get("sha256"),"sha256":digest}
