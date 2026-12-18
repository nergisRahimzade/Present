"""The DraftReady handler end to end with a fake store and fake LLM (spec §5, §12.2)."""

from agents.verifier.pipeline import handle_draft
from agents.verifier.score import next_step
from fake_llm import FakeLLM, FakeStore, Outbox, RoutingLLM, claim_ids_in
from fixtures import studybuddy as sb


def studybuddy_store() -> FakeStore:
    store = FakeStore(
        "sb", chunks=sb.CHUNKS, urls=[sb.REPO], brief={"name": {"value": "StudyBuddy"}}
    )
    store.add_script(1, sb.V1)
    return store


async def test_studybuddy_end_to_end() -> None:
    store, outbox = studybuddy_store(), Outbox()
    llm = RoutingLLM(sb.extract, sb.judge)

    # Version 1
    out = await handle_draft(store, 1, llm, outbox.send_fix, outbox.send_verified)
    v1 = store.claims_of(1)
    assert {text: c["verdict"] for text, c in v1.items()} == {
        sb.QUIZZES: "supported",
        sb.REACT: "supported",
        sb.FASTAPI: "not_enough_info",
        sb.ACC_95: "contradicted",
    }
    acc = v1[sb.ACC_95]
    assert (acc["judge_verdict"], acc["quote"], acc["chunk_id"]) == ("supported", sb.C, "C")
    assert [c["name"] for c in acc["checks"] if c["status"] == "changed"] == ["number"]
    assert v1[sb.REACT]["url"] == sb.README
    assert {c["claim_id"] for c in v1.values()} == {"v1-S1-c1", "v1-S2-c1", "v1-S2-c2", "v1-S2-c3"}
    assert store.outputs["score_v1"] == "0.5"
    assert out.action == "fix"
    assert outbox.fix == [[v1[sb.FASTAPI]["claim_id"], v1[sb.ACC_95]["claim_id"]]]
    assert store.statuses == ["verifying", "fixing"]

    # The Pitch agent rewrites S2 only.
    store.add_script(2, sb.V2)
    calls_before = len(llm.calls)

    out = await handle_draft(store, 2, llm, outbox.send_fix, outbox.send_verified)
    new_calls = llm.calls[calls_before:]
    assert len(new_calls) == 2  # one extraction, one judge batch
    # S1 is carried over: not extracted, not judged (its text may still appear as chunk A)
    assert all("[S1]" not in user for _, user in new_calls)
    judged = [cid for _, user in new_calls for cid in claim_ids_in(user)]
    assert judged and all(cid.startswith("v2-S2-") for cid in judged)
    v2 = store.claims_of(2)
    assert {text: c["verdict"] for text, c in v2.items()} == {
        sb.REACT: "supported", sb.FLASK: "supported", sb.ACC_87: "supported",
    }  # fmt: skip
    assert v2[sb.FLASK]["chunk_id"] == "D"  # proven by requirements.txt
    assert store.outputs["score_v2"] == "1.0"
    assert out.action == "verified"
    assert outbox.verified == [1.0]
    assert len(outbox.fix) == 1  # no second FixRequest
    assert store.statuses[-1] == "verified"

    messages = [m for _, m in store.events]
    for expected in ("Extracting claims from 2 sentences", "Found 4 claims", "Searching sources",
                     "Judging 4 claims", "Score 50% (2/4)", "Sent 2 claim(s) back to Pitch agent",
                     "Re-verifying 1 rewritten sentence(s)", "Final score 100% — sent to TTS"):  # fmt: skip
        assert expected in messages, expected


async def test_duplicate_draft_ready_is_ignored() -> None:
    store, outbox = studybuddy_store(), Outbox()
    llm = RoutingLLM(sb.extract, sb.judge)
    await handle_draft(store, 1, llm, outbox.send_fix, outbox.send_verified)
    calls = len(llm.calls)

    out = await handle_draft(store, 1, llm, outbox.send_fix, outbox.send_verified)
    assert out.action == "duplicate"
    assert len(llm.calls) == calls and len(outbox.fix) == 1


async def test_llm_failure_still_ends_in_verified_with_unverifiable_claims() -> None:
    store, outbox = studybuddy_store(), Outbox()
    out = await handle_draft(store, 1, FakeLLM(RuntimeError("LLM down")), outbox.send_fix,
                             outbox.send_verified)  # fmt: skip

    assert out.action == "verified" and outbox.fix == []
    assert outbox.verified == [0.0]
    assert {c["verdict"] for c in store.rows.values()} == {"unverifiable"}
    assert len(store.rows) == 2  # one per unfinished sentence
    assert any(level == "error" for level, _ in store.events)
    assert store.statuses[-1] == "verified"


async def test_no_chunks_marks_claims_not_enough_info() -> None:
    store, outbox = studybuddy_store(), Outbox()
    store._chunks = []
    await handle_draft(store, 1, RoutingLLM(sb.extract, sb.judge), outbox.send_fix,
                       outbox.send_verified)  # fmt: skip
    assert {c["verdict"] for c in store.rows.values()} == {"not_enough_info"}
    assert all(c["checks"][0]["name"] == "retrieval" for c in store.rows.values())


async def test_dependency_files_are_fetched_and_stored_when_missing() -> None:
    store, outbox = studybuddy_store(), Outbox()
    store._chunks = [c for c in sb.CHUNKS if c["chunk_id"] in "ABC"]

    async def fetch(urls: list[str]) -> list[tuple[str, str]]:
        assert urls == [sb.REPO]
        return [(f"{sb.REPO}/blob/main/requirements.txt", "[requirements.txt]\nflask\nopenai")]

    await handle_draft(store, 1, RoutingLLM(sb.extract, sb.judge), outbox.send_fix,
                       outbox.send_verified, fetch_deps=fetch)  # fmt: skip
    assert [c["chunk_id"] for c in await store.chunks()] == ["A", "B", "C", "dep1"]
    fastapi = store.claims_of(1)[sb.FASTAPI]
    assert [c["status"] for c in fastapi["checks"] if c["name"] == "readme_vs_code"] == ["fail"]


async def test_zero_claims_scores_one() -> None:
    store, outbox = FakeStore(chunks=sb.CHUNKS), Outbox()
    store.add_script(1, [("S1", "Thank you!")])
    await handle_draft(store, 1, FakeLLM({"claims": []}), outbox.send_fix, outbox.send_verified)
    assert outbox.verified == [1.0]
    assert ("info", "No checkable claims in the script: score 100%") in store.events


def test_version_2_never_produces_a_fix_request() -> None:
    assert next_step(2, ["anything"]) == "verified"
