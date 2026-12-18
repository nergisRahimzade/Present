"""Data shapes shared by the verifier layers (VERIFIER_SPEC §3.2).

Layers pass these between each other; the pipeline turns a VerifiedClaim into
one row of the job store's claims table with model_dump().
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel

ClaimType = Literal["numeric", "tech", "feature", "qualitative"]

# What the LLM judge may answer.
JudgeVerdict = Literal["supported", "contradicted", "not_enough_info"]
# What a claim can end with: code checks add mismatch and unverifiable.
Verdict = Literal["supported", "contradicted", "mismatch", "not_enough_info", "unverifiable"]
# What a code check did: passed, failed, changed the judge's verdict, or couldn't run.
CheckStatus = Literal["pass", "fail", "changed", "skipped"]

FAILED_VERDICTS = frozenset({"contradicted", "not_enough_info", "mismatch", "unverifiable"})


class Sentence(BaseModel):
    """One sentence of a pitch script (job store: scripts.sentences[])."""

    sentence_id: str
    text: str


class Claim(BaseModel):
    """One atomic, checkable claim, before it is judged."""

    claim_id: str  # v{version}-{sentence_id}-c{n}
    sentence_id: str
    text: str
    type: ClaimType
    entity: str | None = None  # lowercase tech name, tech claims only


class Chunk(BaseModel):
    """A passage of scraped source text (job store: chunks). Extra columns are ignored."""

    chunk_id: str
    url: str
    text: str


class CheckResult(BaseModel):
    """One code check on one claim (job store: claims.checks[]).

    status is the spec's field. result is what the website reads (pass / fail /
    skipped): a check that changed the verdict is "pass" when it proved the claim
    (dependency found) and "fail" when it caught a problem. package, file and
    searched are set by the dependency check (name "readme_vs_code"); quote,
    chunk_id and score by the quote check.
    """

    name: str  # quote | number | readme_vs_code | conflict | retrieval | judge | verifier
    status: CheckStatus
    result: Literal["pass", "fail", "skipped"]
    detail: str = ""
    package: str | None = None
    file: str | None = None
    searched: list[str] | None = None
    quote: str | None = None
    chunk_id: str | None = None
    score: float | None = None

    @property
    def passed(self) -> bool:
        return self.status == "pass"


def check(name: str, status: CheckStatus, detail: str = "", **fields: Any) -> CheckResult:
    """A CheckResult whose website result follows from its status (changed -> fail)."""
    result = (
        fields.pop("result", None)
        or {
            "pass": "pass",
            "fail": "fail",
            "changed": "fail",
            "skipped": "skipped",
        }[status]
    )
    return CheckResult(name=name, status=status, result=result, detail=detail, **fields)


class Conflict(BaseModel):
    """Two sources that disagree (verdict mismatch). Side b may be "not found in <file>"."""

    quote_a: str
    chunk_a: str | None = None
    url_a: str | None = None
    quote_b: str
    chunk_b: str | None = None
    url_b: str | None = None


class Judgment(BaseModel):
    """The verdict on one claim, with the quote that backs it."""

    claim_id: str
    verdict: Verdict
    judge_verdict: JudgeVerdict | None = None  # what the LLM said, before code checks
    quote: str = ""  # copied exactly from the chunk; empty for not_enough_info
    chunk_id: str | None = None
    reasoning: str = ""
    conflict: Conflict | None = None
    checks: list[CheckResult] = []


class VerifiedClaim(BaseModel):
    """A claim with its final verdict: one row of the job store's claims table."""

    claim_id: str
    version: int  # the script version the claim came from
    sentence_id: str
    text: str
    type: ClaimType
    entity: str | None = None
    judge_verdict: JudgeVerdict | None = None
    verdict: Verdict
    quote: str = ""
    chunk_id: str | None = None
    url: str | None = None
    reasoning: str = ""
    confidence: float
    checks: list[CheckResult] = []
    conflict: Conflict | None = None


class JsonLLM(Protocol):
    """Any client with complete_json(), e.g. llm.LLMClient. Tests pass a fake one."""

    async def complete_json(
        self, system: str, user: str, schema: type[BaseModel]
    ) -> dict[str, Any]: ...
