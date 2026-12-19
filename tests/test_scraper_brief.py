"""A brief with nothing in it must fail the job, never reach the Pitch agent.

Run: .venv/bin/python -m pytest tests/test_scraper_brief.py -q
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("AGENT_MODE", "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import scraper_agent as scraper  # noqa: E402
from shared.messages import JobRequest  # noqa: E402

URL = "https://example.org"
FACT = {"value": "Exports notes", "chunk_id": "k0"}
TITLE = {"value": "EchoNotes", "chunk_id": "k0"}


def run_process(monkeypatch, llm, has_key=True, page="# EchoNotes\n- Exports notes",
                glasser_key=""):
    """Run one job with the network, job store and LLM replaced."""
    log = {"sent": [], "failed": [], "events": []}

    class FakeASI1:
        async def structured(self, prompt, schema):
            return llm(schema)

    async def fetch(client, url):
        return [(url, page)]

    async def put(job_id, part, data):
        log[part] = data

    async def event(job_id, agent, message, level="info"):
        log["events"].append(message)

    async def status(*args, **kwargs):
        pass

    async def send_next(ctx, to, msg):
        log["sent"].append(to)

    async def fail(job_id, agent, exc):
        log["failed"].append(str(exc))

    class Ctx:
        class logger:
            exception = staticmethod(lambda *a: None)

    monkeypatch.setenv("GLASSER_API_KEY", glasser_key)  # blank: never a paid search in tests
    monkeypatch.setattr(scraper, "ASI1", FakeASI1)
    monkeypatch.setattr(scraper.llm, "available", lambda: has_key)
    monkeypatch.setattr(scraper, "fetch_url", fetch)
    for name, fn in {"put": put, "event": event, "status": status,
                     "send_next": send_next, "fail": fail}.items():
        monkeypatch.setattr(scraper.jobstore, name, fn)
    req = JobRequest(job_id="j", urls=[URL], length_sec=60, audience="judges", tone="formal")
    asyncio.run(scraper._process(Ctx, req))
    return log


@pytest.mark.parametrize("fields", [
    {},
    {"title": TITLE},  # a title alone is not enough
    {"features": [FACT]},  # neither title nor abstract
    {"abstract": {"value": "Invented", "chunk_id": "k99"}},  # cites a chunk that doesn't exist
    {"title": TITLE, "features": [{"value": "  ", "chunk_id": "k0"}]},
])
def test_empty_brief_fails_the_job(monkeypatch, fields):
    log = run_process(monkeypatch, lambda schema: schema(**fields))
    assert log["sent"] == []
    assert len(log["failed"]) == 1 and "don't say enough" in log["failed"][0]
    assert not any("Brief ready" in e for e in log["events"])


def test_llm_error_is_retried_once_then_uses_the_rule_based_brief(monkeypatch):
    calls = []

    def down(schema):
        calls.append(1)
        raise scraper.ASI1Error("down")

    log = run_process(monkeypatch, down)
    assert len(calls) == 2
    assert log["sent"] == ["pitch"] and log["failed"] == []
    assert log["brief"]["title"]["value"] == "EchoNotes"
    assert any("rule-based" in e for e in log["events"])


def test_partial_brief_still_goes_to_pitch(monkeypatch):
    log = run_process(monkeypatch, lambda schema: schema(title=TITLE, features=[FACT]))
    assert log["sent"] == ["pitch"] and log["failed"] == []
    assert log["brief"]["features"] == [{**FACT, "source": URL}]
    assert log["brief"]["name"] == log["brief"]["title"] == {**TITLE, "source": URL}
    assert log["brief"]["abstract"] is None and log["brief"]["tone"] == "formal"
    assert log["brief"]["paper_url"] == URL


def test_without_a_key_the_rule_based_brief_is_used_and_flagged(monkeypatch):
    def unused(schema):
        raise AssertionError("the LLM must not be called without a key")

    log = run_process(monkeypatch, unused, has_key=False)
    assert log["sent"] == ["pitch"] and log["failed"] == []
    assert log["brief"]["name"] == {**TITLE, "source": URL}
    assert any("rule-based" in e for e in log["events"])


@pytest.mark.parametrize("page, kept", [
    ("The simplified method is more vulnerable if an attacker overpowers the network.", False),
    ("We leave the investigation of reasons for this open for future\nwork.", True),
    ("A limitation of our study is its size.", True),
])
def test_limitations_need_the_authors_own_words(monkeypatch, page, kept):
    claim = {"value": "It has a weakness", "chunk_id": "k0"}
    log = run_process(monkeypatch, lambda schema: schema(title=TITLE, abstract=FACT,
                                                         limitations=claim), page=page)
    assert log["brief"]["limitations"] == ({**claim, "source": URL} if kept else None)


@pytest.mark.parametrize("key", ["", "dummy"])
def test_glasser_runs_only_with_a_key(monkeypatch, key):
    searches = []

    async def search(title):
        searches.append(title)
        return []

    monkeypatch.setattr(scraper.glasser, "search", search)
    log = run_process(monkeypatch, lambda schema: schema(title=TITLE, features=[FACT]),
                      glasser_key=key)
    assert len(searches) == (1 if key else 0)
    assert ("Glasser skipped: no GLASSER_API_KEY set" in log["events"]) == (not key)
    assert log["sent"] == ["pitch"] and log["failed"] == []
