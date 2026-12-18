"""Standalone mode: claims + links in, verdicts with quotes out (spec §14)."""

from agents.verifier.models import Chunk
from agents.verifier.standalone import MAX_CLAIMS, as_claims, verify_request
from agents.verifier.standalone_messages import ClaimResult, VerifyRequest, VerifyResponse
from fake_llm import FakeLLM, claim_ids_in, claim_text_in
from fixtures import studybuddy as sb

CHUNKS = [Chunk.model_validate(c) for c in sb.CHUNKS]


async def fake_fetch(urls: list[str]) -> tuple[list[Chunk], list[str]]:
    return CHUNKS, []


def judge(prompt: str) -> dict:
    table = {
        "StudyBuddy reaches 95% accuracy": {"verdict": "supported", "quote": sb.C, "chunk_id": "C"},
        "Built with React": {"verdict": "supported", "quote": sb.B, "chunk_id": "B"},
    }
    return {
        "results": [
            {"claim_id": c, **table[claim_text_in(prompt, c)]} for c in claim_ids_in(prompt)
        ]
    }


def test_claims_are_typed_without_an_llm_and_capped() -> None:
    claims = as_claims(["Built with React", "Has 2k users", "Exports to PDF", " "] + ["x"] * 30)
    assert [(c.type, c.entity) for c in claims[:3]] == [
        ("tech", "react"), ("numeric", None), ("feature", None),
    ]  # fmt: skip
    assert len(claims) == MAX_CLAIMS


async def test_layers_2_to_4_run_and_code_still_overrides_the_judge() -> None:
    llm = FakeLLM(judge)
    results, error = await verify_request(
        ["StudyBuddy reaches 95% accuracy", "Built with React"], [sb.REPO], llm, fake_fetch
    )
    assert error is None
    assert len(llm.calls) == 1  # one judge call, no extraction
    assert results == [
        {"claim": "StudyBuddy reaches 95% accuracy", "verdict": "contradicted", "quote": sb.C,
         "url": sb.README},
        {"claim": "Built with React", "verdict": "supported", "quote": sb.B, "url": sb.README},
    ]  # fmt: skip


async def test_unreadable_links_and_no_claims_give_an_error() -> None:
    async def nothing(urls: list[str]) -> tuple[list[Chunk], list[str]]:
        return [], urls

    assert (await verify_request(["x"], ["https://dead"], FakeLLM(), nothing))[1].startswith(
        "couldn't read"
    )
    assert await verify_request([], ["https://a"], FakeLLM(), fake_fetch) == ([], "no claims given")


def test_messages_round_trip() -> None:
    response = VerifyResponse(
        results=[ClaimResult(claim="c", verdict="supported", quote="q", url="u")]
    )
    assert VerifyResponse.parse_raw(response.json()) == response
    assert VerifyRequest(claims=["a"], urls=["https://x"]).claims == ["a"]
