# Plan: wiring the real Verifier into the pipeline

Status: **proposal v2, no code changed yet.** Revised after Hayley's review of v1. Needs:
- Hayley's approval of the plan;
- Nergis's OK on the two changes that touch `agents/verifier/` (marked **[Nergis]**).

## Ownership

| Area | Owner | Changed by this plan? |
|---|---|---|
| `agents/verifier/{extract,judge,checks,models,retrieve,score}.py` and their tests | Nergis | Only the import lines (step 1) and, if she wants, a number check (step 5), both with her OK |
| `agents/verifier_agent.py` (pipeline adapter) | Hayley (integration) | Yes: calls the layers |
| `agents/pitch_agent.py` rewrite path, `shared/chat_entry.py`, `tests/smoke_test.py` | Hayley | Yes: atomic claims and `sentence_id` |
| `store/` | Hayley | Already done in PR #13 |
| `shared/messages.py` | team contract | **No change** |

## Where things are today (main @ 5c57bc7)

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
4. **Evidence (temporary layer 2), no blind truncation:** for each claim, rank all chunks with BM25 (`rank_bm25`, already in requirements). Take the top 3 overall, plus the best chunk from every other source URL, so evidence from later links (docs, demo page) is never cut off. Cap at 6 chunks per claim to bound the prompt. It is written as `retrieve(claims, chunks) -> dict[claim_id, list[Chunk]]`, the same shape as `evidence_from_all_chunks`, so Nergis's layer 2 replaces it one-for-one. **[confirm the interface with Nergis]**
5. **Layers 3 + 4:** `judge_with_quote_check(claims, evidence, llm)`. Then a temporary guard in the adapter, recorded in `checks`, until layer 4 has its own:
   - `numbers`: every number in the claim must appear in the quote, so `supported` with 90% vs 72% becomes `contradicted`;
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

A fake `StructuredLLM` (same idea as `agents/verifier/tests/fakes.py`) drives the **real** layers:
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

## Still to confirm with Nergis before coding

1. OK to change the import lines in her files (step 1)?
2. Will she add `check_numbers` to `checks.py`, and with which signature?
3. Are `retrieve(claims, chunks) -> dict[claim_id, list[Chunk]]` and `score(...)` / `failed_claims(...)` the interfaces she plans for layers 2 and 5?
