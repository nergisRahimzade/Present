"""Layer 4: quote check (spec §8.1) and number check (§8.2)."""

import pytest
from agents.verifier.checks import check_quote, normalize, number_check, numbers_in
from agents.verifier.models import Chunk, Claim, Judgment

CHUNK = Chunk(
    chunk_id="k1",
    url="https://example.com",
    text="StudyBuddy’s quiz generator reached 87% accuracy — in   testing with 120 students.",
)
EVIDENCE = {"c1": [CHUNK]}


def judged(quote: str, chunk_id: str = "k1", verdict: str = "supported") -> Judgment:
    return Judgment(claim_id="c1", verdict=verdict, quote=quote, chunk_id=chunk_id)


def test_exact_match_passes() -> None:
    result = check_quote(judged("reached 87% accuracy"), EVIDENCE)
    assert result.passed and result.score == 100
    assert result.source_text == "reached 87% accuracy"


def test_curly_vs_straight_quotes_and_dashes() -> None:
    assert check_quote(judged("StudyBuddy's quiz generator"), EVIDENCE).passed
    assert check_quote(judged("accuracy - in testing"), EVIDENCE).passed


def test_extra_whitespace_and_case() -> None:
    assert check_quote(judged("REACHED   87%\naccuracy"), EVIDENCE).passed


def test_nfkc() -> None:
    assert normalize("ﬁle １２")[0] == "file 12"


def test_partial_ratio_just_above_and_below_90() -> None:
    # 1 typo in a 33-character quote: ~97 -> pass. Several words changed -> < 90 -> fail.
    above = check_quote(judged("quiz generatr reached 87% accuracy"), EVIDENCE)
    below = check_quote(judged("quiz maker scored 87% accuracy"), EVIDENCE)
    assert above.passed and 90 <= above.score < 100
    assert not below.passed and below.score < 90


def test_quote_from_a_chunk_outside_the_claims_evidence_fails() -> None:
    result = check_quote(judged("reached 87% accuracy", chunk_id="k9"), EVIDENCE)
    assert not result.passed and "not in this claim's evidence" in result.detail


def test_changed_number_and_overlong_quote_fail() -> None:
    assert not check_quote(judged("reached 85% accuracy"), EVIDENCE).passed
    assert not check_quote(judged(" ".join(["word"] * 41)), EVIDENCE).passed


def test_not_enough_info_needs_no_quote() -> None:
    assert check_quote(judged("", chunk_id=None, verdict="not_enough_info"), EVIDENCE).passed


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("95%", {95.0}),
        ("95 percent", {95.0}),
        ("1,000 users", {1000.0}),
        ("2k stars", {2000.0}),
        ("1.5M downloads", {1_500_000.0}),
        ("three languages", {3.0}),
        ("twenty teams and 3.5 s", {20.0, 3.5}),
        ("v2 of mp3 support", set()),
    ],
)
def test_numbers_in(text: str, expected: set[float]) -> None:
    assert numbers_in(text) == expected


def claim(text: str) -> Claim:
    return Claim(claim_id="c1", sentence_id="s1", text=text, type="numeric")


@pytest.mark.parametrize(
    ("claim_text", "quote", "verdict", "status"),
    [
        ("Reaches 95% accuracy", "reached 87% accuracy", "contradicted", "changed"),
        ("Supports three languages", "supports 3 languages", "supported", "pass"),
        ("Has 1,000 users", "now 1000 users", "supported", "pass"),
        ("Has 2k users", "over 2,000 users", "supported", "pass"),
        ("Reaches 95% accuracy", "it is very accurate", "not_enough_info", "changed"),
    ],
)
def test_number_check(claim_text: str, quote: str, verdict: str, status: str) -> None:
    check, out = number_check(claim(claim_text), judged(quote))
    assert (out.verdict, check.status) == (verdict, status)


def test_number_check_only_runs_on_supported_claims_with_numbers() -> None:
    assert number_check(claim("Reaches 95%"), judged("x", verdict="contradicted")) is None
    assert number_check(claim("Fast and simple"), judged("simple")) is None
