"""Test helpers: a fake LLM, a sample script and sample source chunks."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from agents.verifier.models import Chunk, Claim, Sentence
from pydantic import BaseModel


class FakeLLM:
    """Stands in for fetch_hackkit.ASI1 in tests.

    Each call to structured() returns the next canned reply, validated against
    the schema the caller asked for. A reply can be a dict, or a function of the
    prompt that returns a dict. Every prompt is recorded in .prompts.
    """

    def __init__(self, *replies: dict[str, Any] | Callable[[str], dict[str, Any]]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def structured(
        self, prompt: str, schema: type[BaseModel], *, system: str | None = None, retries: int = 1
    ) -> Any:
        self.prompts.append(prompt)
        if not self.replies:
            raise AssertionError("FakeLLM got more calls than it has replies")
        reply = self.replies.pop(0)
        return schema.model_validate(reply(prompt) if callable(reply) else reply)


# A 10-sentence pitch for this project, used by the extraction tests.
SCRIPT = [
    Sentence(sentence_id=f"s{i}", text=text)
    for i, text in enumerate(
        [
            "Hackathon pitches overclaim, and nobody checks them.",
            "Verified Pitch Generator turns your project links into a pitch script.",
            "It is built with React and FastAPI.",
            "Three Fetch.ai agents write and check every sentence.",
            "The verifier quotes a source for every claim.",
            "It catches 90% of invented numbers.",
            "Failed claims are rewritten once.",
            "A 3-minute pitch is ready in under 2 minutes.",
            "The final script is turned into audio.",
            "Judges will love it.",
        ],
        start=1,
    )
]


# Source chunks for the judge tests: a README and a dependency file.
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

JUDGE_CLAIMS = [
    Claim(claim_id="s1-c1", sentence_id="s1", text="Built with React", type="tech"),
    Claim(claim_id="s1-c2", sentence_id="s1", text="Built with FastAPI", type="tech"),
    Claim(
        claim_id="s2-c1", sentence_id="s2", text="Catches 90% of invented numbers", type="numeric"
    ),
    Claim(claim_id="s3-c1", sentence_id="s3", text="Supports 3 languages", type="feature"),
]


def claim_ids_in(prompt: str) -> list[str]:
    """The claim ids a judge prompt asks about, in order."""
    return re.findall(r"- claim_id: (\S+)", prompt)


def live_llm() -> Any:
    """A real ASI1 client for tests marked live; skips the test if there is no key.

    Loads .env here, not globally, so other tests never see real secrets.
    """
    import os

    import pytest
    from dotenv import find_dotenv, load_dotenv
    from fetch_hackkit import ASI1

    load_dotenv(find_dotenv(usecwd=True))
    if not os.getenv("ASI_ONE_API_KEY"):
        pytest.skip("needs ASI_ONE_API_KEY in .env")
    return ASI1()
