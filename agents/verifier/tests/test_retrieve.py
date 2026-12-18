"""Layer 2: BM25 + embeddings with reciprocal rank fusion (spec §7)."""

import numpy as np
import pytest
from agents.verifier.models import Chunk, Claim
from agents.verifier.retrieve import (
    as_evidence,
    embed_for_job,
    forget_job,
    retrieval_score,
    retrieve,
    tokenize,
)
from fake_llm import CHUNKS


def claim(text: str, claim_id: str = "c") -> Claim:
    return Claim(claim_id=claim_id, sentence_id="s1", text=text, type="feature")


def chunk(chunk_id: str, text: str) -> Chunk:
    return Chunk(chunk_id=chunk_id, url="https://example.com", text=text)


TOPICS = ({"pitch", "script", "speech"}, {"links", "urls", "repo"}, {"audio", "voice"})


async def topic_embed(texts: list[str]) -> np.ndarray:
    """Fake embedder: one dimension per topic, L2-normalised."""
    rows = np.array([[float(bool(set(tokenize(t)) & t2)) for t2 in TOPICS] for t in texts])
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    return rows / np.where(norms == 0, 1, norms)


def test_tokenizer_keeps_percent_decimals_cpp_and_dotted_names() -> None:
    assert tokenize("Hit 87% in 3.5 s with C++ and Next.js.") == [
        "hit", "87%", "in", "3.5", "s", "with", "c++", "and", "next.js",
    ]  # fmt: skip


def test_claim_with_87_percent_ranks_the_87_percent_chunk_first() -> None:
    chunks = [
        chunk("a", "StudyBuddy turns your class notes into practice quizzes."),
        chunk("b", "Frontend: React + Vite."),
        chunk("c", "Our quiz generator reached 87% accuracy in testing."),
        chunk("d", "Accuracy matters for 95 students."),
    ]
    hits = retrieve([claim("The quiz generator has 87% accuracy")], chunks)["c"]
    assert hits[0].chunk.chunk_id == "c"


def test_top_three_by_rrf_score() -> None:
    chunks = [chunk(f"k{i}", f"filler text {i}") for i in range(5)]
    chunks.append(chunk("k9", "The verifier quotes a source for every claim."))
    hits = retrieve([claim("verifier quotes source")], chunks)["c"]

    assert len(hits) == 3
    assert hits[0].chunk.chunk_id == "k9"
    assert hits[0].score == pytest.approx(1 / 61)  # rank 1 in BM25, no embeddings
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


async def test_embeddings_rescue_a_paraphrase() -> None:
    chunks = [
        chunk("k1", "We generate a pitch speech from your URLs."),
        chunk("k2", "Turns out this project is fun."),
        chunk("k3", "The weather is nice."),
    ]
    paraphrase = claim("Turns project links into a pitch script")
    assert retrieve([paraphrase], chunks, k=1)["c"][0].chunk.chunk_id == "k2"  # BM25 only

    chunk_vecs, claim_vecs = await embed_for_job(None, chunks, [paraphrase], topic_embed)
    hits = retrieve([paraphrase], chunks, chunk_vecs, claim_vecs, k=3)["c"]
    assert {h.chunk.chunk_id for h in hits[:2]} == {"k1", "k2"}
    assert retrieval_score(hits) == pytest.approx(1.0)


async def test_chunk_embeddings_are_cached_per_job_and_claims_batched() -> None:
    calls: list[int] = []

    async def counting(texts: list[str]) -> np.ndarray:
        calls.append(len(texts))
        return await topic_embed(texts)

    claims = [claim("pitch", "a"), claim("audio", "b")]
    await embed_for_job("job-x", CHUNKS, claims, counting)
    await embed_for_job("job-x", CHUNKS, claims, counting)
    assert calls == [3, 2, 2]  # chunks once, then one batch of claims per call
    forget_job("job-x")


def test_retrieval_score_without_embeddings_is_zero() -> None:
    assert retrieval_score(retrieve([claim("React")], CHUNKS)["c"]) == 0.0


def test_two_chunk_corpus_still_matches_keywords() -> None:
    # BM25Okapi would give "react" (in 1 of 2 chunks) an IDF of 0; BM25Plus doesn't.
    hits = retrieve([claim("Built with React")], [chunk("other", "Pricing page."), CHUNKS[0]])
    assert hits["c"][0].chunk.chunk_id == "k1"


def test_no_chunks_and_empty_chunks() -> None:
    assert retrieve([claim("React")], []) == {"c": []}
    hits = retrieve([claim("React")], [chunk("empty", ""), CHUNKS[0]])
    assert [h.chunk.chunk_id for h in hits["c"]] == ["k1", "empty"]


def test_as_evidence() -> None:
    hits = retrieve([claim("React", "a"), claim("fastapi", "b")], CHUNKS, k=1)
    assert as_evidence(hits) == {"a": [CHUNKS[0]], "b": [CHUNKS[2]]}


@pytest.mark.live
async def test_live_model2vec_ranks_the_react_chunk_first() -> None:
    from agents.verifier.llm import embed

    c = claim("The frontend uses React")
    chunk_vecs, claim_vecs = await embed_for_job(None, CHUNKS, [c], embed)
    hits = retrieve([c], CHUNKS, chunk_vecs, claim_vecs)["c"]
    print([(h.chunk.chunk_id, round(h.score, 4), round(h.cosine or 0, 2)) for h in hits])
    assert hits[0].chunk.chunk_id == "k1"
