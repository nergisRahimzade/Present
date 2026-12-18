# Verifier audit against VERIFIER_SPEC.md (Section 11)

Audit mode: a Verifier already existed (layers 1–5 in `agents/verifier/`, pipeline
handler in `agents/verifier_agent.py`). This is the gap report written **before**
any change, against branch `verifier/marketplace` rebased on `main` (b0f7f58).

Status: **done** · **partial** · **missing** · **wrong**

## Gap report (before)

| # | Requirement | Status | Where (file:line) | Fix needed |
|---|---|---|---|---|
| **Contracts** |||||
| 1 | Handles `DraftReady`; sends `FixRequest` or `Verified`; `messages.py` unchanged | partial | `agents/verifier_agent.py:254`; `shared/messages.py` | Messages match §3.1 field for field (file lives in `shared/`, not `agents/`; left unchanged). FixRequest carries **sentence** ids, not claim ids (`verifier_agent.py:259`). On an error the job is failed instead of finishing with `Verified` (`:264`). |
| 2 | Writes every claim field of §3.2 incl. `judge_verdict`, `checks`, `conflict` | partial | `agents/verifier/models.py` (`VerifiedClaim`); `store/db.py` `CLAIM_COLUMNS` | No `entity`, `judge_verdict`, `url`, `conflict`. Checks are `{name, result}`, not `{name, status ∈ pass/fail/changed/skipped}`. Store has no columns for the 4 fields. |
| 3 | Writes `score_v1`, `score_v2`; updates status; posts events | partial | `verifier_agent.py:188,200,213` | Scores only as reports (store derives `score_v1/v2`), no outputs. Only status `verifying`; no `fixing`/`verified`. Two events per run instead of the §10.4 stages. |
| **Layer 1** |||||
| 4 | One extraction call per verification run | done | `agents/verifier/extract.py:70` | — |
| 5 | Claims atomic, self-contained, typed; numbers copied exactly | partial | `extract.py:18-36` | Prompt lacks "self-contained (use the project name)" and "copy numbers exactly"; no project name input; no `entity`; forces ≥1 claim per sentence (spec allows zero). |
| 6 | `claim_id` = `v{version}-{sentence_id}-c{n}`; cap 20 with type priority | missing | `extract.py:91` | Ids are `{sentence_id}-c{n}`; no `MAX_CLAIMS` cap. |
| **Layer 2** |||||
| 7 | BM25 + embeddings combined with RRF; top 3 | partial | `agents/verifier/retrieve.py:110-130` | Weighted min-max fusion instead of RRF (k=60). Tokenizer differs from §7 (drops `%`, `+`, uses stop words). |
| 8 | Chunk embeddings cached per job; claims in one batch | partial | `retrieve.py:117-118` | Claims: one batch ✓. Chunks re-embedded on every run (no per-job cache). `retrieval_score` (max cosine) not recorded. |
| 9 | No vector database | done | `retrieve.py` | — |
| **Layer 3** |||||
| 10 | Batches of 5, concurrent with a semaphore | done | `agents/verifier/judge.py:25,134` | — |
| 11 | Judge sees only that claim's evidence; temperature 0; JSON validated | partial | `judge.py:74`; fetch_hackkit `ASI1.structured` | One pooled EVIDENCE block per batch (claims list their chunk ids). No temperature set (provider default). Pydantic validation ✓. No `conflict` field, no 40-word quote limit. |
| 12 | Missing / invalid results retried once, then `unverifiable` | partial | `judge.py:105-116` | Missing ✓. Invalid JSON: one repair retry, then the exception **fails the job** instead of marking the batch `unverifiable` + error event. |
| **Layer 4** |||||
| 13 | Quote check: normalised substring or rapidfuzz ≥ 90; one re-judge; then `unverifiable` | partial | `agents/verifier/checks.py:29,104`; `judge.py` `judge_with_quote_check` | No NFKC. Re-judge is one batched call for all failed claims, not each claim alone. Otherwise ✓ (both attempts kept in `checks`). |
| 14 | Number check: 95 vs 87 → contradicted; number-less quote → not_enough_info | partial | `checks.py:40,120` | Core rule ✓. Missing `k`/`M` suffixes, "percent", words one / thirteen–twenty; compares strings not floats. Check result pass/fail, not `changed`. |
| 15 | Dependency check per §8.3 table, dependency files stored as chunks | partial | `checks.py:327,387,420` | Uses scraped dependency chunks ✓. Matches regexes on claim text, not `entity`; no alias map module; unknown entity is not tried as a package / not `skipped`; no `conflict` on mismatch; **wrong:** upgrades `unverifiable` → `supported` (§8.5 says unverifiable is final); no GitHub fallback fetch when dependency chunks are missing. |
| 16 | Conflict check: two verified quotes from different URLs | missing | `checks.py:8` ("not built yet") | Build §8.4. |
| 17 | Code checks run after the judge and can override it | partial | `verify.py`; `checks.py:387` | Order ✓, but the judge's original verdict is not kept (`judge_verdict`), so the UI can't show what code overrode (invariant 2). |
| **Layer 5** |||||
| 18 | Score = supported / total over the full script | wrong | `agents/verifier/score.py:84-95` | Excludes qualitative not_enough_info/unverifiable claims; zero claims → 0.0 (spec: 1.0 + event). |
| 19 | Confidence per §9.2 | wrong | `score.py:27` | Own formula (unverifiable 0.2, bonuses). Replace with §9.2. |
| 20 | At most one fix loop; version 2 always ends in `Verified` | partial | `verifier_agent.py:257` | Loop rule ✓; but an error ends the job `failed` instead of `Verified`. |
| 21 | Version 2 re-verifies only changed sentences; unchanged claims carried over | partial | `verifier_agent.py:192`; `score.py` `merge_versions` | Carry-over ✓, but "changed" comes from the Pitch agent's `rewritten` list, not a text comparison with v1. |
| **Reliability** |||||
| 22 | Duplicate `DraftReady` is ignored | missing | `verifier_agent.py:254` | Add idempotency (report for this version exists, or run in flight). |
| 23 | No unhandled exception can leave a job stuck; errors appear as events | partial | `verifier_agent.py:262-264` | Not stuck (job → failed + error event), but spec wants: error event, affected claims `unverifiable`, still send `Verified`. |
| 24 | Each layer unit-testable without uAgents or the network | done | `agents/verifier/tests/` | Orchestration itself is not testable without uAgents yet → move it to a pure `pipeline.py`. |
| **§10 / §12 (not in the checklist, also checked)** |||||
| 25 | `config.py` constants; `llm.py` `complete_json` / `embed`, provider by env, 30 s timeout, one retry | missing | constants spread over modules; `verifier_agent.py` `_llm()` | Add both modules. |
| 26 | §12 tests incl. StudyBuddy end-to-end with a fake LLM call log | partial | `agents/verifier/tests/` | 74 unit tests exist; add the §12.1 cases that are missing and the StudyBuddy E2E. |
