"""Layer 1: claim extraction."""

import typing

import pytest
from agents.verifier.extract import extract_claims
from agents.verifier.models import ClaimType, Sentence
from fakes import SCRIPT, FakeLLM, live_llm

# What a good LLM reply looks like for SCRIPT: s3 is split in two.
GOOD_REPLY = {
    "claims": [
        {"sentence_id": "s1", "text": "Hackathon pitches overclaim", "type": "qualitative"},
        {"sentence_id": "s2", "text": "Turns project links into a pitch script", "type": "feature"},
        {"sentence_id": "s3", "text": "Built with React", "type": "tech"},
        {"sentence_id": "s3", "text": "Built with FastAPI", "type": "tech"},
        {"sentence_id": "s4", "text": "Three Fetch.ai agents", "type": "numeric"},
        {"sentence_id": "s5", "text": "Quotes a source for every claim", "type": "feature"},
        {"sentence_id": "s6", "text": "Catches 90% of invented numbers", "type": "numeric"},
        {"sentence_id": "s7", "text": "Failed claims are rewritten once", "type": "feature"},
        {"sentence_id": "s8", "text": "A 3-minute pitch in under 2 minutes", "type": "numeric"},
        {"sentence_id": "s9", "text": "The script is turned into audio", "type": "feature"},
        {"sentence_id": "s10", "text": "Judges will love it", "type": "qualitative"},
    ]
}


async def test_splits_ten_sentence_script_into_typed_claims() -> None:
    claims = await extract_claims(SCRIPT, FakeLLM(GOOD_REPLY))

    assert len(claims) == 11
    assert [c.claim_id for c in claims[2:4]] == ["s3-c1", "s3-c2"]
    assert {c.type for c in claims} <= set(typing.get_args(ClaimType))
    assert {c.sentence_id for c in claims} == {s.sentence_id for s in SCRIPT}


async def test_prompt_lists_every_sentence_with_its_id() -> None:
    llm = FakeLLM(GOOD_REPLY)
    await extract_claims(SCRIPT, llm)

    for s in SCRIPT:
        assert f"[{s.sentence_id}] {s.text}" in llm.prompts[0]


async def test_skipped_sentence_becomes_one_whole_sentence_claim() -> None:
    reply = {"claims": [c for c in GOOD_REPLY["claims"] if c["sentence_id"] not in {"s6", "s9"}]}
    claims = await extract_claims(SCRIPT, FakeLLM(reply))

    s6 = [c for c in claims if c.sentence_id == "s6"]
    s9 = [c for c in claims if c.sentence_id == "s9"]
    assert [(c.claim_id, c.text, c.type) for c in s6] == [
        ("s6-c1", "It catches 90% of invented numbers.", "numeric")
    ]
    assert [c.type for c in s9] == ["feature"]


async def test_drops_unknown_sentence_ids_and_empty_claims() -> None:
    reply = {
        "claims": [
            {"sentence_id": "s1", "text": "  Real claim  ", "type": "feature"},
            {"sentence_id": "s1", "text": "   ", "type": "feature"},
            {"sentence_id": "s99", "text": "Invented sentence", "type": "feature"},
        ]
    }
    claims = await extract_claims([Sentence(sentence_id="s1", text="Real claim.")], FakeLLM(reply))

    assert [(c.claim_id, c.text) for c in claims] == [("s1-c1", "Real claim")]


async def test_claims_follow_script_order_not_reply_order() -> None:
    reply = {"claims": list(reversed(GOOD_REPLY["claims"]))}
    claims = await extract_claims(SCRIPT, FakeLLM(reply))

    assert [c.sentence_id for c in claims][:3] == ["s1", "s2", "s3"]


async def test_empty_script_makes_no_llm_call() -> None:
    llm = FakeLLM()
    assert await extract_claims([], llm) == []
    assert llm.prompts == []


async def test_unknown_claim_type_is_rejected() -> None:
    reply = {"claims": [{"sentence_id": "s1", "text": "x", "type": "opinion"}]}
    with pytest.raises(ValueError):
        await extract_claims(SCRIPT[:1], FakeLLM(reply))


@pytest.mark.live
async def test_live_asi1_splits_the_sample_script() -> None:
    claims = await extract_claims(SCRIPT, live_llm())

    assert {c.sentence_id for c in claims} == {s.sentence_id for s in SCRIPT}
    assert len(claims) >= len(SCRIPT)
    for c in claims:
        print(f"{c.claim_id:7} {c.type:12} {c.text}")
