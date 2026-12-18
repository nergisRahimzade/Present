"""The five verifier layers in order, for one batch of sentences.

    extract claims -> retrieve evidence -> judge (forced quote + quote check)
    -> number and README vs code checks -> confidence

The pipeline agent (agents/verifier_agent.py) adds the job store and the fix
loop around this; the ASI:One chat entry calls it for a single claim.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from .checks import apply_code_checks
from .extract import extract_claims
from .judge import judge_with_quote_check
from .models import Chunk, Sentence, StructuredLLM, VerifiedClaim
from .retrieve import Embedder, as_evidence, retrieve
from .score import combine


async def verify_sentences(
    sentences: Sequence[Sentence],
    chunks: Sequence[Chunk],
    llm: StructuredLLM,
    embedder: Embedder | None = None,
    version: int = 1,
) -> list[VerifiedClaim]:
    """Verify sentences against a job's chunks. Raises if the LLM fails."""
    claims = await extract_claims(list(sentences), llm)
    hits = await asyncio.to_thread(retrieve, claims, chunks, embedder)  # CPU-bound
    judgments = await judge_with_quote_check(claims, as_evidence(hits), llm)
    judgments = apply_code_checks(claims, judgments, chunks)
    return combine(claims, judgments, hits, version)
