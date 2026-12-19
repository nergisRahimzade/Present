"""End-to-end smoke test: job store + 3 pipeline agents, no API keys needed.

Starts everything on spare ports with a throwaway database, serves a local
fixture page, runs a fake "bought" slides agent and points the persona and judge agents
at a dead address, then checks:
  1. a good job runs scrape -> pitch -> verify -> fix -> verify -> done,
     with the persona vote falling back to "technical", the deck from the slides
     agent, and a judge_error and audio_error saved
  2. a job whose only link is dead ends as "failed" with an error message

Run from the repo root:  .venv/bin/python tests/smoke_test.py
(Windows: .venv/Scripts/python.exe tests/smoke_test.py)
With the real ASI:One LLM from .env:  .venv/bin/python tests/smoke_test.py --llm
With Coby's HackAgent as the Pitch step (agents/pitch/agent.py, needs `uv sync`
in agents/pitch first):  .venv/bin/python tests/smoke_test.py --hackkit-pitch
"""

from __future__ import annotations

import http.server
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "tests" / "fixtures"
PY = sys.executable
BASE = 18000  # spare ports so a running dev stack is not disturbed
USE_LLM = "--llm" in sys.argv
HACKKIT_PITCH = "--hackkit-pitch" in sys.argv
# Agent replies contain symbols like ✓. Windows consoles and pipes default to cp1252,
# which can't encode them, so every Python process here writes UTF-8 instead.
UTF8 = {"PYTHONIOENCODING": "utf-8"}
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def serve_fixtures() -> int:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(FIXTURES), **k)

        def log_message(self, *a):
            pass

    handler = Quiet
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


FAKE_SLIDES_SEED = "present-smoke-fake-slides-seed"
DEAD_PERSONA_SEED = "present-smoke-dead-persona-seed"
PROBE_SEED = "present-smoke-chat-probe-seed"
FAKE_DECK = "http://127.0.0.1:{port}/deck.pptx"


def _addr(seed: str) -> str:
    from uagents_core.identity import Identity

    return Identity.from_seed(seed, 0).address


def start_stack(tmp: Path, fixture_port: int) -> tuple[list[subprocess.Popen], str, dict]:
    slides_addr, persona_addr = _addr(FAKE_SLIDES_SEED), _addr(DEAD_PERSONA_SEED)
    env = {
        **os.environ,
        **UTF8,
        # numpy's OpenBLAS reserves memory per CPU thread in each of the ~7 processes;
        # on a machine short of memory an agent then dies at import. One thread is plenty.
        "OPENBLAS_NUM_THREADS": "1",
        "AGENT_MODE": "local",
        # throwaway seeds, so the test never runs under the team's real identities
        "PRESENT_IGNORE_AGENT_ENV": "1",
        **{f"{n}_SEED": f"present-smoke-{n.lower()}-seed" for n in
           ("SCRAPER", "PITCH", "VERIFIER")},
        "JOBSTORE_URL": f"http://127.0.0.1:{BASE}",
        "JOBSTORE_DB": str(tmp / "jobs.db"),
        "AUDIO_DIR": str(tmp / "audio"),
        "SCRAPER_PORT": str(BASE + 1), "PITCH_PORT": str(BASE + 2),
        "VERIFIER_PORT": str(BASE + 3),
        "SOURCE_AGENT_ADDRESS": "",
        "SLIDES_AGENT_ADDRESS": slides_addr,
        "PERSONA_AGENT_ADDRESS": persona_addr, "JUDGE_AGENT_ADDRESS": persona_addr,
        "LOCAL_PEERS": f"{slides_addr}=http://127.0.0.1:{BASE + 10}/submit,"
                       f"{persona_addr}=http://127.0.0.1:{BASE + 11}/submit,"
                       f"{_addr(PROBE_SEED)}=http://127.0.0.1:{BASE + 12}/submit",
        "BOUGHT_TIMEOUT_SEC": "4",
        "FAKE_PORT": str(BASE + 10), "FAKE_SEED": FAKE_SLIDES_SEED,
        "FAKE_REPLIES": f"Here is your deck: {FAKE_DECK.format(port=fixture_port)}",
    }
    if not USE_LLM:  # force the keyless stub path even if .env has keys
        env.update({"ASI_ONE_API_KEY": "", "LLM_API_KEY": ""})
    logs = tmp / "logs"
    logs.mkdir()
    cmds = {"store": [PY, "-m", "uvicorn", "store.main:app", "--port", str(BASE)]}
    for a in ["scraper", "pitch", "verifier"]:
        cmds[a] = [PY, "-m", f"agents.{a}_agent"]
    if HACKKIT_PITCH:
        pitch_py = ROOT / "agents" / "pitch" / ".venv" / "bin" / "python"
        cmds["pitch"] = [str(pitch_py), "agents/pitch/agent.py"]
        env.update({"AGENT_SEED_PHRASE": env["PITCH_SEED"], "AGENTVERSE_API_KEY": ""})
    cmds["fake_slides"] = [PY, "tests/fake_bought_agent.py"]
    procs = [subprocess.Popen(c, cwd=ROOT, env=env, stdout=open(logs / f"{n}.log", "w"),
                              stderr=subprocess.STDOUT) for n, c in cmds.items()]
    url = f"http://127.0.0.1:{BASE}"
    for _ in range(60):
        try:
            httpx.get(f"{url}/health", timeout=1)
            httpx.get(f"http://127.0.0.1:{BASE + 1}/", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.5)
    time.sleep(2)  # let the agents finish starting
    return procs, url, env


def chat(env: dict, target_name: str, text: str, timeout: float = 120) -> str:
    """What an ASI:One user would get back from one of our agents."""
    from uagents_core.identity import Identity

    def address_for(name: str) -> str:
        return Identity.from_seed(env[f"{name.upper()}_SEED"], 0).address

    penv = {**env, "PROBE_PORT": str(BASE + 12), "PROBE_SEED": PROBE_SEED,
            "PROBE_TARGET": address_for(target_name), "PROBE_TEXT": text}
    out = subprocess.run([PY, "tests/chat_probe.py"], cwd=ROOT, env=penv, capture_output=True,
                         encoding="utf-8", errors="replace", timeout=timeout)
    return out.stdout.split("REPLY:", 1)[-1].strip() if "REPLY:" in out.stdout else ""


def wait_for(url: str, job_id: str, timeout: float = 240 if USE_LLM else 90) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = httpx.get(f"{url}/jobs/{job_id}").json()
        if job["status"] in {"done", "failed"}:
            return job
        time.sleep(1)
    raise AssertionError(f"job {job_id} stuck in {job['status']}")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="present-smoke-"))
    port = serve_fixtures()
    procs, url, env = start_stack(tmp, port)
    ok = True
    try:
        # 1. happy path
        r = httpx.post(f"{url}/jobs", json={
            "urls": [f"http://127.0.0.1:{port}/demo_project.html",
                     f"http://127.0.0.1:{port}/missing.html"],
            "length_sec": 60, "audience": "judges"})
        r.raise_for_status()
        job = wait_for(url, r.json()["job_id"])
        events = httpx.get(f"{url}/jobs/{job['job_id']}/events").json()
        for e in events:
            print(f"   [{e['agent']}] {e['level']}: {e['message']}")
        checks = {
            "status is done": job["status"] == "done",
            "script has sentences": bool(job["script"] and job["script"]["sentences"]),
            "every claim has a verdict": all(c["verdict"] for c in job["claims"]),
            # a real LLM may get everything right first time, so no fix pass
            "fix loop ran (version 2)": USE_LLM or (job["script"]
                                                    and job["script"]["version"] == 2),
            "score after >= before": job["score_before"] is not None and (
                job["score_after"] is None or job["score_after"] >= job["score_before"]),
            "dead link skipped with warning": any(e["level"] == "warning" and "missing" in
                                                  e["message"] for e in events),
            "persona down -> angle technical": job["angle"] == "technical",
            "deck from bought slides agent": job["outputs"].get("slides_url")
            == FAKE_DECK.format(port=port),
            "judge down -> judge_error, still done": bool(job["outputs"].get("judge_error")),
            "no audio, with a note": not job["audio_url"]
            and job["audio_error"] == "Audio not included",
            "website fields present": all(k in job for k in (
                "agents", "warnings", "sources", "score_v1", "score_v2", "credits",
                "rejected_evidence")) and [a["status"] for a in job["agents"]] == ["done"] * 3,
        }
        print(f"   score before {job['score_before']}, after {job['score_after']}")
        for sent in (job["script"] or {}).get("sentences", []):
            # a sentence may have several atomic claims; show the first one's verdict
            verdict = next((c["verdict"] for c in job["claims"]
                            if c["sentence_id"] == sent["sentence_id"]), "?")
            print(f"   [{verdict}] {sent['text']}")

        # 2. failure path
        r = httpx.post(f"{url}/jobs", json={"urls": [f"http://127.0.0.1:{port}/nope.html"]})
        bad = wait_for(url, r.json()["job_id"], timeout=30)
        checks["dead-only job fails"] = bad["status"] == "failed" and bool(bad["error"])
        print(f"   failed job error: {bad['error']}")

        # 3. ASI:One chat: verifier standalone, and links -> full pitch via the scraper
        page = f"http://127.0.0.1:{port}/demo_project.html"
        answer = chat(env, "verifier", f"EchoNotes exports meeting notes to Markdown. {page}")
        print("   verifier chat:", answer.splitlines()[0] if answer else "(no reply)")
        checks["chat: verifier gives verdict + quote"] = "supported" in answer and ">" in answer
        answer = chat(env, "scraper", f"Pitch this please {page}")
        print("   scraper chat:", answer.splitlines()[0] if answer else "(no reply)")
        checks["chat: links -> verified pitch"] = "Verified pitch" in answer
        checks["chat: no links -> help"] = "Paste" in chat(env, "pitch", "hi")

        for name, passed in checks.items():
            print(f"{'PASS' if passed else 'FAIL'}  {name}")
            ok &= bool(passed)
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=10)
    if not ok:
        print(f"Logs: {tmp / 'logs'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
