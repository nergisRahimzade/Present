"""The Verifier finishes the job itself: extras, the audio note, then done.

Run: .venv/bin/python -m pytest tests/test_verifier_finish.py -q
"""

import asyncio
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import verifier_agent as verifier  # noqa: E402
from shared.bought import BoughtError  # noqa: E402


class Ctx:
    logger = logging.getLogger("test")


@pytest.fixture
def log(monkeypatch):
    log = []

    async def put(job_id, part, data):
        log.append((data["kind"], data["value"]))

    async def get(job_id, part):
        return {} if part == "brief" else [{"sentences": [{"text": "Hi."}]}]

    async def status(job_id, s, *args, **kwargs):
        log.append(("status", s))

    async def event(*args, **kwargs):
        pass

    for name, fn in {"put": put, "get": get, "status": status, "event": event}.items():
        monkeypatch.setattr(verifier.jobstore, name, fn)
    return log


def test_job_finishes_when_both_bought_agents_fail(monkeypatch, log):
    async def ask(*args, **kwargs):
        raise BoughtError("timed out")

    monkeypatch.setattr(verifier.chat, "ask_or_raise", ask)
    asyncio.run(verifier.finish_job(Ctx, "j"))
    assert log[-1] == ("status", "done")
    assert dict(log[:-1]) == {"audio_error": "Audio not included", "judge_error": "timed out",
                              "slides_error": "timed out"}


def test_job_finishes_when_extras_crash(monkeypatch, log):
    async def crash(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(verifier, "run_extras", crash)
    asyncio.run(verifier.finish_job(Ctx, "j"))
    assert log == [("audio_error", "Audio not included"), ("status", "done")]


def test_done_waits_for_the_paper_check(monkeypatch, log):
    async def extras(*args):
        pass

    async def check():
        await asyncio.sleep(0.1)
        log.append(("paper_score", "1"))

    async def run():
        verifier._paper_checks["j"] = asyncio.create_task(check())
        await verifier.finish_job(Ctx, "j")

    monkeypatch.setattr(verifier, "run_extras", extras)
    monkeypatch.setattr(verifier, "_paper_checks", {})
    asyncio.run(run())
    assert log[-2:] == [("paper_score", "1"), ("status", "done")]
