"""Layer 1: claim extraction (spec §6)."""

import pytest
from agents.verifier.extract import extract_claims
from agents.verifier.models import Sentence
from fake_llm import SCRIPT, FakeLLM, live_llm

REPLY = {
    "claims": [
        {"sentence_id": "s1", "text": "Verified Pitch Generator is built with React",
         "type": "tech", "entity": "React"},
        {"sentence_id": "s1", "text": "Verified Pitch Generator is built with FastAPI",
         "type": "tech", "entity": "fastapi"},
        {"sentence_id": "s2", "text": "Verified Pitch Generator catches 90% of invented numbers",
         "type": "numeric", "entity": None},
    ]
}  # fmt: skip


async def test_one_call_typed_claims_with_versioned_ids() -> None:
    llm = FakeLLM(REPLY)
    claims = await extract_claims(SCRIPT, llm, version=2, project_name="Verified Pitch Generator")

    assert len(llm.calls) == 1
    assert [c.claim_id for c in claims] == ["v2-s1-c1", "v2-s1-c2", "v2-s2-c1"]
    assert [c.entity for c in claims] == ["react", "fastapi", None]
    assert "Project name: Verified Pitch Generator" in llm.prompts[0]
    for s in SCRIPT:
        assert f"[{s.sentence_id}] {s.text}" in llm.prompts[0]


async def test_a_sentence_may_have_zero_claims() -> None:
    claims = await extract_claims(SCRIPT, FakeLLM(REPLY))
    assert "s3" not in {c.sentence_id for c in claims}  # "Thank you!" is rhetoric


async def test_drops_unknown_sentences_and_empty_claims_and_keeps_script_order() -> None:
    reply = {"claims": [
        {"sentence_id": "s2", "text": "Second", "type": "feature"},
        {"sentence_id": "s99", "text": "Invented", "type": "feature"},
        {"sentence_id": "s1", "text": "  ", "type": "feature"},
        {"sentence_id": "s1", "text": " First ", "type": "feature", "entity": "react"},
    ]}  # fmt: skip
    claims = await extract_claims(SCRIPT, FakeLLM(reply))

    assert [(c.claim_id, c.text, c.entity) for c in claims] == [
        ("v1-s1-c1", "First", None),  # entity only for tech claims
        ("v1-s2-c1", "Second", None),
    ]


async def test_cap_keeps_numeric_then_tech_then_feature_then_qualitative() -> None:
    sentences = [Sentence(sentence_id=f"s{i}", text=f"Sentence {i}") for i in range(4)]
    kinds = ["qualitative", "feature", "tech", "numeric"]
    reply = {"claims": [
        {"sentence_id": f"s{i}", "text": f"{kind} {n}", "type": kind}
        for i, kind in enumerate(kinds) for n in range(6)
    ]}  # fmt: skip
    claims = await extract_claims(sentences, FakeLLM(reply), max_claims=20)

    assert len(claims) == 20
    counts = {k: sum(c.type == k for c in claims) for k in kinds}
    assert counts == {"numeric": 6, "tech": 6, "feature": 6, "qualitative": 2}
    assert [c.sentence_id for c in claims] == sorted(c.sentence_id for c in claims)  # order kept
    assert [c.text for c in claims if c.type == "qualitative"] == ["qualitative 0", "qualitative 1"]


async def test_single_sentence_takes_any_returned_id() -> None:
    reply = {
        "claims": [
            {"sentence_id": "s1", "text": "EchoNotes exports to Markdown", "type": "feature"}
        ]
    }
    claims = await extract_claims([Sentence(sentence_id="chat", text="x")], FakeLLM(reply))
    assert [c.claim_id for c in claims] == ["v1-chat-c1"]


async def test_empty_input_makes_no_call() -> None:
    llm = FakeLLM()
    assert await extract_claims([], llm) == []
    assert llm.calls == []


async def test_unknown_claim_type_is_rejected() -> None:
    reply = {"claims": [{"sentence_id": "s1", "text": "x", "type": "opinion"}]}
    with pytest.raises(ValueError):
        await extract_claims(SCRIPT, FakeLLM(reply))


@pytest.mark.live
async def test_live_extraction() -> None:
    claims = await extract_claims(SCRIPT, live_llm(), project_name="Verified Pitch Generator")
    for c in claims:
        print(f"{c.claim_id:9} {c.type:12} {c.entity or '':10} {c.text}")
    assert {"s1", "s2"} <= {c.sentence_id for c in claims}
    assert any(c.entity == "react" for c in claims)
