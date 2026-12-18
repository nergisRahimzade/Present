"""Layer 2: evidence retrieval.

Hybrid search over the job's chunks: BM25 keyword scores (rank_bm25) plus
embedding cosine similarity in numpy. Each claim gets its top 3 chunks. No
vector database: a job has tens of chunks, so everything fits in memory.

- BM25 finds exact names and numbers ("fastapi", "72%").
- Embeddings find paraphrases ("turns links into a pitch" vs "generates a
  speech from your URLs").

Embeddings come from a small local model (model2vec), because ASI:One has no
embeddings endpoint. If the model can't load, retrieval falls back to BM25 only.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from rank_bm25 import BM25Plus

from .models import Chunk, Claim

log = logging.getLogger(__name__)

TOP_K = 3
BM25_WEIGHT = 0.5  # the rest is cosine similarity
EMBEDDING_MODEL = "minishlab/potion-base-8M"

_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-_][a-z0-9]+)*")
_STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "for",
    "from",
    "has",
    "have",
    "in",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "our",
    "that",
    "the",
    "their",
    "this",
    "to",
    "was",
    "we",
    "with",
    "will",
    "you",
    "your",
}


class Embedder(Protocol):
    """Turns texts into vectors, one row per text (model2vec's StaticModel fits)."""

    def encode(self, texts: list[str]) -> np.ndarray: ...


@dataclass(frozen=True)
class Hit:
    """One retrieved chunk for a claim."""

    chunk: Chunk
    score: float  # hybrid score, 0-1
    bm25: float  # BM25 score scaled to 0-1 across this claim's chunks (min-max)
    cosine: float | None  # embedding similarity, 0-1; None without an embedder


def tokenize(text: str) -> list[str]:
    """Lowercase words, keeping names like fetch.ai, rank_bm25 and 3.11 whole."""
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def _unit_rows(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


def retrieve(
    claims: Sequence[Claim],
    chunks: Sequence[Chunk],
    embedder: Embedder | None = None,
    k: int = TOP_K,
) -> dict[str, list[Hit]]:
    """Top-k chunks for every claim, best first, keyed by claim_id.

    Blocking (CPU work): call it with asyncio.to_thread from async code.
    """
    if not chunks or not claims:
        return {c.claim_id: [] for c in claims}

    # BM25Plus, not BM25Okapi: Okapi's IDF is 0 for a word in half the chunks, so
    # with 2-4 chunks (a short README and a page) keyword matching would do nothing.
    # An empty document can't be scored; a placeholder token keeps the corpus valid.
    bm25 = BM25Plus([tokenize(c.text) or ["_"] for c in chunks])

    cosine = None
    if embedder is not None:
        chunk_vecs = _unit_rows(np.asarray(embedder.encode([c.text for c in chunks])))
        claim_vecs = _unit_rows(np.asarray(embedder.encode([c.text for c in claims])))
        cosine = np.clip(claim_vecs @ chunk_vecs.T, 0, 1)  # claims x chunks

    out: dict[str, list[Hit]] = {}
    for row, claim in enumerate(claims):
        raw = np.asarray(bm25.get_scores(tokenize(claim.text)), dtype=float)
        # Min-max: BM25Plus gives every chunk the same base score, so subtract it.
        spread = raw.max() - raw.min()
        keyword = (raw - raw.min()) / spread if spread > 0 else np.zeros(len(chunks))
        if cosine is None:
            hybrid = keyword
        else:
            hybrid = BM25_WEIGHT * keyword + (1 - BM25_WEIGHT) * cosine[row]
        # Stable sort: ties keep source order.
        order = np.argsort(-hybrid, kind="stable")[:k]
        out[claim.claim_id] = [
            Hit(
                chunk=chunks[i],
                score=float(hybrid[i]),
                bm25=float(keyword[i]),
                cosine=None if cosine is None else float(cosine[row][i]),
            )
            for i in order
        ]
    return out


def as_evidence(hits: Mapping[str, list[Hit]]) -> dict[str, list[Chunk]]:
    """The judge's input: claim_id -> its retrieved chunks."""
    return {claim_id: [h.chunk for h in claim_hits] for claim_id, claim_hits in hits.items()}


_embedder: Embedder | None = None
_embedder_loaded = False


def default_embedder() -> Embedder | None:
    """The local embedding model, loaded once. None (BM25 only) if it can't load.

    The first call downloads about 30 MB and takes a few seconds; blocking.
    """
    global _embedder, _embedder_loaded
    if not _embedder_loaded:
        _embedder_loaded = True
        try:
            from model2vec import StaticModel

            _embedder = StaticModel.from_pretrained(EMBEDDING_MODEL)
        except Exception as exc:  # noqa: BLE001 - any failure means BM25-only, never a crash
            log.warning("Embeddings unavailable, retrieval uses BM25 only: %s", exc)
    return _embedder
