"""Integration-side Verifier helpers (agents/verifier_glue.py). No API key needed.

Run: .venv/bin/python -m pytest tests/test_verifier_glue.py -q
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents.verifier_glue import (  # noqa: E402
    check_numbers,
    select_evidence,
    sentence_badges,
    sentences_to_rewrite,
)

# ---- numbers: units, context, and "not established" is not "contradicted" -------------


@pytest.mark.parametrize("claim,quote,verdict", [
    # same thing, same unit
    ("Test coverage is 90%.", "Test coverage: 90%", "supported"),
    ("Test coverage is 90%.", "Test coverage is 72%", "contradicted"),
    ("Coverage is 90 percent.", "coverage 90%", "supported"),
    # rounding to the claim's precision
    ("Used by 1.2M developers.", "1,234,567 developers use it", "supported"),
    ("Used by 1.2M developers.", "used by 900,000 developers", "contradicted"),
    ("Latency is 72%.", "latency fell by 72.4%", "supported"),
    # units are converted, not compared as bare numbers
    ("Responds in 0.2 seconds.", "median response 200 ms", "supported"),
    ("Responds in 2 seconds.", "median response 200 ms", "contradicted"),
    ("Builds take 3 minutes.", "the demo video is 5 minutes long", "not_enough_info"),
    # qualifiers become bounds
    ("Over 1,000 users signed up.", "1,200 users signed up", "supported"),
    ("Over 1,000 users signed up.", "800 users signed up", "contradicted"),
    ("Builds take under 5 minutes.", "builds take 3 minutes", "supported"),
    ("About 90% of tests pass.", "86% of tests pass", "supported"),
    ("500+ stars on GitHub.", "612 stars", "supported"),
    # a different unit or a different subject is not evidence either way
    ("90% test coverage.", "90 tests in the suite", "not_enough_info"),
    ("90% test coverage.", "72% of users are students", "not_enough_info"),
    ("Cuts costs by 3x.", "the repo has 3 contributors", "not_enough_info"),
    # the quote simply doesn't state the number
    ("Test coverage is 90%.", "The project has thorough tests.", "not_enough_info"),
    ("Test coverage is 90%.", "", "not_enough_info"),
    # identifiers (years, versions) must match exactly, else not established
    ("Built on Python 3.12.1.", "requires Python 3.12.1", "supported"),
    ("Launched in 2023.", "first release: 2021", "not_enough_info"),
    # no numbers: nothing to check
    ("It has a web UI.", "Ships a web UI.", "supported"),
])
def test_check_numbers(claim, quote, verdict):
    r = check_numbers(claim, quote)
    assert r["verdict"] == verdict, r["detail"]
    assert r["passed"] == (verdict == "supported")
    assert r["name"] == "numbers"


def test_contradiction_wins_over_missing():
    r = check_numbers("90% coverage and 500 users.", "coverage is 72%")
    assert r["verdict"] == "contradicted"


# ---- evidence: deterministic, cap never drops a later source -----------------------------


def _chunks():
    repo = [{"chunk_id": f"r{i}", "url": "https://github.com/x/y",
             "text": f"pitch generator agent verify claims sources part {i}"} for i in range(8)]
    docs = [{"chunk_id": "d0", "url": "https://docs.example.com", "text": "installation steps"},
            {"chunk_id": "d1", "url": "https://docs.example.com",
             "text": "the verifier reaches 90% precision on our benchmark"}]
    demo = [{"chunk_id": "m0", "url": "https://demo.example.com",
             "text": "try the demo; claims are checked against sources"}]
    return repo + docs + demo


def test_later_sources_survive_the_cap():
    picked = select_evidence("The verifier checks claims with 90% precision.", _chunks())
    ids = [c["chunk_id"] for c in picked]
    assert len(ids) == 6
    assert "d1" in ids, "the only chunk with the number, in the 2nd source, must be kept"
    assert "m0" in ids, "the 3rd source's best chunk must be kept"
    assert "d0" not in ids, "a chunk sharing no term with the claim is never sent"


def test_selection_is_deterministic_and_order_based():
    a = select_evidence("verify claims sources", _chunks())
    b = select_evidence("verify claims sources", list(_chunks()))
    assert [c["chunk_id"] for c in a] == [c["chunk_id"] for c in b]
    # equal scores break ties by stored order (source, then position), not by chunk_id
    same = [{"chunk_id": "z", "url": "u1", "text": "alpha"},
            {"chunk_id": "a", "url": "u1", "text": "alpha"}]
    assert [c["chunk_id"] for c in select_evidence("alpha", same + [
        {"chunk_id": "q", "url": "u2", "text": "beta"}], cap=1)] == ["z"]


def test_more_sources_than_cap_keeps_the_best_per_source():
    chunks = [{"chunk_id": f"s{i}", "url": f"u{i}", "text": "claims " * (i + 1)}
              for i in range(5)]
    picked = select_evidence("claims", chunks, cap=3)
    assert len(picked) == 3 and len({c["url"] for c in picked}) == 3


def test_no_relevant_chunks_gives_no_evidence():
    assert select_evidence("quantum blockchain", _chunks()) == []
    assert select_evidence("anything", []) == []


# ---- fix loop: atomic failed ids -> sentences ----------------------------------------------


def test_failed_atomic_ids_map_to_sentences_once():
    claims = [{"claim_id": "s1-c1", "sentence_id": "s1", "verdict": "supported"},
              {"claim_id": "s2-c1", "sentence_id": "s2", "verdict": "contradicted"},
              {"claim_id": "s2-c2", "sentence_id": "s2", "verdict": "not_enough_info"},
              {"claim_id": "s3-c1", "sentence_id": "s3", "verdict": "mismatch"}]
    out = sentences_to_rewrite(["s2-c1", "s3-c1", "s2-c2"], claims)
    assert list(out) == ["s2", "s3"]
    assert [c["claim_id"] for c in out["s2"]] == ["s2-c1", "s2-c2"]


def test_unknown_and_old_style_ids_still_map():
    out = sentences_to_rewrite(["s4-c2", "c1"], [])
    assert set(out) == {"s4", "c1"}


# ---- chat badges: worst verdict per sentence, no KeyError on old or new rows -------------


def test_badges_use_the_worst_claim_and_tolerate_both_shapes():
    sentences = [{"sentence_id": "s1", "claim_id": "s1", "text": "a"},
                 {"sentence_id": "s2", "text": "b"},
                 {"claim_id": "c3", "text": "old row"}]
    claims = [{"claim_id": "s1-c1", "sentence_id": "s1", "verdict": "supported"},
              {"claim_id": "s1-c2", "sentence_id": "s1", "verdict": "not_enough_info"},
              {"claim_id": "s2-c1", "verdict": "contradicted"},
              {"claim_id": "c3", "verdict": "supported"}]
    assert sentence_badges(sentences, claims) == {"s1": "not_enough_info",
                                                  "s2": "contradicted", "c3": "supported"}


@pytest.mark.parametrize("claim,quote,expected", [
    ("10 users", "11 users", "contradicted"),
    ("90% accuracy", "89% accuracy", "contradicted"),
    ("90% accuracy", "90% battery capacity", "not_enough_info"),
    ("90% accuracy", "72% accuracy. 90% retention.", "contradicted"),
    ("90% accuracy", "72% accuracy and 90% retention", "contradicted"),
    ("-5% growth", "+5% growth", "contradicted"),
    ("−5% growth", "5% growth", "contradicted"),
    ("100 users", "up to 100 users", "not_enough_info"),
    ("over 100 users", "100 users", "contradicted"),
    ("under 5 seconds", "5 seconds", "contradicted"),
    ("over 100 users", "at least 100 users", "not_enough_info"),
    ("at least 100 users", "over 100 users", "supported"),
    ("100 users", "over 100 users", "contradicted"),
    ("90% accuracy", "about 90% accuracy", "not_enough_info"),
    ("100 users", "at least 101 users", "contradicted"),
    ("2 minutes", "120 seconds", "supported"),
])
def test_numeric_evidence(claim, quote, expected):
    assert check_numbers(claim, quote)["verdict"] == expected
