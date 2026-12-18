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

## Final checklist (after)

Tests: `cd agents/verifier && uv run pytest -q` → 82 passed (+5 live tests, all
passing with `-m live -s`; the 10-case test set scores 10/10). Root tests 21 passed.
Smoke test 12/12 keyless and 12/12 with the real LLM (`--llm`).

| # | Requirement | Status | Where |
|---|---|---|---|
| 1 | Handles `DraftReady`; sends `FixRequest` or `Verified`; `messages.py` unchanged | done | `agents/verifier_agent.py:177`; `agents/verifier/pipeline.py:150` |
| 2 | Every §3.2 claim field incl. `judge_verdict`, `checks`, `conflict` | done | `models.py` `VerifiedClaim`; `store/db.py` `CLAIM_COLUMNS` + `MIGRATIONS` |
| 3 | `score_v1`, `score_v2`; status `verifying` / `fixing` / `verified`; events | done | `pipeline.py` `_run` |
| 4 | One extraction call per run | done | `extract.py:63` |
| 5 | Atomic, self-contained, typed; numbers copied exactly | done | `extract.py` `SYSTEM` (spec prompt + project name) |
| 6 | `claim_id` `v{version}-{sentence_id}-c{n}`; cap 20 by type priority | done | `extract.py:54,63` |
| 7 | BM25 + embeddings with RRF; top 3 | done | `retrieve.py:59` |
| 8 | Chunk embeddings cached per job; claims in one batch | done | `retrieve.py:113` |
| 9 | No vector database | done | numpy in memory |
| 10 | Batches of 5, concurrent with a semaphore | done | `judge.py:154` |
| 11 | Only that claim's evidence; temperature 0; JSON validated | done | `judge.py:77`; `llm.py` `complete_json` |
| 12 | Missing / invalid results retried once, then `unverifiable` | done | `judge.py:124`; `llm.py` |
| 13 | Quote check: NFKC, substring or rapidfuzz ≥ 90; one re-judge alone; then `unverifiable` | done | `checks.py:44,84`; `judge.py:204` |
| 14 | Number check: 95 vs 87 → contradicted; number-less → not_enough_info | done | `checks.py:127,146` |
| 15 | Dependency check per the §8.3 table, dependency files as chunks | done | `checks.py:173`; `deps.py`; `pipeline.py:129` (GitHub fallback) |
| 16 | Conflict check: two verified quotes, different URLs | done | `checks.py:226` |
| 17 | Code checks after the judge, can override it | done | `checks.py:275`; `judge_verdict` kept |
| 18 | Score = supported / total over the full script | done | `score.py:69` |
| 19 | Confidence per §9.2 | done | `score.py:23` |
| 20 | At most one fix loop; version 2 always ends in `Verified` | done | `score.py:80`; `pipeline.py` |
| 21 | Version 2 re-verifies only changed sentences; carries the rest over | done | `score.py:84,90`; StudyBuddy test asserts on the fake LLM's call log |
| 22 | Duplicate `DraftReady` ignored | done | `pipeline.py:150` |
| 23 | No exception leaves a job stuck; errors appear as events | done | `pipeline.py` (verification errors → `Verified`); `verifier_agent.py` (store / send errors → job `failed`) |
| 24 | Each layer unit-testable without uAgents or the network | done | layers + `pipeline.py` take the LLM, embedder and store as arguments |
| 25 | `config.py`, `llm.py` | done | `agents/verifier/config.py`, `agents/verifier/llm.py` |
| 26 | §12 tests incl. StudyBuddy E2E | done | `tests/test_pipeline.py`, `tests/fixtures/studybuddy.py`, `tests/fake_llm.py` |

## Where the code differs from the spec, and why

1. **`messages.py` is `shared/messages.py`**, not `agents/messages.py`. Its models match §3.1
   field for field, so it was not touched.
2. **The uAgents handler stays in `agents/verifier_agent.py`.** `agents/verifier/agent.py` is
   Coby's fetch-hackkit chat template (with its own test), so the handler logic lives in
   `agents/verifier/pipeline.py`, which is testable without uAgents.
3. **Script sentences are keyed `claim_id` (c1, c2…) by the Pitch agent.** The verifier
   reads `sentence_id`, falling back to `claim_id`, so claim ids look like `v1-c2-c1`.
4. **BM25Plus instead of BM25Okapi.** Same library. Okapi's IDF is 0 for a word found in
   half the chunks (and floored above that), so with the 2–5 chunks of a small project
   keyword matching stops working (`test_two_chunk_corpus_still_matches_keywords`).
5. **Dependency check has an ecosystem guard.** "Dependency files exist" is read as "a
   dependency file that could list this technology exists". A Python-only repo isn't
   called a mismatch for "built with React" (its `package.json` may sit in a subfolder the
   scraper didn't read, as in this team's repo, where it is in `web/`).
6. **Checks carry `status` and `result`.** `status` is the spec's pass/fail/changed/skipped;
   `result` (pass/fail/skipped) is what the website's README-vs-code panel already reads.
   The dependency check is named `readme_vs_code` for the same reason.
7. **Errors split in two.** An error while verifying → error event, unverifiable claims,
   `Verified` sent (§5.8). An error reading the script, writing to the store, or reaching
   the next agent → the job is marked `failed` (the integration lead's send-failure
   design), which is also a visible end state.
8. **Embeddings are local** (model2vec `potion-base-8M`) because ASI:One has no embeddings
   endpoint; set `EMBED_MODEL=text-embedding-3-small` and `EMBEDDING_API_KEY` to use OpenAI.
9. **Kept from before, stricter than the spec:** the quote check also rejects a near
   match whose numbers differ from the source, and a passing quote is replaced by the
   source's exact text.
10. **Number words "one"…"twenty" follow the spec.** Known risk: "the one app you need" has
    the number 1 and is checked like a count.
11. **Extraction prompt has one extra rule** (copy sentence ids exactly). In a live test
    the model renamed the id `chat` to `s1`, and the claim was dropped.
