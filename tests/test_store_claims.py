"""Job store with atomic claims (several claims per sentence), as the real Verifier writes them.

Run: .venv/bin/python -m pytest tests/test_store_claims.py -q
"""

import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBSTORE_DB", str(tmp_path / "jobs.db"))
    monkeypatch.setenv("AUDIO_DIR", str(tmp_path / "audio"))
    import store.db
    import store.main
    importlib.reload(store.db)
    importlib.reload(store.main)
    monkeypatch.setattr(store.main, "_send_to_scraper", _noop)
    from fastapi.testclient import TestClient
    headers = {}
    if store.main.JOBSTORE_TOKEN:
        headers["X-Jobstore-Token"] = store.main.JOBSTORE_TOKEN
    return TestClient(store.main.app, headers=headers)


async def _noop(*args, **kwargs):
    return None


def _write(client, path, json):
    response = client.post(path, json=json)
    assert response.is_success, (path, response.status_code, response.text)


def _job(client):
    return client.post("/jobs", json={"urls": ["https://example.com"]}).json()["job_id"]


def test_atomic_claims_are_all_returned(client):
    j = _job(client)
    _write(client, f"/jobs/{j}/chunks", json=[{"chunk_id": "k0", "url": "u", "text": "72% of users"}])
    _write(client, f"/jobs/{j}/scripts", json={"version": 1, "sentences": [
        {"sentence_id": "s1", "claim_id": "s1", "text": "Fast and loved by 72% of users."}]})
    _write(client, f"/jobs/{j}/claims", json=[
        {"claim_id": "s1-c1", "sentence_id": "s1", "version": 1, "text": "It is fast",
         "type": "qualitative", "verdict": "not_enough_info", "quote": "", "chunk_id": None,
         "confidence": 0.4, "checks": []},
        {"claim_id": "s1-c2", "sentence_id": "s1", "version": 1, "text": "72% of users love it",
         "type": "numeric", "verdict": "supported", "quote": "72% of users", "chunk_id": "k0",
         "confidence": 0.9, "checks": [{"name": "quote", "passed": True, "detail": ""}]},
    ])
    data = client.get(f"/jobs/{j}").json()
    claims = sorted(data["claims"], key=lambda c: c["claim_id"])
    assert [c["claim_id"] for c in claims] == ["s1-c1", "s1-c2"]
    assert all(c["sentence_id"] == "s1" for c in claims)
    assert claims[1]["type"] == "numeric" and claims[1]["confidence"] == 0.9
    assert claims[1]["checks"][0]["name"] == "quote"
    assert data["script"]["sentences"][0]["sentence_id"] == "s1"
    assert "k0" in data["sources"]


def test_rewritten_sentence_drops_v1_verdicts(client):
    j = _job(client)
    _write(client, f"/jobs/{j}/scripts", json={"version": 1, "sentences": [
        {"sentence_id": "s1", "text": "Used by 90% of teams."},
        {"sentence_id": "s2", "text": "Built with FastAPI."}]})
    _write(client, f"/jobs/{j}/claims", json=[
        {"claim_id": "s1-c1", "sentence_id": "s1", "version": 1, "text": "90% of teams",
         "verdict": "contradicted"},
        {"claim_id": "s2-c1", "sentence_id": "s2", "version": 1, "text": "FastAPI",
         "verdict": "supported"}])
    _write(client, f"/jobs/{j}/scripts", json={"version": 2, "rewritten": ["s1"], "sentences": [
        {"sentence_id": "s1", "text": "Used by 72% of teams."},
        {"sentence_id": "s2", "text": "Built with FastAPI."}]})
    claims = client.get(f"/jobs/{j}").json()["claims"]
    # s1 was rewritten and not re-verified yet: its old verdict must not show
    assert [c["claim_id"] for c in claims] == ["s2-c1"]
    _write(client, f"/jobs/{j}/claims", json=[
        {"claim_id": "s1-c1", "sentence_id": "s1", "version": 2, "text": "72% of teams",
         "verdict": "supported"}])
    claims = {c["claim_id"]: c for c in client.get(f"/jobs/{j}").json()["claims"]}
    assert claims["s1-c1"]["verdict"] == "supported" and claims["s1-c1"]["version"] == 2


def test_old_claims_without_sentence_id_still_work(client):
    j = _job(client)
    _write(client, f"/jobs/{j}/scripts", json={"version": 1, "sentences": [
        {"claim_id": "c1", "text": "Hello."}]})
    _write(client, f"/jobs/{j}/claims", json=[
        {"claim_id": "c1", "version": 1, "text": "Hello.", "verdict": "supported"}])
    claims = client.get(f"/jobs/{j}").json()["claims"]
    assert claims[0]["sentence_id"] == "c1"


def test_migrates_old_claims_table(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE claims (job_id TEXT NOT NULL, claim_id TEXT NOT NULL,
        version INTEGER NOT NULL, text TEXT NOT NULL, verdict TEXT, quote TEXT, chunk_id TEXT,
        reasoning TEXT, PRIMARY KEY (job_id, claim_id, version))""")
    con.execute("INSERT INTO claims VALUES ('j','c1',1,'t','supported','q','k0','r')")
    con.commit()
    con.close()
    monkeypatch.setenv("JOBSTORE_DB", str(path))
    import store.db
    importlib.reload(store.db)
    store.db.init()
    rows = store.db.claims("j")
    assert rows[0]["sentence_id"] is None and rows[0]["checks"] == []
    store.db.upsert_claims("j", [{"claim_id": "c2", "sentence_id": "s1", "version": 1,
                                  "text": "t", "type": "tech", "checks": [{"name": "x"}]}])
    assert {r["claim_id"] for r in store.db.claims("j")} == {"c1", "c2"}


def test_spec_fields_and_rejected_evidence(client):
    """VERIFIER_SPEC §3.2 fields round-trip; rejected_evidence counts failed quote checks."""
    j = _job(client)
    client.post(f"/jobs/{j}/scripts", json={"version": 1, "sentences": [
        {"claim_id": "S2", "text": "Built with FastAPI, it reaches 95% accuracy."}]})
    conflict = {"quote_a": "Built with FastAPI", "chunk_a": "k0", "url_a": "u",
                "quote_b": "not found in requirements.txt", "chunk_b": None, "url_b": None}
    client.post(f"/jobs/{j}/claims", json=[
        {"claim_id": "v1-S2-c1", "sentence_id": "S2", "version": 1, "text": "Built with FastAPI",
         "type": "tech", "entity": "fastapi", "judge_verdict": "supported", "verdict": "mismatch",
         "url": "u", "conflict": conflict,
         "checks": [{"name": "quote", "status": "fail", "result": "fail"},
                    {"name": "quote", "status": "pass", "result": "pass"},
                    {"name": "readme_vs_code", "status": "changed", "result": "fail"}]},
        {"claim_id": "v1-S2-c2", "sentence_id": "S2", "version": 1, "text": "95% accuracy",
         "type": "numeric", "verdict": "contradicted", "checks": []}])
    data = client.get(f"/jobs/{j}").json()
    c = next(c for c in data["claims"] if c["claim_id"] == "v1-S2-c1")
    assert (c["entity"], c["judge_verdict"], c["url"]) == ("fastapi", "supported", "u")
    assert c["conflict"] == conflict
    assert data["rejected_evidence"] == 1


def test_verified_status_shows_the_verifier_finishing(client):
    j = _job(client)
    client.post(f"/jobs/{j}/status", json={"status": "verified"})
    agents = {a["name"]: a["status"] for a in client.get(f"/jobs/{j}").json()["agents"]}
    assert agents == {"scraper": "done", "pitch": "done", "verifier": "working"}
