"""Data shapes shared by the verifier layers.

They mirror the job store records in docs/PROJECT_OVERVIEW.md, so a layer can
read rows from the store and pass them straight in.
"""

from __future__ import annotations

from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

ClaimType = Literal["numeric", "tech", "feature", "qualitative"]

# What the LLM judge may answer.
JudgeVerdict = Literal["supported", "contradicted", "not_enough_info"]
# What a claim can end with: code checks add mismatch and unverifiable.
Verdict = Literal["supported", "contradicted", "mismatch", "not_enough_info", "unverifiable"]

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


class Chunk(BaseModel):
    """A passage of scraped source text (job store: chunks). Extra columns are ignored."""

    chunk_id: str
    url: str
    text: str


class CheckResult(BaseModel):
    """One code check run on a judgment (job store: claims.checks[]).

    The shape the website reads (docs/WEB_API.md). package, file and searched
    are only set by the readme_vs_code check.
    """

    name: str  # "quote" | "number" | "readme_vs_code"
    result: Literal["pass", "fail"]
    detail: str = ""
    package: str | None = None  # the dependency that was looked for
    file: str | None = None  # the dependency file it was found in
    searched: list[str] | None = None  # the dependency files that were searched
    # Set by the quote check, so rejected evidence can be shown with its score.
    quote: str | None = None
    chunk_id: str | None = None
    score: float | None = None

    @property
    def passed(self) -> bool:
        return self.result == "pass"


class Judgment(BaseModel):
    """The verdict on one claim, with the quote that backs it (job store: claims)."""

    claim_id: str
    verdict: Verdict
    quote: str = ""  # copied exactly from the chunk; empty for not_enough_info
    chunk_id: str | None = None  # the chunk the quote comes from
    reasoning: str = ""
    checks: list[CheckResult] = []


class VerifiedClaim(BaseModel):
    """A claim with its final verdict: one row of the job store's claims table."""

    claim_id: str
    sentence_id: str
    version: int  # the script version the claim was verified in
    text: str
    type: ClaimType
    verdict: Verdict
    quote: str = ""
    chunk_id: str | None = None
    reasoning: str = ""
    confidence: float  # 0-1, how sure the verifier is of the verdict
    checks: list[CheckResult] = []


class StructuredLLM(Protocol):
    """Any client that returns a validated Pydantic model, e.g. fetch_hackkit.ASI1.

    Layers take the client as an argument so tests can pass a fake one.
    """

    async def structured(
        self, prompt: str, schema: type[M], *, system: str | None = None, retries: int = 1
    ) -> M: ...
