"""Supervisor for the one-container backend (used by scripts/start_server.sh).

1. Starts the four pipeline agents.
0. On a public deploy (RENDER or PUBLIC_DEPLOY=1 set) refuses to start without
   JOBSTORE_TOKEN, so the job store's internal write routes are never left open.
2. Waits until each one passes the uAgents readiness probe for its own address
   (shared/readiness.py; READY_TIMEOUT_SEC, default 60). If one exits or never
   becomes ready, everything is stopped and this exits 1,
   so the host (e.g. Render) shows a failed deploy instead of a healthy one.
3. Starts the job store on $PORT with HEALTH_AGENTS set, so /health reports
   every agent and returns 503 if one is not answering.
4. If any process dies later, stops the rest and exits 1, so the host restarts
   the whole service.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.config import PORTS  # noqa: E402
from shared.readiness import agent_ready  # noqa: E402

PY = os.getenv("PYTHON", sys.executable)
AGENTS = ["scraper", "pitch", "verifier", "tts"]
procs: dict[str, subprocess.Popen] = {}


def stop_all(code: int) -> None:
    for p in procs.values():
        if p.poll() is None:
            p.terminate()
    deadline = time.time() + 10
    for p in procs.values():
        try:
            p.wait(timeout=max(deadline - time.time(), 0.1))
        except subprocess.TimeoutExpired:
            p.kill()
    sys.exit(code)


def public_deploy() -> bool:
    return bool(os.getenv("RENDER")) or os.getenv("PUBLIC_DEPLOY", "") == "1"


def main() -> None:
    if public_deploy() and not os.getenv("JOBSTORE_TOKEN", "").strip():
        print("[supervisor] public deploy without JOBSTORE_TOKEN: the job store's internal "
              "write routes would be open to anyone. Set JOBSTORE_TOKEN (any long random "
              "string) and redeploy.", flush=True)
        sys.exit(1)
    port = os.getenv("PORT", "8000")
    os.environ.setdefault("JOBSTORE_URL", f"http://127.0.0.1:{port}")
    signal.signal(signal.SIGTERM, lambda *_: stop_all(0))
    signal.signal(signal.SIGINT, lambda *_: stop_all(0))

    for a in AGENTS:
        procs[a] = subprocess.Popen([PY, "-m", f"agents.{a}_agent"], cwd=ROOT)
        print(f"[supervisor] started {a} pid={procs[a].pid}", flush=True)

    deadline = time.time() + float(os.getenv("READY_TIMEOUT_SEC", "60"))
    waiting = set(AGENTS)
    while waiting:
        for a in list(waiting):
            if procs[a].poll() is not None:
                print(f"[supervisor] {a} agent exited during startup "
                      f"(code {procs[a].returncode}); stopping.", flush=True)
                stop_all(1)
            if agent_ready(a):
                waiting.discard(a)
                print(f"[supervisor] {a} agent ready on :{PORTS[a]}", flush=True)
        if waiting and time.time() > deadline:
            print(f"[supervisor] not ready in time: {', '.join(sorted(waiting))}; stopping.",
                  flush=True)
            stop_all(1)
        time.sleep(0.5)

    env = {**os.environ, "HEALTH_AGENTS": ",".join(AGENTS)}
    procs["store"] = subprocess.Popen(
        [PY, "-m", "uvicorn", "store.main:app", "--host", "0.0.0.0", "--port", port],
        cwd=ROOT, env=env)

    while True:
        for name, p in procs.items():
            if p.poll() is not None:
                print(f"[supervisor] {name} exited (code {p.returncode}); stopping the "
                      "service so it gets restarted.", flush=True)
                stop_all(1)
        time.sleep(1)


if __name__ == "__main__":
    main()
