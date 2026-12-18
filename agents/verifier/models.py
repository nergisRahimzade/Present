"""Data shapes shared by the verifier layers.

They mirror the job store records in docs/PROJECT_OVERVIEW.md, so a layer can
read rows from the store and pass them straight in.
"""

from __future__ import annotations

from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

ClaimType = Literal["numeric", "tech", "feature", "qualitative"]

M = TypeVar("M", bound=BaseModel)


class Sentence(BaseModel):
    """One sentence of a pitch script (job store: scripts.sentences[])."""

    sentence_id: str
    text: str


class Claim(BaseModel):
    """One atomic, checkable claim (job store: claims)."""

    claim_id: str
    sentence_id: str
    text: str
    type: ClaimType


class StructuredLLM(Protocol):
    """Any client that returns a validated Pydantic model, e.g. fetch_hackkit.ASI1.

    Layers take the client as an argument so tests can pass a fake one.
    """

    async def structured(
        self, prompt: str, schema: type[M], *, system: str | None = None, retries: int = 1
    ) -> M: ...
