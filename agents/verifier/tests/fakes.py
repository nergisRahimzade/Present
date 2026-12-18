"""Test helpers: a fake LLM and a sample script."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from models import Sentence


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
