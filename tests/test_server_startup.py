"""The one-container backend must not look healthy when its agents are down,
and its internal write routes must be protected when a token is set.

Run: .venv/bin/python -m pytest tests/test_server_startup.py -q
"""

import importlib
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASE = 18300


def _env(tmp_path, **extra):
    return {**os.environ, "PYTHON": sys.executable, "PORT": str(BASE), "AGENT_MODE": "local",
            "PRESENT_IGNORE_AGENT_ENV": "1", "JOBSTORE_DB": str(tmp_path / "j.db"),
            "AUDIO_DIR": str(tmp_path / "audio"), "SCRAPER_PORT": str(BASE + 1),
            "PITCH_PORT": str(BASE + 2), "VERIFIER_PORT": str(BASE + 3),
            "TTS_PORT": str(BASE + 4), "READY_TIMEOUT_SEC": "40",
            **{f"{n}_SEED": f"present-startup-{n.lower()}-seed" for n in
               ("SCRAPER", "PITCH", "VERIFIER", "TTS")}, **extra}


def _start(env, output=subprocess.PIPE):
    return subprocess.Popen(["bash", "scripts/start_server.sh"], cwd=ROOT, env=env,
                            stdout=output, stderr=subprocess.STDOUT, text=True,
                            start_new_session=True)


def _stop(proc):
    if proc.poll() is None:
        os.killpg(proc.pid, 15)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, 9)


def _health():
    try:
        r = httpx.get(f"http://127.0.0.1:{BASE}/health", timeout=2)
        return r.status_code, r.json()
    except httpx.HTTPError:
        return None, None


def test_duplicate_seeds_never_report_healthy(tmp_path):
    proc = _start(_env(tmp_path, PITCH_SEED="present-startup-scraper-seed"))
    try:
        healthy = False
        for _ in range(90):
            code, body = _health()
            healthy |= code == 200 and bool(body and body.get("ok"))
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        assert not healthy, "health said ok while agents could not start"
        assert proc.poll() not in (None, 0), "start script must exit with an error"
        assert "same seed" in proc.stdout.read()
    finally:
        _stop(proc)


def test_good_start_reports_every_agent_ready_and_restarts_on_crash(tmp_path):
    log = tmp_path / "supervisor.log"
    with log.open("w") as output:
        proc = _start(_env(tmp_path), output)
    try:
        body = None
        for _ in range(120):
            code, body = _health()
            if code == 200:
                break
            time.sleep(0.5)
        assert body and body["ok"] and set(body["agents"]) == {"scraper", "pitch",
                                                               "verifier", "tts"}
        # an agent dying later takes the whole service down, so the host restarts it
        # only this service's pitch agent (its process group), never another run's
        prefix = "[supervisor] started pitch pid="
        pids = [int(line[len(prefix):]) for line in log.read_text().splitlines()
                if line.startswith(prefix)]
        assert len(pids) == 1 and proc.poll() is None
        assert os.getpgid(pids[0]) == proc.pid
        os.kill(pids[0], 9)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pytest.fail("service kept running after its pitch agent died")
        assert proc.returncode != 0, log.read_text()
    finally:
        _stop(proc)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBSTORE_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("AUDIO_DIR", str(tmp_path / "audio"))
    monkeypatch.setenv("JOBSTORE_TOKEN", "s3cret-test-token")
    import store.db
    import store.main
    importlib.reload(store.db)
    importlib.reload(store.main)

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(store.main, "_send_to_scraper", noop)
    from fastapi.testclient import TestClient
    return TestClient(store.main.app)


def test_internal_writes_need_the_token(client):
    job = client.post("/jobs", json={"urls": ["https://example.com"]})
    assert job.status_code == 200  # the website may create jobs
    j = job.json()["job_id"]
    assert client.get(f"/jobs/{j}").status_code == 200  # and read them
    for path, body in [(f"/jobs/{j}/status", {"status": "done"}),
                       (f"/jobs/{j}/claims", []),
                       (f"/jobs/{j}/outputs", {"kind": "audio_url", "value": "x"}),
                       (f"/jobs/{j}/events", {"agent": "x", "message": "y"})]:
        assert client.post(path, json=body).status_code == 401, path
        ok = client.post(path, json=body, headers={"X-Jobstore-Token": "s3cret-test-token"})
        assert ok.status_code == 200, path


class _FakeAgent:
    """A local HTTP server on an agent's port that answers every request with one
    fixed status and headers, like a crashed or wrong process holding the port."""

    def __init__(self, status: int, headers: dict | None = None):
        import http.server
        import threading

        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def _reply(self):
                self.send_response(outer.status)
                for k, v in (outer.headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_HEAD = do_POST = _reply

            def log_message(self, *a):
                pass

        self.status, self.headers = status, headers
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.mark.parametrize("status,headers", [
    (503, None),                                   # agent says it is unavailable
    (200, None),                                   # something answers, but no readiness
    (200, {"x-uagents-status": "not-ready"}),      # uAgents: address not hosted here
])
def test_health_is_down_unless_the_agent_is_really_ready(client, monkeypatch, status, headers):
    import shared.config
    import store.main

    fake = _FakeAgent(status, headers)
    try:
        monkeypatch.setitem(shared.config.PORTS, "pitch", fake.port)
        monkeypatch.setattr(store.main, "HEALTH_AGENTS", ["pitch"])
        r = client.get("/health")
        assert r.status_code == 503 and r.json() == {"ok": False, "agents": {"pitch": "down"}}
    finally:
        fake.close()


def test_health_ok_when_the_probe_says_ready(client, monkeypatch):
    import shared.config
    import store.main

    fake = _FakeAgent(200, {"x-uagents-status": "ready"})
    try:
        monkeypatch.setitem(shared.config.PORTS, "pitch", fake.port)
        monkeypatch.setattr(store.main, "HEALTH_AGENTS", ["pitch"])
        r = client.get("/health")
        assert r.status_code == 200 and r.json()["agents"] == {"pitch": "ready"}
    finally:
        fake.close()


def test_public_deploy_refuses_to_start_without_token(tmp_path):
    env = _env(tmp_path, RENDER="true")
    env.pop("JOBSTORE_TOKEN", None)
    proc = _start(env)
    try:
        out, _ = proc.communicate(timeout=30)
        assert proc.returncode != 0
        assert "JOBSTORE_TOKEN" in out
        assert "ready on" not in out  # no agent was started
    finally:
        _stop(proc)
