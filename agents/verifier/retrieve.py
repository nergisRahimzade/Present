"""Layer 2: evidence retrieval (VERIFIER_SPEC §7).

For each claim, the TOP_K chunks most likely to prove or disprove it:
- BM25 over the job's chunks finds exact names and numbers ("fastapi", "87%")
- embedding cosine similarity finds paraphrases
- the two rankings are combined with reciprocal rank fusion:
  rrf = 1/(RRF_K + bm25 rank) + 1/(RRF_K + embedding rank)

Chunk embeddings are computed once per job and cached in memory; claims are
embedded in one batch. No vector database: a job has tens of chunks.

BM25Plus, not the spec's BM25Okapi: Okapi's IDF is 0 for a word found in half
the chunks (and floored for more), so with the 2-5 chunks of a small project
keyword matching stops working. Plus keeps every IDF positive. Same library.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from rank_bm25 import BM25Plus

from .config import RRF_K, TOP_K
from .models import Chunk, Claim

Embed = Callable[[list[str]], Awaitable[np.ndarray]]


@dataclass(frozen=True)
class Hit:
    """One retrieved chunk for a claim."""

    chunk: Chunk
    score: float  # reciprocal rank fusion score
    bm25: float  # raw BM25 score
    cosine: float | None  # embedding similarity; None without embeddings


def tokenize(text: str) -> list[str]:
    """Lowercase; split on anything but letters, digits, '.', '%', '+'; strip trailing '.'.

    Keeps 87%, 3.5, c++ and next.js whole.
    """
    tokens = (t.rstrip(".") for t in re.split(r"[^\w.%+]+|_+", text.lower()))
    return [t for t in tokens if t]


def _ranks(scores: np.ndarray) -> np.ndarray:
    """1-based rank of each entry, best first; ties keep source order."""
    order = np.argsort(-scores, kind="stable")
    ranks = np.empty(len(scores), dtype=int)
    ranks[order] = np.arange(1, len(scores) + 1)
    return ranks


def retrieve(
    claims: Sequence[Claim],
    chunks: Sequence[Chunk],
    chunk_vecs: np.ndarray | None = None,
    claim_vecs: np.ndarray | None = None,
    k: int = TOP_K,
) -> dict[str, list[Hit]]:
    """Top-k chunks for every claim, best first, keyed by claim_id. Pure and fast.

    chunk_vecs / claim_vecs are L2-normalised rows (from embed_for_job); without
    them the ranking is BM25 only.
    """
    if not chunks or not claims:
        return {c.claim_id: [] for c in claims}
    # An empty document can't be scored; a placeholder token keeps the corpus valid.
    bm25 = BM25Plus([tokenize(c.text) or ["_"] for c in chunks])
    cosine = None
    if chunk_vecs is not None and claim_vecs is not None:
        cosine = claim_vecs @ chunk_vecs.T  # claims x chunks; rows are unit vectors

    out: dict[str, list[Hit]] = {}
    for row, claim in enumerate(claims):
        raw = np.asarray(bm25.get_scores(tokenize(claim.text)), dtype=float)
        fused = 1.0 / (RRF_K + _ranks(raw))
        if cosine is not None:
            fused = fused + 1.0 / (RRF_K + _ranks(cosine[row]))
        order = np.argsort(-fused, kind="stable")[:k]
        out[claim.claim_id] = [
            Hit(
                chunk=chunks[i],
                score=float(fused[i]),
                bm25=float(raw[i]),
                cosine=None if cosine is None else float(cosine[row][i]),
            )
            for i in order
        ]
    return out


def retrieval_score(hits: Sequence[Hit]) -> float:
    """The highest cosine similarity among the kept chunks, clipped to [0, 1] (0 without)."""
    best = max((h.cosine for h in hits if h.cosine is not None), default=0.0)
    return float(min(max(best, 0.0), 1.0))


def as_evidence(hits: Mapping[str, list[Hit]]) -> dict[str, list[Chunk]]:
    """The judge's input: claim_id -> its retrieved chunks."""
    return {claim_id: [h.chunk for h in claim_hits] for claim_id, claim_hits in hits.items()}


# job_id -> (the chunk ids and texts it was computed for, L2-normalised vectors)
_chunk_cache: dict[str, tuple[tuple[tuple[str, str], ...], np.ndarray]] = {}


async def embed_for_job(
    job_id: str | None, chunks: Sequence[Chunk], claims: Sequence[Claim], embed: Embed
) -> tuple[np.ndarray, np.ndarray]:
    """(chunk vectors, claim vectors). Chunks are embedded once per job and cached
    (again only if the job's chunks change); claims in one batch call. Raises the
    embedder's error: the caller falls back to BM25 only."""
    key = tuple((c.chunk_id, c.text) for c in chunks)
    cached = _chunk_cache.get(job_id) if job_id else None
    if cached and cached[0] == key:
        chunk_vecs = cached[1]
    else:
        chunk_vecs = await embed([c.text for c in chunks])
        if job_id:
            _chunk_cache[job_id] = (key, chunk_vecs)
    claim_vecs = await embed([c.text for c in claims])
    return chunk_vecs, claim_vecs


def forget_job(job_id: str) -> None:
    """Drop a finished job's cached chunk embeddings."""
    _chunk_cache.pop(job_id, None)
