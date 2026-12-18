"""Layers 1-4 and confidence for one set of sentences (no job store, no uAgents).

    extract claims -> retrieve evidence -> judge (+ quote check, re-judge)
    -> number, dependency and conflict checks -> confidence

pipeline.py adds the job store, events and the fix loop around this; the
marketplace chat calls it directly.
"""

from __future__ import annotations

from collections.abc import Sequence

from .checks import apply_code_checks, changed_count
from .config import MAX_CLAIMS
from .extract import extract_claims
from .judge import Report, _quiet, judge_with_quote_check
from .llm import LLMError
from .models import Chunk, Claim, JsonLLM, Judgment, Sentence, VerifiedClaim, check
from .retrieve import Embed, as_evidence, embed_for_job, retrieve
from .score import combine


def _no_sources(claims: Sequence[Claim]) -> list[Judgment]:
    return [
        Judgment(
            claim_id=c.claim_id,
            verdict="not_enough_info",
            reasoning="No sources were scraped for this job.",
            checks=[check("retrieval", "fail", "no sources scraped")],
        )
        for c in claims
    ]


async def verify_claims(
    claims: Sequence[Claim],
    chunks: Sequence[Chunk],
    llm: JsonLLM,
    version: int = 1,
    embed: Embed | None = None,
    job_id: str | None = None,
    report: Report = _quiet,
) -> list[VerifiedClaim]:
    """Layers 2-4 + confidence on claims that are already atomic."""
    claims = list(claims)
    if not claims:
        return []
    if not chunks:
        await report("No sources scraped: every claim is not_enough_info", "warning")
        return combine(claims, _no_sources(claims), {}, chunks, version)

    await report("Searching sources", "info")
    chunk_vecs = claim_vecs = None
    if embed is not None:
        try:
            chunk_vecs, claim_vecs = await embed_for_job(job_id, chunks, claims, embed)
        except LLMError as exc:
            await report(f"Embeddings unavailable, using keyword search only ({exc})", "warning")
    hits = retrieve(claims, chunks, chunk_vecs, claim_vecs)
    evidence = as_evidence(hits)

    await report(f"Judging {len(claims)} claims", "info")
    judgments = await judge_with_quote_check(claims, evidence, llm, report)
    judgments = apply_code_checks(claims, judgments, chunks, evidence)
    changed = changed_count(judgments)
    if changed:
        await report(f"Code check changed {changed} verdict(s)", "info")
    return combine(claims, judgments, hits, chunks, version)


async def verify_sentences(
    sentences: Sequence[Sentence],
    chunks: Sequence[Chunk],
    llm: JsonLLM,
    version: int = 1,
    embed: Embed | None = None,
    job_id: str | None = None,
    project_name: str | None = None,
    max_claims: int = MAX_CLAIMS,
    report: Report = _quiet,
) -> list[VerifiedClaim]:
    """Layers 1-4 + confidence. Raises only if claim extraction fails."""
    if not sentences:
        return []
    await report(f"Extracting claims from {len(sentences)} sentences", "info")
    claims = await extract_claims(list(sentences), llm, version, project_name, max_claims)
    await report(f"Found {len(claims)} claims", "info")
    return await verify_claims(claims, chunks, llm, version, embed, job_id, report)
