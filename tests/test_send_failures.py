"""A downstream agent that is down, or a stage that hangs, must fail the job
with an error naming the agent, instead of leaving it stuck.

Run: .venv/bin/python -m pytest tests/test_send_failures.py -q
"""

import http.server
import importlib
import os
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PY = sys.executable
BASE = 18200


def _serve(directory: Path) -> int:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(directory), **k)

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


def test_pitch_down_fails_job_instead_of_hanging(tmp_path):
    env = {**os.environ, "AGENT_MODE": "local", "PRESENT_IGNORE_AGENT_ENV": "1",
           "JOBSTORE_URL": f"http://127.0.0.1:{BASE}", "JOBSTORE_DB": str(tmp_path / "j.db"),
           "AUDIO_DIR": str(tmp_path / "audio"), "SCRAPER_PORT": str(BASE + 1),
           "PITCH_PORT": str(BASE + 2), "VERIFIER_PORT": str(BASE + 3),
           "TTS_PORT": str(BASE + 4), "ASI_ONE_API_KEY": "", "LLM_API_KEY": "",
           **{f"{n}_SEED": f"present-test-{n.lower()}-seed" for n in
              ("SCRAPER", "PITCH", "VERIFIER", "TTS")}}
    procs = [subprocess.Popen([PY, "-m", "uvicorn", "store.main:app", "--port", str(BASE)],
                              cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL),
             subprocess.Popen([PY, "-m", "agents.scraper_agent"], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    try:
        url = f"http://127.0.0.1:{BASE}"
        for _ in range(60):
            try:
                httpx.get(f"{url}/health", timeout=1)
                httpx.get(f"http://127.0.0.1:{BASE + 1}/", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.5)
        time.sleep(2)
        port = _serve(ROOT / "tests" / "fixtures")
        job_id = httpx.post(f"{url}/jobs", json={
            "urls": [f"http://127.0.0.1:{port}/demo_project.html"]}).json()["job_id"]
        job = {}
        for _ in range(60):
            job = httpx.get(f"{url}/jobs/{job_id}").json()
            if job["status"] in {"done", "failed"}:
                break
            time.sleep(0.5)
        assert job["status"] == "failed", job["status"]
        assert job["error"].startswith("scraper:") and "pitch agent" in job["error"]
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=10)


def test_watchdog_fails_a_stuck_stage(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBSTORE_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("AUDIO_DIR", str(tmp_path / "audio"))
    monkeypatch.setenv("STAGE_TIMEOUT_SEC", "60")
    import store.db
    import store.main
    importlib.reload(store.db)
    importlib.reload(store.main)
    store.db.create_job("j1", ["https://x"], 60, "judges")
    store.db.set_status("j1", "writing")
    store.db.create_job("j2", ["https://x"], 60, "judges")
    store.db.set_status("j2", "done")
    assert store.main.fail_stale_jobs(now=time.time() + 30) == []  # still within the limit
    assert store.main.fail_stale_jobs(now=time.time() + 120) == ["j1"]
    job = store.db.job("j1")
    assert job["status"] == "failed" and job["error"].startswith("pitch:")
    assert store.db.job("j2")["status"] == "done"


def _fresh_store(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBSTORE_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("AUDIO_DIR", str(tmp_path / "audio"))
    monkeypatch.setenv("STAGE_TIMEOUT_SEC", "60")
    import store.db
    import store.main
    importlib.reload(store.db)
    importlib.reload(store.main)
    return store.db, store.main


def test_failed_job_stays_failed_when_a_late_agent_finishes(tmp_path, monkeypatch):
    db, main = _fresh_store(tmp_path, monkeypatch)
    db.create_job("j", ["https://x"], 60, "judges")
    db.set_status("j", "verifying")
    assert main.fail_stale_jobs(now=time.time() + 120) == ["j"]
    db.set_status("j", "tts")   # the verifier was only slow, not down
    db.set_status("j", "done")  # and TTS finishes later
    job = db.job("j")
    assert job["status"] == "failed" and job["error"].startswith("verifier:")


def test_done_job_is_never_failed_afterwards(tmp_path, monkeypatch):
    db, main = _fresh_store(tmp_path, monkeypatch)
    db.create_job("j", ["https://x"], 60, "judges")
    db.set_status("j", "done")
    db.set_status("j", "failed", error="pitch: too late")
    assert db.job("j")["status"] == "done" and db.job("j")["error"] is None


def test_watchdog_does_not_fail_a_job_that_completes_during_the_check(tmp_path, monkeypatch):
    db, main = _fresh_store(tmp_path, monkeypatch)
    db.create_job("j", ["https://x"], 60, "judges")
    db.set_status("j", "tts")
    real_stale = db.stale_jobs

    def stale_then_complete(older_than):
        rows = real_stale(older_than)   # the watchdog sees the job as stale...
        db.set_status("j", "done")      # ...and TTS finishes right then
        return rows

    monkeypatch.setattr(main.db, "stale_jobs", stale_then_complete)
    assert main.fail_stale_jobs(now=time.time() + 120) == []
    assert db.job("j")["status"] == "done"
