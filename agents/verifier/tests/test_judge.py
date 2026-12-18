"""Layer 3: the judge, and the quote check's re-judge (spec §8.0-8.1)."""

import pytest
from agents.verifier.judge import (
    REJUDGE_NOTE,
    evidence_from_all_chunks,
    judge_claims,
    judge_with_quote_check,
)
from agents.verifier.llm import LLMError, LLMTimeout
from agents.verifier.models import Claim
from fake_llm import CHUNKS, FakeLLM, claim_ids_in, live_llm, tech

CLAIMS = [
    tech("v1-s1-c1", "Built with React", "react"),
    Claim(claim_id="v1-s2-c1", sentence_id="s2", text="Catches 90% of numbers", type="numeric"),
]
EVIDENCE = {"v1-s1-c1": [CHUNKS[0]], "v1-s2-c1": [CHUNKS[1]]}
GOOD = {
    "v1-s1-c1": {"verdict": "supported", "quote": "The website is built with React and Vite.",
                 "chunk_id": "k1"},
    "v1-s2-c1": {"verdict": "contradicted",
                 "quote": "In our tests it caught 72% of invented numbers.", "chunk_id": "k2"},
}  # fmt: skip


def answer(table: dict):
    return lambda prompt: {
        "results": [{"claim_id": c, "reasoning": "r", **table[c]} for c in claim_ids_in(prompt)]
    }


async def test_each_claim_sees_only_its_own_evidence() -> None:
    llm = FakeLLM(answer(GOOD))
    await judge_claims(CLAIMS, EVIDENCE, llm)

    prompt = llm.prompts[0]
    react_block, numbers_block = prompt.split("### claim_id: v1-s2-c1")
    assert 'id="k1"' in react_block and 'id="k2"' not in react_block
    assert 'id="k2"' in numbers_block and 'id="k1"' not in numbers_block
    assert f'url="{CHUNKS[0].url}"' in react_block


async def test_judge_verdict_is_recorded_and_not_enough_info_has_no_quote() -> None:
    table = {**GOOD, "v1-s1-c1": {"verdict": "not_enough_info", "quote": "x", "chunk_id": "k1"}}
    [react, numbers] = await judge_claims(CLAIMS, EVIDENCE, FakeLLM(answer(table)))
    assert (react.verdict, react.judge_verdict, react.quote, react.chunk_id) == (
        "not_enough_info", "not_enough_info", "", None,
    )  # fmt: skip
    assert numbers.judge_verdict == "contradicted"


async def test_batches_of_five_run_concurrently() -> None:
    claims = [Claim(claim_id=f"c{i}", sentence_id="s", text=f"t{i}", type="feature")
              for i in range(12)]  # fmt: skip
    nei = {"verdict": "not_enough_info"}
    llm = FakeLLM(*[lambda p: {"results": [{"claim_id": c, **nei} for c in claim_ids_in(p)]}] * 3)
    out = await judge_claims(claims, {}, llm)

    assert sorted(len(claim_ids_in(p)) for p in llm.prompts) == [2, 5, 5]
    assert [j.claim_id for j in out] == [c.claim_id for c in claims]


async def test_missing_claim_is_asked_once_more_then_unverifiable() -> None:
    only_first = {"results": [{"claim_id": "v1-s1-c1", **GOOD["v1-s1-c1"]}]}
    llm = FakeLLM(only_first, {"results": []})
    react, numbers = await judge_claims(CLAIMS, EVIDENCE, llm)

    assert claim_ids_in(llm.prompts[1]) == ["v1-s2-c1"]
    assert react.verdict == "supported"
    assert numbers.verdict == "unverifiable"
    assert numbers.checks[0].name == "judge" and numbers.checks[0].status == "fail"


async def test_failed_batch_becomes_unverifiable_with_an_error_event() -> None:
    events: list[tuple[str, str]] = []

    async def report(message: str, level: str) -> None:
        events.append((level, message))

    out = await judge_claims(CLAIMS, EVIDENCE, FakeLLM(LLMTimeout("slow")), report=report)
    assert [j.verdict for j in out] == ["unverifiable", "unverifiable"]
    assert events == [("error", "Judge timed out on 2 claim(s) — marked unverifiable")]

    out = await judge_claims(CLAIMS, EVIDENCE, FakeLLM(LLMError("invalid JSON")))
    assert {j.verdict for j in out} == {"unverifiable"}


async def test_bad_quote_is_rejudged_alone_and_accepted() -> None:
    bad = {**GOOD, "v1-s1-c1": {**GOOD["v1-s1-c1"], "quote": "Built entirely with Angular."}}
    llm = FakeLLM(answer(bad), answer(GOOD))
    react, numbers = await judge_with_quote_check(CLAIMS, EVIDENCE, llm)

    assert claim_ids_in(llm.prompts[1]) == ["v1-s1-c1"]  # alone
    assert llm.prompts[1].startswith(REJUDGE_NOTE)
    assert react.verdict == "supported"
    assert [(c.name, c.status) for c in react.checks] == [("quote", "fail"), ("quote", "pass")]
    assert [c.status for c in numbers.checks] == ["pass"]


async def test_second_bad_quote_makes_the_claim_unverifiable() -> None:
    bad = {**GOOD, "v1-s1-c1": {**GOOD["v1-s1-c1"], "chunk_id": "k2"}}  # chunk not its evidence
    react, _ = await judge_with_quote_check(CLAIMS, EVIDENCE, FakeLLM(answer(bad), answer(bad)))

    assert (react.verdict, react.quote) == ("unverifiable", "")
    assert [c.status for c in react.checks] == ["fail", "fail"]
    assert react.judge_verdict == "supported"


async def test_passing_quote_is_replaced_by_the_source_text() -> None:
    sloppy = {**GOOD, "v1-s1-c1": {**GOOD["v1-s1-c1"], "quote": "the website is  built with react"}}
    react, _ = await judge_with_quote_check(CLAIMS, EVIDENCE, FakeLLM(answer(sloppy)))
    assert react.quote == "The website is built with React"


@pytest.mark.live
async def test_live_judge() -> None:
    evidence = evidence_from_all_chunks(CLAIMS, CHUNKS)
    out = await judge_with_quote_check(CLAIMS, evidence, live_llm())
    for j in out:
        print(j.claim_id, j.verdict, repr(j.quote))
    assert out[0].verdict == "supported"
    assert out[1].verdict == "contradicted"
