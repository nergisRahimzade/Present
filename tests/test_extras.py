"""Mock Judge and Santa's Slides: what is sent, parsed and saved.

Run: .venv/bin/python -m pytest tests/test_extras.py -q
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import extras  # noqa: E402
from shared.bought import BoughtError, Reply  # noqa: E402

BRIEF = {"title": {"value": "A Paper"},
         "abstract": {"value": "One. Two https://x.io/a here. Three. Four."}}
QUESTIONS = "Here you go!\n\n" + "\n".join(f"{i}. **Why {i}?**" for i in range(1, 6)) + "\n\nGood luck!"


class Ctx:
    class logger:
        exception = staticmethod(lambda *a: None)


def run(monkeypatch, judge, slides, delay=0.0):
    saved, sent = {}, {}

    async def get(job_id, part):
        return BRIEF if part == "brief" else [{"sentences": [{"text": "Hi."}, {"text": "Bye."}]}]

    async def put(job_id, part, data):
        assert part == "outputs" and isinstance(data["value"], str)
        saved[data["kind"]] = data["value"]

    async def event(*args, **kwargs):
        pass

    class Chat:
        async def ask_or_raise(self, ctx, kind, text, timeout):
            sent[kind] = text
            await asyncio.sleep(delay)
            reply = {"JUDGE": judge, "SLIDES": slides}[kind]
            if isinstance(reply, Exception):
                raise reply
            return reply

    for name, fn in {"get": get, "put": put, "event": event}.items():
        monkeypatch.setattr(extras.jobstore, name, fn)
    asyncio.run(extras.run_extras(Ctx, Chat(), "j"))
    return saved, sent


def test_both_results_are_saved_and_asked_at_once(monkeypatch):
    start = time.monotonic()
    saved, sent = run(monkeypatch, Reply(QUESTIONS), Reply("Deck", ["https://x/d.pptx?sig=1"]), 0.4)
    assert time.monotonic() - start < 0.75
    assert json.loads(saved["judge_questions"]) == [f"Why {i}?" for i in range(1, 6)]
    assert saved["slides_url"] == "https://x/d.pptx?sig=1" and len(saved) == 2
    assert sent["JUDGE"] == "all five: A Paper. One. Two here. Three."
    assert sent["SLIDES"] == "Hi. Bye. style: paper, slides: 6, for: researchers, no snow"


@pytest.mark.parametrize("judge, slides, expected", [
    (BoughtError("timed out"), BoughtError("timed out"),
     {"judge_error": "timed out", "slides_error": "timed out"}),
    (Reply("?"), Reply(" "),
     {"judge_error": "the reply didn't have five questions", "slides_error": "the reply was empty"}),
    (Reply("1. Only one?"), Reply("Slide 1: Intro"),
     {"judge_error": "the reply didn't have five questions", "slides_outline": "Slide 1: Intro"}),
    (OSError("down"), Reply("Get it: https://x/d.pptx"),
     {"judge_error": "something went wrong", "slides_url": "https://x/d.pptx"}),
])
def test_errors_and_fallbacks(monkeypatch, judge, slides, expected):
    assert run(monkeypatch, judge, slides)[0] == expected
