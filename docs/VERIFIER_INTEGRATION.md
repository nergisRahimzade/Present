# Plan: wiring the real Verifier into the pipeline

Status: **v3. Architecture approved by Hayley** (v2), with two clarifications now specified
below: numbers (step 5) and evidence selection (step 4). Integration-side helpers and their
tests are ready in `agents/verifier_glue.py` / `tests/test_verifier_glue.py`; they are **not
wired into the agents yet**. Still needs Nergis's OK on the changes that touch
`agents/verifier/` (marked **[Nergis]**); none of her files is changed.

## Ownership

| Area | Owner | Changed by this plan? |
|---|---|---|
| `agents/verifier/{extract,judge,checks,models,retrieve,score}.py` and their tests | Nergis | Only the import lines (step 1) and, if she wants, a number check (step 5), both with her OK |
| `agents/verifier_agent.py` (pipeline adapter) | Hayley (integration) | Yes: calls the layers |
| `agents/verifier_glue.py` (temporary layer 2, number guard, id mapping, badges) | Hayley (integration) | Added in this PR, tested, not wired yet |
| `agents/pitch_agent.py` rewrite path, `shared/chat_entry.py`, `tests/smoke_test.py` | Hayley | Yes: atomic claims and `sentence_id` |
| `store/` | Hayley | Already done in PR #13 |
| `shared/messages.py` | team contract | **No change** |

## Where things are today (main @ b0f7f58)

- The pipeline Verifier (`agents/verifier_agent.py`) uses a placeholder, one claim per sentence, with `claim_id == "c1"` doubling as the sentence id.
- Reproduced on main:
  - Importing Nergis's layers from the repo root fails: `ModuleNotFoundError: No module named 'checks'` (bare imports like `from models import ...`).
  - A claim saying "90%" that the judge marks `supported` with the quote "72%" passes the quote check, because there is no number check yet.
  - An empty quote fails the quote check, gets one retry, then becomes `unverifiable`. That case is already safe.
- Reproduced in Hayley's review: switching scripts to `sentence_id` alone breaks Pitch's rewrite and the ASI:One chat reply with `KeyError: 'claim_id'`. Both are covered in steps 6 and 7.

## Data contract

- **Script sentence:** `{"sentence_id": "s1", "text": "..."}`. During the switch, Pitch also writes `claim_id: "s1"`, so any reader not yet updated keeps working. The store already accepts both (PR #13).
- **Claim (store row):** `{claim_id: "s1-c1", sentence_id: "s1", version, text, type, verdict, quote, chunk_id, reasoning, confidence, checks}`. The `s<n>-c<m>` format is what `extract_claims` produces (confirmed).
- **`FixRequest.failed_claim_ids`** keeps its meaning: it lists **atomic claim ids** (`["s1-c2", "s3-c1"]`). Pitch maps each one to its sentence through the claims in the store (`claim.sentence_id`) and rewrites that sentence once, with all of that sentence's failed claims as context. No change to `messages.py` and nothing to agree with the team.

## Steps

1. **Imports [Nergis]:** switch the layers to package-relative imports (`from .models import ...`). Update the verifier tests to import `agents.verifier.<module>` and point pytest's `pythonpath` at the repo root. `agents/verifier/agent.py` (Coby's chat agent) doesn't import the layers, so it is unaffected.
2. **Sentences:** read the script version. On version 2, only sentences listed in `rewritten` are processed; the others keep their v1 claims.
3. **Layer 1:** `extract_claims(sentences, llm)` with `llm = fetch_hackkit.ASI1()`, which satisfies `StructuredLLM`.
4. **Evidence (temporary layer 2), deterministic, no blind truncation** (`select_evidence`):
   1. Input: the job's chunks **in store order** (source by source, then position). That order is the only tie-breaker. `chunk_id` is not used for ordering, because the scraper builds it from Python's salted `hash()`, which changes between processes.
   2. A chunk is *relevant* if it shares at least one term with the claim; numbers count as terms. Irrelevant chunks are never sent, so a claim with no relevant chunk gets no evidence and the judge answers `not_enough_info`.
   3. Rank relevant chunks by BM25 score, then source order, then position.
   4. **Coverage first:** keep the best relevant chunk of every source, so evidence that exists only in a later link (docs, demo page) is never cut by the cap. If more sources than the cap have relevant chunks (not possible with the website's 3-link limit), keep the cap's worth of best per-source picks, by the same ranking.
   5. Fill the remaining slots, up to **6**, with the next best relevant chunks by rank. With 1 to 3 links this always includes the overall top 3.
   6. Return in rank order. The same input always gives the same output.

   Wrapped as `retrieve(claims, chunks) -> dict[claim_id, list[Chunk]]`, the same shape as `evidence_from_all_chunks`, so Nergis's layer 2 replaces it one-for-one. **[confirm the interface with Nergis]**
5. **Layers 3 + 4:** `judge_with_quote_check(claims, evidence, llm)`. Then a temporary guard in the adapter, recorded in `checks`, until layer 4 has its own:
   - `numbers` (`check_numbers(claim_text, quote)`), units and context aware. Each number in the claim is read with its unit and scale (`%`/percent, `x`/times, ms/s/min/h/days converted to seconds, a currency, `k`/`M`/`B`/thousand/million/billion, or a plain count), its qualifier (over/at least/`+` is a lower bound, under/up to an upper bound, about/around/nearly ±10%), and the few words around it. Years and version strings are identifiers. For each claim number, the quote's numbers of the **same unit and about the same thing** (sharing a context word) decide:
     - one matches, within the claim's own precision (1.2M accepts 1,234,567; 72% accepts 72.4%) or inside its bound: **supported**;
     - the quote has no number of that unit about that thing (it just doesn't say, or the number is about something else, such as 90% coverage vs 90 tests, or 3x cheaper vs 3 contributors): **`not_enough_info`, never `contradicted`**;
     - the quote has one about the same thing with a value the claim doesn't allow (90% vs 72% coverage, over 1,000 vs 800 users, 2 s vs 200 ms): **contradicted**;
     - an identifier that doesn't match exactly: `not_enough_info`.

     The claim's result is `contradicted` if any number is, else `not_enough_info` if any is, else `supported`. It only downgrades a `supported` judgment; it never upgrades one.
   - `quote_present`: `supported` with an empty quote becomes `not_enough_info`.
   **[Nergis]** Preferred long-term: she adds `check_numbers(claim, judgment) -> CheckResult` to `checks.py`, and the adapter calls hers and drops its own.
6. **Store, score and fix loop (temporary layer 5):**
   - Write every claim row (all fields above).
   - Score = supported claims / all claims of the live sentences. A sentence fails if any of its claims isn't `supported`.
   - Version 1 with failures sends `FixRequest(failed_claim_ids=[atomic ids])`; otherwise `Verified(score)`. Version 2 always ends in `Verified`.
   - Written as `score(judgments) -> float` and `failed_claims(judgments) -> list[str]` so layer 5 can replace them. **[confirm the interface with Nergis]**
7. **Readers of `claim_id`:**
   - `agents/pitch_agent.py`:
     - `write_draft` writes `sentence_id` (+ `claim_id` alias);
     - `write_fix` maps failed claim ids to sentence ids via the store and passes `rewrite()` the list of that sentence's failed claims with each one's verdict, reasoning and evidence chunk;
     - `rewritten` lists sentence ids.
   - `shared/chat_entry.py`:
     - each sentence's badge is its worst claim verdict (contradicted > mismatch > unverifiable > not_enough_info > supported), looked up by `sentence_id`;
     - the standalone Verifier chat runs the same adapter (extract, then retrieve, judge and guards) on the user's claim and prints one line per atomic claim with its quote.
   - `tests/smoke_test.py`: match claims to sentences by `sentence_id`; expect several claims per sentence.
8. **Without `ASI_ONE_API_KEY`:** the adapter keeps today's placeholder, so the keyless smoke test still runs. With a key, the real layers run.

This works for local, mailbox and hosted agents alike: the Verifier only calls the job store over HTTP and ASI:One. Hosted Agentverse agents would additionally need `pydantic`, `rapidfuzz`, `rank_bm25` and `fetch-hackkit` available there.

## Tests that come with it (no API key needed)

**Ready now** (`tests/test_verifier_glue.py`, 30 tests, no key, no network):
- numbers: same unit and subject, precision and rounding, unit conversion, bounds, unit or subject mismatch, quote that doesn't state the number → `not_enough_info`, identifiers;
- evidence: later sources survive the cap, a chunk sharing no term is never sent, deterministic ties by store order, more sources than the cap;
- fix loop: atomic `failed_claim_ids` map to each sentence once, including unknown and old-style ids;
- chat badges: worst verdict per sentence, old and new row shapes, no `KeyError`.

**After Nergis's OK**, a fake `StructuredLLM` (same idea as `agents/verifier/tests/fakes.py`) drives the **real** layers:
1. One sentence produces 2 atomic claims; both are stored and returned, and the sentence badge is the worse one.
2. 90% vs 72% gives `contradicted` (guard or layer-4 check); an empty quote is never `supported`.
3. Fix loop: v1 fails `s2-c1` only, so `FixRequest(["s2-c1"])` makes Pitch rewrite **only** `s2`; v2 re-verifies only `s2`; v1 verdicts for `s2` are not shown; the final `Verified` score covers all live claims.
4. Evidence: a claim whose only support is in the last source/chunk still gets that chunk.
5. ASI:One chat: the pipeline reply renders badges for multi-claim sentences without `KeyError`, and the standalone Verifier chat returns one line per claim with quotes.
6. The full smoke test, keyless and with `--llm`.

## Answers already given (Hayley's review)

| Question | Answer |
|---|---|
| Import style | Package-relative, verifier tests updated with it |
| Number check | Nergis's layer 4 preferred; temporary guard until then |
| Claim id format | `s1-c1`, `s1-c2`, ... (confirmed) |
| Layers 2 and 5 | Temporary versions now; confirm the replacement interfaces with Nergis |
| Numbers | Units and context; a number the source doesn't establish is `not_enough_info`, not `contradicted` |
| Evidence cap | Deterministic; coverage of every source first, then rank (step 4) |
| `failed_claim_ids` | Atomic claim ids, mapped to sentence ids for the rewrite |

## Still to confirm with Nergis before coding

1. OK to change the import lines in her files (step 1)?
2. Will she add `check_numbers` to `checks.py`, and with which signature? The rules in step 5 (and their tests) can move into her module as they are.
3. Are `retrieve(claims, chunks) -> dict[claim_id, list[Chunk]]` and `score(...)` / `failed_claims(...)` the interfaces she plans for layers 2 and 5?
