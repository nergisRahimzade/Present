"""Layer 4: quote check, and the judge retry around it."""

import pytest
from agents.verifier.checks import check_quote
from agents.verifier.judge import evidence_from_all_chunks, judge_with_quote_check
from agents.verifier.models import Judgment
from fakes import CHUNKS, JUDGE_CLAIMS, FakeLLM, claim_ids_in, live_llm

EVIDENCE = evidence_from_all_chunks(JUDGE_CLAIMS, CHUNKS)


def judged(quote: str, chunk_id: str | None = "k2", verdict: str = "contradicted") -> Judgment:
    return Judgment(claim_id="s2-c1", verdict=verdict, quote=quote, chunk_id=chunk_id)


# --- check_quote ----------------------------------------------------------------


def test_exact_quote_passes() -> None:
    result = check_quote(judged("In our tests it caught 72% of invented numbers."), EVIDENCE)
    assert (result.passed, result.score) == (True, 100)


def test_case_whitespace_and_curly_quotes_still_match() -> None:
    chunk_text = "The verifier checks every claim against the sources."
    quote = "THE   verifier checks\nevery claim against the \u2018sources\u2019"
    result = check_quote(judged(quote), EVIDENCE)

    assert result.passed
    assert result.source_text.startswith("The verifier checks every claim against the sources")
    assert result.source_text in CHUNKS[1].text and chunk_text in CHUNKS[1].text


def test_small_copy_mistake_passes_and_returns_the_source_text() -> None:
    result = check_quote(judged("The verifier check every claim against the sources"), EVIDENCE)

    assert result.passed and 90 <= result.score < 100
    assert result.source_text in CHUNKS[1].text


def test_fake_quote_is_rejected() -> None:
    result = check_quote(judged("The verifier was audited by an independent lab."), EVIDENCE)

    assert not result.passed
    assert result.score < 90


def test_changed_number_is_rejected_even_when_the_text_is_close() -> None:
    result = check_quote(judged("In our tests it caught 90% of invented numbers."), EVIDENCE)

    assert not result.passed
    assert "numbers differ" in result.detail


def test_quote_padded_around_the_real_chunk_is_rejected() -> None:
    padded = "Independent audits confirm: " + CHUNKS[1].text + " It never fails."
    assert not check_quote(judged(padded), EVIDENCE).passed


def test_quote_from_a_chunk_outside_the_claims_evidence_is_rejected() -> None:
    evidence = {"s2-c1": [CHUNKS[0]]}
    result = check_quote(judged("In our tests it caught 72% of invented numbers."), evidence)

    assert not result.passed
    assert "not in this claim's evidence" in result.detail


def test_supported_verdict_without_a_quote_is_rejected() -> None:
    assert not check_quote(judged("", verdict="supported"), EVIDENCE).passed
    assert not check_quote(judged("anything", chunk_id=None), EVIDENCE).passed


def test_not_enough_info_needs_no_quote() -> None:
    assert check_quote(judged("", None, "not_enough_info"), EVIDENCE).passed


# --- judge_with_quote_check -------------------------------------------------------

REAL = {
    "verdict": "contradicted",
    "quote": "in our tests it caught 72% of invented numbers",
    "chunk_id": "k2",
}
FAKE = {"verdict": "supported", "quote": "It catches 90% of invented numbers.", "chunk_id": "k2"}


def reply(**answers: dict) -> dict:
    return {"judgments": [{"claim_id": cid, **a} for cid, a in answers.items()]}


async def test_good_quote_passes_first_time_and_keeps_the_source_wording() -> None:
    llm = FakeLLM(reply(**{"s2-c1": REAL}))
    [j] = await judge_with_quote_check(JUDGE_CLAIMS[2:3], EVIDENCE, llm)

    assert j.verdict == "contradicted"
    assert j.quote == "In our tests it caught 72% of invented numbers"  # source casing
    assert [c.passed for c in j.checks] == [True]
    assert len(llm.prompts) == 1


async def test_fake_quote_is_retried_once_with_the_reason() -> None:
    llm = FakeLLM(reply(**{"s2-c1": FAKE}), reply(**{"s2-c1": REAL}))
    [j] = await judge_with_quote_check(JUDGE_CLAIMS[2:3], EVIDENCE, llm)

    assert j.verdict == "contradicted"
    assert "YOUR LAST ANSWER WAS REJECTED" in llm.prompts[1]
    assert "It catches 90% of invented numbers." in llm.prompts[1]
    assert [c.passed for c in j.checks] == [False, True]  # rejected evidence stays counted


async def test_fake_quote_twice_makes_the_claim_unverifiable() -> None:
    llm = FakeLLM(reply(**{"s2-c1": FAKE}), reply(**{"s2-c1": FAKE}))
    [j] = await judge_with_quote_check(JUDGE_CLAIMS[2:3], EVIDENCE, llm)

    assert j.verdict == "unverifiable"
    assert (j.quote, j.chunk_id) == ("", None)
    assert [c.passed for c in j.checks] == [False, False]


async def test_retry_may_answer_not_enough_info() -> None:
    llm = FakeLLM(reply(**{"s2-c1": FAKE}), reply(**{"s2-c1": {"verdict": "not_enough_info"}}))
    [j] = await judge_with_quote_check(JUDGE_CLAIMS[2:3], EVIDENCE, llm)

    assert j.verdict == "not_enough_info"


async def test_only_failed_claims_are_judged_again() -> None:
    good = {"verdict": "supported", "quote": "built with React and Vite", "chunk_id": "k1"}
    first = reply(**{"s1-c1": good, "s2-c1": FAKE, "s3-c1": {"verdict": "not_enough_info"}})
    claims = [JUDGE_CLAIMS[0], JUDGE_CLAIMS[2], JUDGE_CLAIMS[3]]
    llm = FakeLLM(first, reply(**{"s2-c1": REAL}))
    judgments = await judge_with_quote_check(claims, EVIDENCE, llm)

    assert claim_ids_in(llm.prompts[1]) == ["s2-c1"]
    assert [j.verdict for j in judgments] == ["supported", "contradicted", "not_enough_info"]


@pytest.mark.live
async def test_live_asi1_quotes_pass_the_check() -> None:
    judgments = await judge_with_quote_check(JUDGE_CLAIMS, EVIDENCE, live_llm())

    for j in judgments:
        print(f"{j.claim_id:6} {j.verdict:16} {j.quote!r}  {[c.detail for c in j.checks]}")
    assert all(j.verdict != "unverifiable" for j in judgments)
