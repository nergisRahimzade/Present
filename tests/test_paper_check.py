"""Paper check (Person C): the paper's key claims, checked against the other links only.

Run: .venv/Scripts/python.exe -m pytest tests/test_paper_check.py -q
"""

import asyncio
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("AGENT_MODE", "local")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import verifier_agent as v  # noqa: E402
from shared.messages import DraftReady  # noqa: E402

PAPER = "https://arxiv.org/abs/1706.03762"
REPO = "https://github.com/tensorflow/tensor2tensor"
PAPER_TEXT = (
    "The Transformer is based solely on attention mechanisms, dispensing with recurrence. "
    "The Transformer achieves 28.4 BLEU on the WMT 2014 English-to-German translation task.\n\n"
    "We trained the base models for a total of 100,000 steps or 12 hours on 8 P100 GPUs."
)
REPO_TEXT = (
    "# Tensor2Tensor\nThe Transformer model achieves 28.4 BLEU on WMT 2014 English-to-German.\n"
    "Train the base model for 100000 steps on 8 GPUs."
)
CHUNKS = [
    {"chunk_id": "k0", "url": "https://arxiv.org/html/1706.03762", "text": PAPER_TEXT},
    {"chunk_id": "k1", "url": REPO + "/blob/master/README.md", "text": REPO_TEXT},
]


def fake_store(monkeypatch, brief, chunks=CHUNKS):
    log = {"outputs": {}, "events": []}

    async def get(job_id, part):
        return {"brief": brief, "chunks": chunks}[part]

    async def put(job_id, part, data):
        log["outputs"][data["kind"]] = data["value"]

    async def event(job_id, agent, message, level="info"):
        log["events"].append(message)

    monkeypatch.setattr(v.jobstore, "get", get)
    monkeypatch.setattr(v.jobstore, "put", put)
    monkeypatch.setattr(v.jobstore, "event", event)
    return log


def no_llm(monkeypatch):
    monkeypatch.setattr(v.llm, "available", lambda: False)


def fake_llm(monkeypatch, claims, judge):
    """claims: what the extractor returns; judge(claim) -> the judge's JSON."""
    monkeypatch.setattr(v.llm, "available", lambda: True)

    async def chat_json(messages, **kwargs):
        prompt = messages[0]["content"]
        if prompt.startswith("Below is text from a research paper"):
            return {"claims": claims}
        claim = prompt.split("CLAIM: ", 1)[1].split("\nEVIDENCE:", 1)[0]
        return judge(claim)

    monkeypatch.setattr(v.llm, "chat_json", chat_json)


def test_split_paper_uses_first_link_and_matches_arxiv_and_repo_files():
    paper, sources, other = v.split_paper({"urls": [PAPER, REPO]}, CHUNKS)
    assert [c["chunk_id"] for c in paper] == ["k0"]  # abs link, html chunk: same arXiv id
    assert sources == [REPO]
    assert [c["chunk_id"] for c in other] == ["k1"]  # README under the repo URL


def test_no_source_links_saves_the_note_and_skips(monkeypatch):
    no_llm(monkeypatch)
    log = fake_store(monkeypatch, {"urls": [PAPER]})
    asyncio.run(v.paper_check("j1"))
    assert log["outputs"] == {"paper_check_note": v.NO_SOURCES_NOTE}


def test_unreadable_sources_get_their_own_note(monkeypatch):
    no_llm(monkeypatch)
    log = fake_store(monkeypatch, {"urls": [PAPER, REPO]}, chunks=CHUNKS[:1])
    asyncio.run(v.paper_check("j1"))
    assert "source links" in log["outputs"]["paper_check_note"]
    assert "paper_claims" not in log["outputs"]


def test_llm_path_saves_claims_score_and_events(monkeypatch):
    claims = ["The Transformer achieves 28.4 BLEU on WMT 2014 English-to-German.",
              "The Transformer achieves 41.0 BLEU on WMT 2014 English-to-German."]

    def judge(claim):
        quote = "The Transformer model achieves 28.4 BLEU on WMT 2014 English-to-German."
        return {"verdict": "supported", "quote": quote, "reasoning": "The README says so."}

    fake_llm(monkeypatch, claims, judge)
    log = fake_store(monkeypatch, {"urls": [PAPER, REPO]})
    asyncio.run(v.paper_check("j1"))

    results = json.loads(log["outputs"]["paper_claims"])
    assert [r["verdict"] for r in results] == ["supported", "contradicted"]  # 41.0 isn't there
    assert set(results[0]) == {"claim", "verdict", "quote", "source_url", "reasoning"}
    assert results[0]["source_url"] == REPO + "/blob/master/README.md"  # never the paper
    assert log["outputs"]["paper_score"] == "0.500"
    assert log["events"] == ["Checking 2 paper claims", "Paper check: 1 of 2 supported"]


def test_one_failing_claim_never_fails_the_others(monkeypatch):
    claims = ["The Transformer achieves 28.4 BLEU on WMT 2014 English-to-German.",
              "The Transformer base model trains for 100,000 steps on 8 GPUs."]

    def judge(claim):
        if "steps" in claim:
            raise TimeoutError("judge timed out")
        return {"verdict": "supported", "quote": "achieves 28.4 BLEU", "reasoning": "ok"}

    fake_llm(monkeypatch, claims, judge)
    log = fake_store(monkeypatch, {"urls": [PAPER, REPO]})
    asyncio.run(v.paper_check("j1"))
    results = json.loads(log["outputs"]["paper_claims"])
    assert [r["verdict"] for r in results] == ["supported", "unverifiable"]
    assert "TimeoutError" in results[1]["reasoning"]


def test_extractor_failure_falls_back_to_rules(monkeypatch):
    monkeypatch.setattr(v.llm, "available", lambda: True)

    async def chat_json(messages, **kwargs):
        if messages[0]["content"].startswith("Below is text from a research paper"):
            raise v.llm.LLMError("ASI:One HTTP 500")
        return {"verdict": "supported", "quote": "achieves 28.4 BLEU", "reasoning": "ok"}

    monkeypatch.setattr(v.llm, "chat_json", chat_json)
    log = fake_store(monkeypatch, {"urls": [PAPER, REPO]})
    asyncio.run(v.paper_check("j1"))
    assert json.loads(log["outputs"]["paper_claims"])  # rules found the BLEU sentence
    assert any("fell back to rules" in e for e in log["events"])


def test_keyless_paper_check_runs(monkeypatch):
    no_llm(monkeypatch)
    log = fake_store(monkeypatch, {"urls": [PAPER, REPO]})
    asyncio.run(v.paper_check("j1"))
    results = json.loads(log["outputs"]["paper_claims"])
    assert 1 <= len(results) <= v.PAPER_MAX_CLAIMS
    assert all(r["source_url"] != CHUNKS[0]["url"] for r in results)


def test_store_failure_is_reported_not_raised(monkeypatch):
    log = fake_store(monkeypatch, {"urls": [PAPER, REPO]})

    async def broken(job_id, part):
        raise ConnectionError("store down")

    monkeypatch.setattr(v.jobstore, "get", broken)
    asyncio.run(v.paper_check("j1"))  # no exception
    assert any("Paper check failed" in e for e in log["events"])


def test_extracted_claims_are_capped_and_deduplicated():
    raw = {"claims": [f"Claim number {i} about the model." for i in range(12)] * 2 + ["short"]}
    assert v._clean_claims(raw) == [f"Claim number {i} about the model." for i in range(8)]


# --- accuracy fixes in verify_one (LLM path) ---

def run_verify(monkeypatch, claim, judgment, evidence=REPO_TEXT):
    monkeypatch.setattr(v.llm, "available", lambda: True)

    async def chat_json(messages, **kwargs):
        return judgment

    monkeypatch.setattr(v.llm, "chat_json", chat_json)
    chunks = [{"chunk_id": "k1", "url": REPO, "text": evidence}]
    return asyncio.run(v.verify_one("c1", claim, 1, chunks))


def test_supported_with_empty_quote_becomes_unverifiable(monkeypatch):
    r = run_verify(monkeypatch, "The Transformer model achieves 28.4 BLEU.",
                   {"verdict": "supported", "quote": "", "reasoning": "trust me"})
    assert r["verdict"] == "unverifiable"


def test_supported_with_a_missing_number_becomes_contradicted(monkeypatch):
    r = run_verify(monkeypatch, "The Transformer model achieves 30.1 BLEU on WMT 2014.",
                   {"verdict": "supported", "quote": "achieves 28.4 BLEU", "reasoning": "close"})
    assert r["verdict"] == "contradicted"
    assert "30.1" in r["reasoning"]


def test_numbers_match_by_value(monkeypatch):
    r = run_verify(monkeypatch, "The base model trains for 100,000 steps on 8 GPUs.",
                   {"verdict": "supported", "quote": "100000 steps on 8 GPUs", "reasoning": "ok"})
    assert r["verdict"] == "supported"


def test_unknown_judge_verdict_is_not_trusted(monkeypatch):
    r = run_verify(monkeypatch, "The Transformer model achieves 28.4 BLEU.",
                   {"verdict": "probably", "quote": "achieves 28.4 BLEU", "reasoning": "?"})
    assert r["verdict"] == "not_enough_info"


def test_draft_v1_runs_the_paper_check_once(monkeypatch):
    calls = {"paper": 0, "verify": 0}

    async def paper_check(job_id):
        calls["paper"] += 1

    async def verify_draft(ctx, msg):
        calls["verify"] += 1

    monkeypatch.setattr(v, "paper_check", paper_check)
    monkeypatch.setattr(v, "verify_draft", verify_draft)
    monkeypatch.setattr(v, "_paper_checked", set())
    for version in (1, 1, 2):  # duplicate v1, then the fixed draft
        asyncio.run(v.on_draft(None, "pitch", DraftReady(job_id="j9", version=version)))
    assert calls == {"paper": 1, "verify": 3}
