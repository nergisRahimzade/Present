"""The five layers chained: extract -> retrieve -> judge -> checks -> confidence."""

import pytest
from agents.verifier.models import Sentence
from agents.verifier.retrieve import default_embedder
from agents.verifier.verify import verify_sentences
from fakes import CHUNKS, FakeLLM, claim_ids_in, live_llm

SENTENCES = [
    Sentence(sentence_id="c1", text="It is built with FastAPI and LangChain."),
    Sentence(sentence_id="c2", text="It catches 90% of invented numbers."),
]

EXTRACTED = {
    "claims": [
        {"sentence_id": "c1", "text": "Built with FastAPI", "type": "tech"},
        {"sentence_id": "c1", "text": "Built with LangChain", "type": "tech"},
        {"sentence_id": "c2", "text": "Catches 90% of invented numbers", "type": "numeric"},
    ]
}
VERDICTS = {
    "c1-c1": {"verdict": "not_enough_info"},
    "c1-c2": {"verdict": "supported", "quote": "uagents", "chunk_id": "k3"},
    "c2-c1": {
        "verdict": "supported",
        "quote": "In our tests it caught 72% of invented numbers.",
        "chunk_id": "k2",
    },
}


def judge(prompt: str) -> dict:
    return {"judgments": [{"claim_id": c, **VERDICTS[c]} for c in claim_ids_in(prompt)]}


async def test_layers_run_in_order_and_code_checks_have_the_last_word() -> None:
    claims = await verify_sentences(SENTENCES, CHUNKS, FakeLLM(EXTRACTED, judge), version=1)

    by_id = {c.claim_id: c for c in claims}
    # Dependency file proves what the judge couldn't.
    assert (by_id["c1-c1"].verdict, by_id["c1-c1"].quote) == ("supported", "fastapi")
    # README-only tech claim: the dependency files don't list it.
    assert by_id["c1-c2"].verdict == "mismatch"
    # Number check catches the judge calling 90% supported by a 72% quote.
    assert by_id["c2-c1"].verdict == "contradicted"
    assert all(0 < c.confidence < 1 and c.version == 1 for c in claims)


async def test_judge_sees_only_retrieved_evidence() -> None:
    llm = FakeLLM(EXTRACTED, judge)
    await verify_sentences(SENTENCES, CHUNKS, llm)

    assert "evidence: k3" in llm.prompts[1]  # FastAPI's best chunk is requirements.txt


@pytest.mark.live
async def test_live_full_verifier_on_the_sample_sources() -> None:
    claims = await verify_sentences(SENTENCES, CHUNKS, live_llm(), default_embedder())
    for c in claims:
        print(f"{c.claim_id:6} {c.verdict:16} {c.confidence:.2f} {c.quote!r}")
    verdicts = {c.text.lower(): c.verdict for c in claims}
    assert any("90%" in t and v == "contradicted" for t, v in verdicts.items())
