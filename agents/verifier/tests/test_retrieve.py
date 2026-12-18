"""Layer 2: hybrid retrieval."""

import numpy as np
import pytest
from agents.verifier.models import Chunk, Claim
from agents.verifier.retrieve import as_evidence, default_embedder, retrieve, tokenize
from fakes import CHUNKS


def claim(text: str, claim_id: str = "s1-c1") -> Claim:
    return Claim(claim_id=claim_id, sentence_id="s1", text=text, type="feature")


def chunk(chunk_id: str, text: str) -> Chunk:
    return Chunk(chunk_id=chunk_id, url="https://example.com", text=text)


class TopicEmbedder:
    """Fake embedder: one vector dimension per topic, set when a topic word appears."""

    TOPICS = ({"pitch", "script", "speech"}, {"links", "urls", "repo"}, {"audio", "voice"})

    def encode(self, texts: list[str]) -> np.ndarray:
        return np.array(
            [[float(bool(set(tokenize(t)) & topic)) for topic in self.TOPICS] for t in texts]
        )


def test_tokenize_keeps_names_and_versions_whole() -> None:
    assert tokenize("Built with Fetch.ai, rank_bm25 and Python 3.11!") == [
        "built",
        "fetch.ai",
        "rank_bm25",
        "python",
        "3.11",
    ]


def test_bm25_finds_the_chunk_with_the_exact_name() -> None:
    hits = retrieve([claim("Built with FastAPI")], CHUNKS)

    assert hits["s1-c1"][0].chunk.chunk_id == "k3"  # requirements.txt
    assert hits["s1-c1"][0].bm25 == 1.0
    assert hits["s1-c1"][0].cosine is None


def test_returns_top_three_best_first() -> None:
    chunks = [chunk(f"k{i}", f"filler text {i}") for i in range(5)]
    chunks.append(chunk("k9", "The verifier quotes a source for every claim."))
    hits = retrieve([claim("verifier quotes source")], chunks)["s1-c1"]

    assert len(hits) == 3
    assert hits[0].chunk.chunk_id == "k9"
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_embeddings_find_a_paraphrase_bm25_misses() -> None:
    chunks = [
        chunk("k1", "We generate a pitch speech from your URLs."),
        chunk("k2", "Turns out this project is fun."),
        chunk("k3", "The weather is nice."),
    ]
    paraphrase = claim("Turns project links into a pitch script")

    bm25_only = retrieve([paraphrase], chunks, k=1)["s1-c1"]
    hybrid = retrieve([paraphrase], chunks, TopicEmbedder(), k=1)["s1-c1"]

    assert bm25_only[0].chunk.chunk_id == "k2"  # shares two words: "turns", "project"
    assert hybrid[0].chunk.chunk_id == "k1"
    assert hybrid[0].cosine == pytest.approx(1.0)


def test_fewer_chunks_than_k_returns_them_all() -> None:
    hits = retrieve([claim("anything")], CHUNKS[:2], k=3)
    assert len(hits["s1-c1"]) == 2


def test_claim_with_no_matching_words_still_gets_chunks_with_score_zero() -> None:
    hits = retrieve([claim("zebra")], CHUNKS)["s1-c1"]
    assert [h.score for h in hits] == [0, 0, 0]


def test_keyword_match_wins_even_with_only_two_chunks() -> None:
    # BM25Okapi gives a word found in 1 of 2 chunks an IDF of 0; BM25Plus doesn't.
    hits = retrieve([claim("Built with React")], [chunk("other", "Pricing page."), CHUNKS[0]])
    assert hits["s1-c1"][0].chunk.chunk_id == "k1"


def test_empty_chunk_text_and_no_chunks_are_handled() -> None:
    assert retrieve([claim("React")], []) == {"s1-c1": []}
    hits = retrieve([claim("React")], [chunk("empty", ""), CHUNKS[0]])
    assert [h.chunk.chunk_id for h in hits["s1-c1"]] == ["k1", "empty"]


def test_as_evidence_gives_the_judge_chunks_per_claim() -> None:
    hits = retrieve([claim("React", "a"), claim("fastapi", "b")], CHUNKS, k=1)
    assert as_evidence(hits) == {"a": [CHUNKS[0]], "b": [CHUNKS[2]]}


@pytest.mark.live
def test_live_model2vec_ranks_the_react_chunk_first() -> None:
    embedder = default_embedder()
    assert embedder is not None
    hits = retrieve([claim("The frontend uses React")], CHUNKS, embedder)["s1-c1"]
    print([(h.chunk.chunk_id, round(h.score, 2), round(h.cosine or 0, 2)) for h in hits])
    assert hits[0].chunk.chunk_id == "k1"
