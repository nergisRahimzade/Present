"""Exercise the scraper's chat entry point without network or LLM calls."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("AGENT_SEED_PHRASE", "unit test seed phrase, not a real agent")
os.environ["AGENTVERSE_API_KEY"] = ""
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import agent  # noqa: E402
from brief import chunk_text  # noqa: E402


async def test_prompt_for_links():
    assert "project links" in await agent.on_text(None, SimpleNamespace(text="hello"))


async def test_brief_card(monkeypatch):
    async def build(urls):
        assert urls == ["https://example.org"]
        return SimpleNamespace(problem=SimpleNamespace(value="Lost notes"),
                               solution=SimpleNamespace(value="Search"),
                               features=[SimpleNamespace(value="Tagging"),
                                         SimpleNamespace(value="Export")],
                               tech_stack=[SimpleNamespace(value="FastAPI")]), [], []

    monkeypatch.setattr(agent, "build_brief", build)
    reply = await agent.on_text(None, SimpleNamespace(text="Read https://example.org"))
    assert "**Problem:** Lost notes" in reply and "**Solution:** Search" in reply
    assert "**Features:** Tagging, Export" in reply and "**Tech stack:** FastAPI" in reply
    assert "Built from 1/1 links." in reply


async def test_unreadable_link(monkeypatch):
    async def failed(urls):
        return None, [], urls

    monkeypatch.setattr(agent, "build_brief", failed)
    reply = await agent.on_text(None, SimpleNamespace(text="https://example.org"))
    assert "Couldn't read" in reply and "https://example.org" in reply


def test_chunk_ids_survive_restarts():
    code = "from brief import chunk_text; print(chunk_text('url', 'text')[0].chunk_id)"
    ids = [subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, text=True,
                                   env={**os.environ, "PYTHONHASHSEED": seed}).splitlines()[-1]
           for seed in ("1", "2")]
    assert ids[0] == ids[1]


def test_chunk_ids_distinguish_sources_offsets_and_edits():
    chunks = chunk_text("url", "testtest", 4)
    chunks += chunk_text("other", "test") + chunk_text("url", "edit")
    assert len({chunk.chunk_id for chunk in chunks}) == 4
