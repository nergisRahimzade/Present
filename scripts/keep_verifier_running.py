"""Keep the Verifier online on ASI:One: run it in mailbox mode and restart it if it stops.

    .venv/Scripts/python.exe scripts/keep_verifier_running.py      # Windows
    .venv/bin/python scripts/keep_verifier_running.py              # macOS / Linux

What it does:
1. Refuses to start if the Verifier's port is already taken: one seed may run
   on one machine at a time, and a second copy would fight the first for the
   Agentverse mailbox.
2. Starts `python -m agents.verifier_agent` with AGENT_MODE=mailbox, one
   OpenBLAS thread (the agent fails to start when memory is low otherwise) and
   UTF-8 output.
3. If the agent exits, waits and starts it again: 5 s at first, doubling up
   to 5 min while it keeps failing, and back to 5 s once a run lasted 10 min.
4. Ctrl+C (or the scheduled task stopping) stops the agent too.

Output goes to logs/verifier-always-on.log (gitignored). Run it at logon with
scripts/install_verifier_task.ps1. For 24/7 without a laptop, see
docs/DEPLOY.md, "Always on".
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.config import PORTS  # noqa: E402

LOG = ROOT / "logs" / "verifier-always-on.log"
FIRST_WAIT_S = 5
MAX_WAIT_S = 300
HEALTHY_RUN_S = 600


def log(message: str) -> None:
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} [supervisor] {message}\n")


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def agent_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        AGENT_MODE="mailbox",
        OPENBLAS_NUM_THREADS="1",
        PYTHONIOENCODING="utf-8",
        PYTHONUNBUFFERED="1",
    )
    return env


def run_once() -> int:
    """Run the agent until it exits; return its exit code."""
    with LOG.open("a", encoding="utf-8") as out:
        agent = subprocess.Popen(
            [sys.executable, "-m", "agents.verifier_agent"],
            cwd=ROOT,
            env=agent_env(),
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            return agent.wait()
        except BaseException:
            agent.terminate()
            try:
                agent.wait(timeout=10)
            except subprocess.TimeoutExpired:
                agent.kill()
            raise


def main() -> int:
    port = PORTS["verifier"]
    if port_in_use(port):
        log(f"port {port} is already in use: the Verifier is probably running. Not starting a second copy.")
        return 1
    wait = FIRST_WAIT_S
    try:
        while True:
            log("starting the Verifier in mailbox mode")
            started = time.monotonic()
            code = run_once()
            ran = time.monotonic() - started
            if ran >= HEALTHY_RUN_S:
                wait = FIRST_WAIT_S
            log(f"the Verifier exited with code {code} after {ran:.0f} s; restarting in {wait} s")
            time.sleep(wait)
            wait = min(wait * 2, MAX_WAIT_S)
    except KeyboardInterrupt:
        log("stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
