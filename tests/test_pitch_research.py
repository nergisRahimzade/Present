"""Pitch for paper talks: conference / committee audiences, no unsourced numbers.

Run: .venv/bin/python -m pytest tests/test_pitch_research.py -q
"""

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRESENT_IGNORE_AGENT_ENV", "1")
os.environ.setdefault("AGENT_MODE", "local")

import agents.pitch_agent as pa  # noqa: E402

BRIEF = {
    "title": {"value": "Grounded Talks", "chunk_id": "p_0"},
    "abstract": {"value": "Researchers present claims their sources do not back.",
                 "chunk_id": "p_0"},
    "method": {"value": "We align each sentence with a quote from the paper", "chunk_id": "p_1"},
    "results": {"value": "Accuracy rises from 71.2% to 88.4% on 3 benchmarks",
                "chunk_id": "p_2"},
    "limitations": {"value": "We only test English papers", "chunk_id": "p_3"},
}
CHUNKS = [{"chunk_id": "p_2", "text": "Accuracy rises from 71.2% to 88.4% on 3 benchmarks."}]


def test_unsourced_numbers_are_dropped():
    source = "Accuracy rises from 71.2% to 88.4% on 3 benchmarks. Published in 2,024 copies."
    kept, dropped = pa.drop_unsourced_numbers(
        ["Accuracy rises to 88.4%.", "It is 95% accurate.", "We test 3 benchmarks.",
         "The method is simple.", "Printed 2024 times."], source)
    assert kept == ["Accuracy rises to 88.4%.", "We test 3 benchmarks.",
                    "The method is simple.", "Printed 2024 times."]
    assert dropped == ["It is 95% accurate."]


def test_research_tone_defaults_formal_and_keeps_cobys_tones():
    assert pa.research_tone("", "conference") == "formal"
    assert pa.research_tone(None, "committee") == "formal"
    assert pa.research_tone("informal", "conference") == "informal"
    assert pa.research_tone("custom:a 20-year-old researcher", "committee") == \
        "custom:a 20-year-old researcher"


def test_prompt_has_structure_audience_and_number_rule():
    for audience in ("conference", "committee"):
        p = pa.research_prompt(BRIEF, CHUNKS, 8, "formal", audience)
        assert "problem" in p and "method" in p and "main result" in p
        assert "exactly one limitation" in p
        assert "only numbers that appear verbatim" in p
        assert pa.RESEARCH_AUDIENCES[audience] in p
    assert pa.is_research("conference") and pa.is_research("committee")
    assert not pa.is_research("judges") and not pa.is_research("investors")


def test_stub_follows_problem_method_result_limitation():
    s = pa.research_stub(BRIEF)
    assert len(s) == 4
    assert "problem" in s[0] and "method" in s[1].lower()
    assert "result" in s[2] and "limitation" in s[3].lower()
    assert "English" in s[3]


def _run_draft(monkeypatch, brief):
    puts, events = [], []

    async def get(job_id, part):
        return {"brief": brief, "chunks": CHUNKS}[part]

    async def put(job_id, part, body):
        puts.append((part, body))

    async def status(*a, **k):
        pass

    async def event(job_id, agent, msg, level="info"):
        events.append(msg)

    async def no_angle(ctx, job_id, b):
        return "technical"

    for name, fn in (("get", get), ("put", put), ("status", status), ("event", event)):
        monkeypatch.setattr(pa.jobstore, name, fn)
    monkeypatch.setattr(pa, "pick_angle", no_angle)
    monkeypatch.setattr(pa.llm, "available", lambda: False)
    asyncio.run(pa.write_draft(None, "j1"))
    return next(b for p, b in puts if p == "scripts"), events


def test_conference_draft_keyless(monkeypatch):
    script, _ = _run_draft(monkeypatch, {**BRIEF, "audience": "conference", "length_sec": 60})
    assert script["tone"] == "formal"
    assert [s["claim_id"] for s in script["sentences"]] == ["c1", "c2", "c3", "c4"]
    assert "88.4%" in script["sentences"][2]["text"]


def test_llm_number_guard(monkeypatch):
    async def fake_sentences(prompt, tone):
        return ["Talks drift from sources.", "Accuracy rises to 88.4%.",
                "That is 40% better than humans."]

    monkeypatch.setattr(pa.pc, "_sentences", fake_sentences)
    monkeypatch.setattr(pa.llm, "available", lambda: True)
    puts, events = [], []

    async def get(job_id, part):
        return {"brief": {**BRIEF, "audience": "committee"}, "chunks": CHUNKS}[part]

    async def put(job_id, part, body):
        puts.append(body)

    async def nop(*a, **k):
        pass

    async def event(job_id, agent, msg, level="info"):
        events.append(msg)

    async def no_angle(ctx, job_id, b):
        return "technical"

    for name, fn in (("get", get), ("put", put), ("status", nop), ("event", event)):
        monkeypatch.setattr(pa.jobstore, name, fn)
    monkeypatch.setattr(pa, "pick_angle", no_angle)
    asyncio.run(pa.write_draft(None, "j1"))
    texts = [s["text"] for s in puts[-1]["sentences"]]
    assert texts == ["Talks drift from sources.", "Accuracy rises to 88.4%."]
    assert any("number the paper doesn't contain" in e for e in events)


def test_old_audiences_still_use_cobys_writer(monkeypatch):
    script, _ = _run_draft(monkeypatch, {"name": {"value": "Tool"},
                                         "summary": {"value": "A tool that does a thing well."},
                                         "audience": "investors", "length_sec": 60})
    assert script["tone"] == "formal" and script["sentences"]
    script, _ = _run_draft(monkeypatch, {"name": {"value": "Tool"},
                                         "summary": {"value": "A tool that does a thing well."},
                                         "audience": "judges", "length_sec": 60})
    assert script["tone"] == "informal"
