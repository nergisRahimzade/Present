"""Test helpers: a fake LLM with a call log, a fake job store, sample chunks."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from agents.verifier.extract import SYSTEM as EXTRACT_SYSTEM
from agents.verifier.models import Chunk, Claim, Sentence
from pydantic import BaseModel

Reply = dict[str, Any] | Callable[[str], dict[str, Any]] | Exception


class FakeLLM:
    """Stands in for llm.LLMClient. Each complete_json() call returns the next reply
    (a dict, a function of the user prompt, or an exception to raise), validated
    against the schema the caller asked for. Every call is logged in .calls."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []  # (system, user)

    @property
    def prompts(self) -> list[str]:
        return [user for _, user in self.calls]

    async def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> dict:
        self.calls.append((system, user))
        if not self.replies:
            raise AssertionError("FakeLLM got more calls than it has replies")
        return _answer(self.replies.pop(0), user, schema)


class RoutingLLM(FakeLLM):
    """A fake that answers extraction and judge calls with two functions of the prompt."""

    def __init__(self, extract: Reply, judge: Reply) -> None:
        super().__init__()
        self.extract, self.judge = extract, judge

    async def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> dict:
        self.calls.append((system, user))
        return _answer(self.extract if system == EXTRACT_SYSTEM else self.judge, user, schema)

    @property
    def judge_prompts(self) -> list[str]:
        return [u for s, u in self.calls if s != EXTRACT_SYSTEM]


def _answer(reply: Reply, user: str, schema: type[BaseModel]) -> dict:
    if isinstance(reply, Exception):
        raise reply
    data = reply(user) if callable(reply) else reply
    return schema.model_validate(data).model_dump()


def claim_ids_in(prompt: str) -> list[str]:
    """The claim ids a judge prompt asks about, in order."""
    return re.findall(r"^### claim_id: (\S+)", prompt, re.MULTILINE)


def claim_text_in(prompt: str, claim_id: str) -> str:
    match = re.search(
        rf"^### claim_id: {re.escape(claim_id)}\ntype: .*\nclaim: (.*)$", prompt, re.MULTILINE
    )
    assert match, claim_id
    return match.group(1)


class FakeStore:
    """In-memory job store with the methods pipeline.Store needs."""

    def __init__(self, job_id: str = "job1", chunks: list[dict] | None = None,
                 urls: list[str] | None = None, brief: dict | None = None) -> None:  # fmt: skip
        self.job_id = job_id
        self.urls = urls or []
        self._brief = brief
        self._chunks = list(chunks or [])
        self.scripts: dict[int, dict] = {}
        self.rows: dict[tuple[str, int], dict] = {}
        self._reports: list[dict] = []
        self.outputs: dict[str, str] = {}
        self.statuses: list[str] = []
        self.events: list[tuple[str, str]] = []  # (level, message)

    def add_script(self, version: int, sentences: list[tuple[str, str]]) -> None:
        self.scripts[version] = {
            "version": version,
            "sentences": [{"claim_id": sid, "text": text} for sid, text in sentences],
        }

    async def job(self) -> dict:
        return {"job_id": self.job_id, "urls": self.urls}

    async def brief(self) -> dict | None:
        return self._brief

    async def script(self, version: int) -> dict | None:
        return self.scripts.get(version)

    async def chunks(self) -> list[dict]:
        return list(self._chunks)

    async def put_chunks(self, items: list[dict]) -> None:
        self._chunks = list(items)

    async def claims(self) -> list[dict]:
        return [{"job_id": self.job_id, **r} for r in self.rows.values()]

    async def put_claims(self, items: list[dict]) -> None:
        for item in items:
            self.rows[(item["claim_id"], item["version"])] = item

    async def reports(self) -> list[dict]:
        return list(self._reports)

    async def put_report(self, report: dict) -> None:
        self._reports.append(report)

    async def set_output(self, kind: str, value: object) -> None:
        self.outputs[kind] = str(value)

    async def set_status(self, status: str) -> None:
        self.statuses.append(status)

    async def event(self, message: str, level: str = "info") -> None:
        self.events.append((level, message))

    def claims_of(self, version: int) -> dict[str, dict]:
        """Claim rows of one version, keyed by claim text."""
        return {r["text"]: r for (_, v), r in self.rows.items() if v == version}


class Outbox:
    """Records what the pipeline sends."""

    def __init__(self) -> None:
        self.fix: list[list[str]] = []
        self.verified: list[float] = []

    async def send_fix(self, failed: list[str]) -> None:
        self.fix.append(failed)

    async def send_verified(self, score: float) -> None:
        self.verified.append(score)


# A small script and sources for unit tests.
SCRIPT = [
    Sentence(sentence_id="s1", text="Verified Pitch Generator is built with React and FastAPI."),
    Sentence(sentence_id="s2", text="It catches 90% of invented numbers."),
    Sentence(sentence_id="s3", text="Thank you!"),
]

README = "https://github.com/example/pitch/blob/main/README.md"
CHUNKS = [
    Chunk(
        chunk_id="k1",
        url=README,
        text="Verified Pitch Generator turns project links into a pitch script. "
        "The website is built with React and Vite.",
    ),
    Chunk(
        chunk_id="k2",
        url=README,
        text="The verifier checks every claim against the sources. In our tests it caught "
        "72% of invented numbers.",
    ),
    Chunk(
        chunk_id="k3",
        url="https://github.com/example/pitch/blob/main/requirements.txt",
        text="uagents\nfastapi\nuvicorn\nhttpx",
    ),
]


def tech(claim_id: str, text: str, entity: str | None) -> Claim:
    return Claim(claim_id=claim_id, sentence_id="s1", text=text, type="tech", entity=entity)


def live_llm() -> Any:
    """The real LLM client for tests marked live; skips without a key.

    Loads .env here, not globally, so other tests never see real secrets.
    """
    import pytest
    from agents.verifier.llm import LLMClient, available
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    if not available():
        pytest.skip("needs ASI_ONE_API_KEY or LLM_API_KEY in .env")
    return LLMClient()
