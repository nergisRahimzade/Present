"""Layer 3: LLM judge with a forced quote."""

import json

import pytest
from agents.verifier.judge import BATCH_SIZE, evidence_from_all_chunks, judge_claims
from agents.verifier.models import Chunk, Claim
from fakes import CHUNKS, JUDGE_CLAIMS, FakeLLM, claim_ids_in, live_llm

EVIDENCE = evidence_from_all_chunks(JUDGE_CLAIMS, CHUNKS)

# The verdicts a careful judge gives JUDGE_CLAIMS against CHUNKS.
ANSWERS = {
    "s1-c1": {
        "verdict": "supported",
        "quote": "The website is built with React and Vite.",
        "chunk_id": "k1",
        "reasoning": "The README names React.",
    },
    "s1-c2": {
        "verdict": "supported",
        "quote": "fastapi",
        "chunk_id": "k3",
        "reasoning": "fastapi is a dependency.",
    },
    "s2-c1": {
        "verdict": "contradicted",
        "quote": "In our tests it caught 72% of invented numbers.",
        "chunk_id": "k2",
        "reasoning": "The README says 72%, not 90%.",
    },
    "s3-c1": {
        "verdict": "not_enough_info",
        "quote": "something",
        "chunk_id": "k1",
        "reasoning": "No source mentions languages.",
    },
}


def answer(prompt: str) -> dict:
    """A fake judge reply that answers every claim the prompt asks about."""
    return {"judgments": [{"claim_id": cid, **ANSWERS[cid]} for cid in claim_ids_in(prompt)]}


def many_claims(n: int) -> list[Claim]:
    return [
        Claim(claim_id=f"s{i}-c1", sentence_id=f"s{i}", text=f"Claim {i}", type="feature")
        for i in range(n)
    ]


def enough_info_for_all(prompt: str) -> dict:
    return {
        "judgments": [
            {"claim_id": cid, "verdict": "not_enough_info"} for cid in claim_ids_in(prompt)
        ]
    }


async def test_every_claim_gets_one_valid_judgment_in_order() -> None:
    judgments = await judge_claims(JUDGE_CLAIMS, EVIDENCE, FakeLLM(answer))

    assert [j.claim_id for j in judgments] == [c.claim_id for c in JUDGE_CLAIMS]
    assert [j.verdict for j in judgments] == [
        "supported",
        "supported",
        "contradicted",
        "not_enough_info",
    ]
    # Valid JSON with the agreed fields, ready for the job store.
    for j in judgments:
        assert set(json.loads(j.model_dump_json())) == {
            "claim_id",
            "verdict",
            "quote",
            "chunk_id",
            "reasoning",
            "checks",
        }


async def test_not_enough_info_has_no_quote_or_chunk() -> None:
    judgments = await judge_claims(JUDGE_CLAIMS, EVIDENCE, FakeLLM(answer))

    assert (judgments[3].quote, judgments[3].chunk_id) == ("", None)


async def test_claims_are_judged_in_batches_of_five() -> None:
    claims = many_claims(12)
    llm = FakeLLM(*[enough_info_for_all] * 3)
    judgments = await judge_claims(claims, evidence_from_all_chunks(claims, CHUNKS), llm)

    assert [len(claim_ids_in(p)) for p in llm.prompts] == [BATCH_SIZE, BATCH_SIZE, 2]
    assert len(judgments) == 12


async def test_prompt_shows_each_evidence_chunk_once_and_marks_it_as_data() -> None:
    llm = FakeLLM(answer)
    await judge_claims(JUDGE_CLAIMS, EVIDENCE, llm)

    prompt = llm.prompts[0]
    for chunk in CHUNKS:
        assert prompt.count(f'<chunk id="{chunk.chunk_id}"') == 1
        assert chunk.text in prompt
    assert "evidence: k1, k2, k3" in prompt


async def test_prompt_only_shows_the_evidence_of_the_claims_in_the_batch() -> None:
    other = Chunk(chunk_id="k9", url="https://example.com", text="Unrelated page.")
    evidence = {"s1-c1": [CHUNKS[0]], "s1-c2": [other]}
    llm = FakeLLM(answer)
    await judge_claims(JUDGE_CLAIMS[:1], evidence, llm)

    assert 'id="k1"' in llm.prompts[0]
    assert 'id="k9"' not in llm.prompts[0]


async def test_ignores_unknown_ids_and_keeps_the_first_answer() -> None:
    reply = {
        "judgments": [
            {"claim_id": "s1-c1", "verdict": "supported", "quote": "React", "chunk_id": "k1"},
            {"claim_id": "s1-c1", "verdict": "contradicted", "quote": "Vite", "chunk_id": "k1"},
            {"claim_id": "made-up", "verdict": "supported", "quote": "x", "chunk_id": "k1"},
        ]
    }
    judgments = await judge_claims(JUDGE_CLAIMS[:1], EVIDENCE, FakeLLM(reply))

    assert [(j.claim_id, j.verdict) for j in judgments] == [("s1-c1", "supported")]


async def test_missing_claims_are_asked_again_once() -> None:
    first = {"judgments": [{"claim_id": "s1-c1", **ANSWERS["s1-c1"]}]}
    llm = FakeLLM(first, answer)
    judgments = await judge_claims(JUDGE_CLAIMS, EVIDENCE, llm)

    assert claim_ids_in(llm.prompts[1]) == ["s1-c2", "s2-c1", "s3-c1"]
    assert all(j.verdict != "unverifiable" for j in judgments)


async def test_claim_still_missing_after_the_second_ask_is_unverifiable() -> None:
    empty = {"judgments": []}
    judgments = await judge_claims(JUDGE_CLAIMS[:1], EVIDENCE, FakeLLM(empty, empty))

    assert judgments[0].verdict == "unverifiable"
    assert judgments[0].quote == ""


async def test_llm_error_is_raised_not_hidden() -> None:
    class BrokenLLM:
        async def structured(self, *args, **kwargs):
            raise TimeoutError("ASI:One timed out")

    with pytest.raises(TimeoutError):
        await judge_claims(JUDGE_CLAIMS, EVIDENCE, BrokenLLM())


async def test_no_claims_makes_no_llm_call() -> None:
    llm = FakeLLM()
    assert await judge_claims([], {}, llm) == []
    assert llm.prompts == []


@pytest.mark.live
async def test_live_asi1_judges_the_sample_claims() -> None:
    judgments = await judge_claims(JUDGE_CLAIMS, EVIDENCE, live_llm())

    assert [j.claim_id for j in judgments] == [c.claim_id for c in JUDGE_CLAIMS]
    for j in judgments:
        print(f"{j.claim_id:6} {j.verdict:16} {j.chunk_id}: {j.quote!r}\n       {j.reasoning}")
