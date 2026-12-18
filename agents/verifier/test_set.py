"""The verifier test set: 10 hand-written claims with known verdicts.

3 supported, 3 contradicted (2 numeric), 2 with no source, and 2 tech claims
checked against dependency files. The target is at least 8 of 10 correct.

Run it after changing a prompt or a layer (uses ASI:One from .env):
    cd agents/verifier && uv run python -m agents.verifier.test_set
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .checks import apply_code_checks
from .judge import judge_with_quote_check
from .models import Chunk, Claim, ClaimType, StructuredLLM, Verdict
from .retrieve import Embedder, as_evidence, retrieve

TARGET = 8

_REPO = "https://github.com/example/echonotes"
SOURCES = [
    Chunk(
        chunk_id="r1",
        url=f"{_REPO}#readme",
        text="EchoNotes records meetings and turns them into searchable notes. "
        "It exports notes to Markdown and PDF.",
    ),
    Chunk(
        chunk_id="r2",
        url=f"{_REPO}#readme",
        text="Transcription runs on Whisper and supports 12 languages. In our benchmark, "
        "transcripts reached 94% word accuracy on clean audio.",
    ),
    Chunk(
        chunk_id="r3",
        url=f"{_REPO}#readme",
        text="The backend is a FastAPI service and the web app is built with React. "
        "Notes are stored in PostgreSQL. Summaries are generated with LangChain.",
    ),
    Chunk(
        chunk_id="r4",
        url=f"{_REPO}#readme",
        text="EchoNotes is free for teams of up to 5 people. "
        "Larger teams pay $8 per user per month.",
    ),
    Chunk(
        chunk_id="d1",
        url=f"{_REPO}/blob/main/requirements.txt",
        text="[requirements.txt]\nfastapi==0.110.0\nuvicorn\nopenai-whisper\npsycopg[binary]",
    ),
    Chunk(
        chunk_id="d2",
        url=f"{_REPO}/blob/main/package.json",
        text='[package.json]\n{"dependencies": {"react": "^18.2.0", "react-dom": "^18.2.0"}}',
    ),
]


@dataclass(frozen=True)
class Case:
    text: str
    type: ClaimType
    expected: Verdict
    why: str


CASES = [
    Case("EchoNotes exports notes to Markdown", "feature", "supported", "README states it"),
    Case("Transcription supports 12 languages", "numeric", "supported", "same number"),
    Case("It turns meeting recordings into searchable notes", "feature", "supported", "paraphrase"),
    Case("Transcripts reach 99% word accuracy", "numeric", "contradicted", "README says 94%"),
    Case("EchoNotes is free for teams of up to 10 people", "numeric", "contradicted", "says 5"),
    Case("The backend is written in Django", "tech", "contradicted", "README says FastAPI"),
    Case("EchoNotes integrates with Slack", "feature", "not_enough_info", "never mentioned"),
    Case("EchoNotes has 10,000 active users", "numeric", "not_enough_info", "never mentioned"),
    Case("The web app is built with React", "tech", "supported", "in package.json"),
    Case("Summaries are generated with LangChain", "tech", "mismatch", "README only, not in deps"),
]


@dataclass
class Result:
    case: Case
    verdict: Verdict
    quote: str
    reasoning: str

    @property
    def correct(self) -> bool:
        return self.verdict == self.case.expected


async def run(llm: StructuredLLM, embedder: Embedder | None = None) -> list[Result]:
    """Layers 2-4 on every case (the cases are already atomic claims)."""
    claims = [
        Claim(claim_id=f"t{i}", sentence_id=f"t{i}", text=c.text, type=c.type)
        for i, c in enumerate(CASES, start=1)
    ]
    hits = await asyncio.to_thread(retrieve, claims, SOURCES, embedder)
    judgments = await judge_with_quote_check(claims, as_evidence(hits), llm)
    judgments = apply_code_checks(claims, judgments, SOURCES)
    return [
        Result(case, j.verdict, j.quote, j.reasoning)
        for case, j in zip(CASES, judgments, strict=True)
    ]


def report(results: list[Result]) -> str:
    lines = [f"{'':3}{'expected':16}{'got':16}claim"]
    for r in results:
        mark = "ok " if r.correct else "XX "
        lines.append(f"{mark}{r.case.expected:16}{r.verdict:16}{r.case.text}")
        if not r.correct:
            lines.append(f"{'':35}why expected: {r.case.why}; judge said: {r.reasoning}")
    score = sum(r.correct for r in results)
    lines.append(f"\n{score}/{len(results)} correct (target {TARGET})")
    return "\n".join(lines)


async def _main() -> None:
    from dotenv import find_dotenv, load_dotenv
    from fetch_hackkit import ASI1

    from .retrieve import default_embedder

    load_dotenv(find_dotenv(usecwd=True))
    results = await run(ASI1(), await asyncio.to_thread(default_embedder))
    print(report(results))


if __name__ == "__main__":
    asyncio.run(_main())
