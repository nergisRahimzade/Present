"""Job store API (FastAPI).

POST /jobs               create a job, send JobRequest to the Scraper
GET  /jobs/{id}          status, script, claims, scores, audio URL
GET  /jobs/{id}/events   agent events for the live view
POST /jobs/{id}/events   agents report status

Agents also read/write their data here by job_id:
GET/POST /jobs/{id}/brief | chunks | scripts | claims | reports | outputs
POST     /jobs/{id}/status

Owner: Integration lead.
Run: uvicorn store.main:app --port 8000   (from the repo root)
"""

from __future__ import annotations

import hmac
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from shared.config import AUDIO_DIR, ROOT, scraper_rest_url
from store import db

# Internal write routes (everything agents POST) need this token when it is set.
# The website only creates jobs (POST /jobs) and reads, which stay open.
JOBSTORE_TOKEN = os.getenv("JOBSTORE_TOKEN", "").strip()


def require_token(x_jobstore_token: str | None = Header(default=None)) -> None:
    if JOBSTORE_TOKEN and not hmac.compare_digest(x_jobstore_token or "", JOBSTORE_TOKEN):
        raise HTTPException(401, "missing or wrong X-Jobstore-Token")


app = FastAPI(title="Present job store")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
db.init()
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/audio", StaticFiles(directory=AUDIO_DIR), name="audio")


class NewJob(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=3)
    length_sec: Literal[60, 180] = 60
    audience: Literal["judges", "investors"] = "judges"


class StatusIn(BaseModel):
    status: str
    error: str | None = None


class EventIn(BaseModel):
    agent: str
    message: str
    level: Literal["info", "warning", "error"] = "info"


def _require(job_id: str) -> dict:
    job = db.job(job_id)
    if not job:
        raise HTTPException(404, f"No job {job_id}")
    return job


async def _send_to_scraper(job_id: str, body: dict) -> None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(scraper_rest_url(), json=body)
            resp.raise_for_status()
        db.add_event(job_id, "store", "JobRequest sent to Scraper")
    except Exception as exc:  # scraper not running, etc.
        msg = f"Could not reach the Scraper agent: {type(exc).__name__}: {exc}"
        db.add_event(job_id, "store", msg, level="error")
        db.set_status(job_id, "failed", error=msg)


HEALTH_AGENTS = [a for a in os.getenv("HEALTH_AGENTS", "").split(",") if a]


@app.get("/health")
async def health():
    """ok only if every agent in HEALTH_AGENTS answers on its port (503 otherwise).
    Set by scripts/run_server.py; empty means only the store itself is checked."""
    from shared.config import PORTS

    agents = {}
    async with httpx.AsyncClient(timeout=2) as client:
        for a in HEALTH_AGENTS:
            try:
                await client.get(f"http://127.0.0.1:{PORTS[a]}/")
                agents[a] = "ready"
            except (httpx.HTTPError, KeyError):
                agents[a] = "down"
    ok = all(v == "ready" for v in agents.values())
    return JSONResponse({"ok": ok, "agents": agents}, status_code=200 if ok else 503)


@app.post("/jobs")
async def create_job(job: NewJob, background: BackgroundTasks):
    job_id = uuid.uuid4().hex[:12]
    db.create_job(job_id, job.urls, job.length_sec, job.audience)
    db.add_event(job_id, "store", "Job created")
    body = {"job_id": job_id, "urls": job.urls, "length_sec": job.length_sec,
            "audience": job.audience}
    background.add_task(_send_to_scraper, job_id, body)
    return {"job_id": job_id}


PIPELINE = ["scraper", "pitch", "verifier", "tts"]
STEP_AGENT = {"created": None, "scraping": "scraper", "writing": "pitch", "fixing": "pitch",
              "verifying": "verifier", "tts": "tts"}
CREDITS_FILE = ROOT / "credits.json"


def _agent_statuses(status: str, error: str | None) -> list[dict]:
    """waiting / working / done / failed per agent, for the website's live view."""
    if status == "done":
        return [{"name": n, "status": "done"} for n in PIPELINE]
    if status == "failed":
        failed = (error or "").split(":", 1)[0]
        idx = PIPELINE.index(failed) if failed in PIPELINE else 0
    else:
        current = STEP_AGENT.get(status)
        idx = PIPELINE.index(current) if current else -1
    out = []
    for i, n in enumerate(PIPELINE):
        state = "done" if i < idx else "waiting"
        entry = {"name": n, "status": state}
        if i == idx:
            entry["status"] = "failed" if status == "failed" else "working"
            if status == "failed":
                entry["error"] = (error or "").split(":", 1)[-1].strip()
        out.append(entry)
    return out


def _warnings(job_id: str) -> list[dict]:
    out = []
    for e in db.events(job_id):
        if e["level"] != "warning":
            continue
        m = re.match(r"Skipped (\S+): (.*)", e["message"])
        out.append({"url": m.group(1), "message": m.group(2)} if m
                   else {"url": None, "message": e["message"]})
    return out


@app.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    """Everything the results page needs, in one response.

    One sentence = one claim in this pipeline, so sentence_id == claim_id.
    """
    job = _require(job_id)
    scripts = db.scripts(job_id)
    latest = {}
    for c in db.claims(job_id):  # keep the newest version of each claim
        latest[c["claim_id"]] = c
    reports = db.reports(job_id)
    outputs = db.outputs(job_id)
    script = scripts[-1] if scripts else None
    if script:
        script = {**script, "sentences": [{**s, "sentence_id": s["claim_id"]}
                                          for s in script["sentences"]]}
        live = {s["claim_id"] for s in script["sentences"]}
        latest = {k: v for k, v in latest.items() if k in live}
    claims = [{**c, "sentence_id": c["claim_id"], "type": c.get("type"),
               "confidence": c.get("confidence")} for c in latest.values()]
    chunks = {c["chunk_id"]: c for c in db.chunks(job_id)}
    sources = {cid: {"url": chunks[cid]["url"], "text": chunks[cid]["text"]}
               for cid in {c["chunk_id"] for c in claims} if cid in chunks}
    audio = outputs.get("audio_url")
    if audio and audio.startswith("/"):
        audio = str(request.base_url).rstrip("/") + audio
    score_v1 = reports[0]["score"] if reports else None
    score_v2 = reports[-1]["score"] if len(reports) > 1 else None
    credits = json.loads(CREDITS_FILE.read_text()) if CREDITS_FILE.exists() else []
    return {
        **job,
        "agents": _agent_statuses(job["status"], job["error"]),
        "warnings": _warnings(job_id),
        "brief": db.brief(job_id),
        "script": script,
        "claims": claims,
        "sources": sources,
        "rejected_evidence": sum(c["verdict"] == "unverifiable" for c in claims),
        "score_v1": score_v1,
        "score_v2": score_v2,
        "score_before": score_v1,
        "score_after": score_v2,
        "reports": reports,
        "audio_url": audio,
        "audio_error": outputs.get("audio_error"),
        "audio_duration_sec": (float(outputs["audio_duration_sec"])
                               if "audio_duration_sec" in outputs else None),
        "outputs": outputs,
        "credits": credits,
    }


@app.post("/jobs/{job_id}/status", dependencies=[Depends(require_token)])
def set_status(job_id: str, body: StatusIn):
    _require(job_id)
    db.set_status(job_id, body.status, body.error)
    return {"ok": True}


@app.post("/jobs/{job_id}/angle", dependencies=[Depends(require_token)])
def set_angle(job_id: str, body: dict):
    _require(job_id)
    db.set_angle(job_id, str(body["angle"]))
    return {"ok": True}


@app.get("/jobs/{job_id}/events")
def get_events(job_id: str, after: int = 0):
    """Pass ?after=<last id> to get only new events."""
    _require(job_id)
    return [{**e, "ts": datetime.fromtimestamp(e["ts"], timezone.utc).isoformat()}
            for e in db.events(job_id, after)]


@app.post("/jobs/{job_id}/events", dependencies=[Depends(require_token)])
def add_event(job_id: str, body: EventIn):
    _require(job_id)
    db.add_event(job_id, body.agent, body.message, body.level)
    return {"ok": True}


@app.get("/jobs/{job_id}/brief")
def get_brief(job_id: str):
    _require(job_id)
    return db.brief(job_id)


@app.post("/jobs/{job_id}/brief", dependencies=[Depends(require_token)])
def set_brief(job_id: str, body: dict):
    _require(job_id)
    db.set_brief(job_id, body)
    return {"ok": True}


@app.get("/jobs/{job_id}/chunks")
def get_chunks(job_id: str):
    _require(job_id)
    return db.chunks(job_id)


@app.post("/jobs/{job_id}/chunks", dependencies=[Depends(require_token)])
def set_chunks(job_id: str, body: list[dict]):
    _require(job_id)
    db.set_chunks(job_id, body)
    return {"ok": True}


@app.get("/jobs/{job_id}/scripts")
def get_scripts(job_id: str):
    _require(job_id)
    return db.scripts(job_id)


@app.post("/jobs/{job_id}/scripts", dependencies=[Depends(require_token)])
def set_script(job_id: str, body: dict):
    """body: {"version": 1, "sentences": [{"claim_id": "c1", "text": "..."}], ...}"""
    _require(job_id)
    version = int(body.pop("version"))
    db.set_script(job_id, version, body)
    return {"ok": True}


@app.get("/jobs/{job_id}/claims")
def get_claims(job_id: str):
    _require(job_id)
    return db.claims(job_id)


@app.post("/jobs/{job_id}/claims", dependencies=[Depends(require_token)])
def set_claims(job_id: str, body: list[dict]):
    _require(job_id)
    db.upsert_claims(job_id, body)
    return {"ok": True}


@app.get("/jobs/{job_id}/reports")
def get_reports(job_id: str):
    _require(job_id)
    return db.reports(job_id)


@app.post("/jobs/{job_id}/reports", dependencies=[Depends(require_token)])
def set_report(job_id: str, body: dict):
    _require(job_id)
    version = int(body.pop("version"))
    db.set_report(job_id, version, body.get("score"), body)
    return {"ok": True}


@app.get("/jobs/{job_id}/outputs")
def get_outputs(job_id: str):
    _require(job_id)
    return db.outputs(job_id)


@app.post("/jobs/{job_id}/outputs", dependencies=[Depends(require_token)])
def set_output(job_id: str, body: dict):
    """body: {"kind": "audio_url", "value": "/audio/abc.wav"}"""
    _require(job_id)
    db.set_output(job_id, body["kind"], str(body["value"]))
    return {"ok": True}
