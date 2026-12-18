"""Layers 1-4 chained on the sample sources."""

import pytest
from agents.verifier.models import Sentence
from agents.verifier.verify import verify_sentences
from fake_llm import CHUNKS, RoutingLLM, claim_ids_in, claim_text_in, live_llm

SENTENCES = [
    Sentence(sentence_id="c1", text="It is built with FastAPI and LangChain."),
    Sentence(sentence_id="c2", text="It catches 90% of invented numbers."),
]
EXTRACTED = {"claims": [
    {"sentence_id": "c1", "text": "Built with FastAPI", "type": "tech", "entity": "fastapi"},
    {"sentence_id": "c1", "text": "Built with LangChain", "type": "tech", "entity": "langchain"},
    {"sentence_id": "c2", "text": "Catches 90% of invented numbers", "type": "numeric"},
]}  # fmt: skip
BY_TEXT = {
    "Built with FastAPI": {"verdict": "not_enough_info"},
    "Built with LangChain": {"verdict": "supported", "quote": "uagents", "chunk_id": "k3"},
    "Catches 90% of invented numbers": {
        "verdict": "supported",
        "quote": "In our tests it caught 72% of invented numbers.",
        "chunk_id": "k2",
    },
}


def judge(prompt: str) -> dict:
    return {"results": [{"claim_id": c, **BY_TEXT[claim_text_in(prompt, c)]}
                        for c in claim_ids_in(prompt)]}  # fmt: skip


async def test_code_checks_have_the_last_word() -> None:
    claims = await verify_sentences(SENTENCES, CHUNKS, RoutingLLM(EXTRACTED, judge))
    by_text = {c.text: c for c in claims}

    fastapi = by_text["Built with FastAPI"]
    assert (fastapi.judge_verdict, fastapi.verdict, fastapi.quote) == (
        "not_enough_info", "supported", "fastapi",
    )  # fmt: skip
    assert by_text["Built with LangChain"].verdict == "mismatch"
    assert by_text["Catches 90% of invented numbers"].verdict == "contradicted"
    assert all(c.confidence == 0.5 for c in claims)  # every verdict changed by code


@pytest.mark.live
async def test_live_full_verifier() -> None:
    from agents.verifier.llm import embed

    claims = await verify_sentences(SENTENCES, CHUNKS, live_llm(), embed=embed)
    for c in claims:
        print(
            f"{c.claim_id:9} {c.judge_verdict or '-':16} {c.verdict:16} {c.confidence:.2f} {c.quote!r}"
        )
    assert any("90%" in c.text and c.verdict == "contradicted" for c in claims)
