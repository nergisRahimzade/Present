# Plan: wiring the real Verifier into the pipeline

Status: **proposal, nothing changed yet.** Needs OK from Hayley (integration) and Nergis (Verifier owner).

## Where things are today (main @ 5c57bc7)

- `agents/verifier_agent.py` (pipeline agent) still uses a placeholder `verify_one()`: word-overlap retrieval plus an optional LLM call. One claim per sentence.
- Nergis's layers live in `agents/verifier/`: `extract.py` (layer 1), `judge.py` (layer 3, with `judge_with_quote_check`), `checks.py` (layer 4, quote check only), `models.py`. Layers 2 (`retrieve.py`) and 5 (`score.py`) are docstrings only.
- Checked on main:
  - Importing them from the repo root fails: `ModuleNotFoundError: No module named 'checks'`. They use bare imports (`from models import ...`), which only work with `agents/verifier` on the path, as in their own pytest config.
  - A claim saying "90% of teams" that the judge marks `supported` with the quote "72% of teams" **passes** the quote check, because the number check isn't built yet.
  - An empty quote fails the quote check, then gets one retry, then becomes `unverifiable`, so it is never `supported`. That case is already handled.

## Proposed flow (per `DraftReady`)

1. **Sentences:** read the script version from the job store. Each sentence gets a `sentence_id` (`s1`, `s2`, ...). Pitch switches from `claim_id: "c1"` to `sentence_id: "s1"`; the store accepts both (PR #13).
2. **Layer 1:** `extract_claims(sentences, llm)` gives atomic claims `{claim_id: "s1-c1", sentence_id, text, type}`. On version 2, only sentences listed in `rewritten` are sent.
3. **Evidence:** `evidence_from_all_chunks(claims, chunks)` until layer 2 exists. Chunks are capped (e.g. the first 40) so the prompt stays bounded.
4. **Layers 3 + 4:** `judge_with_quote_check(claims, evidence, llm)`.
5. **Guards** (until layer 4 has them), applied after the judge and recorded in `checks`:
   - `supported` with an empty quote becomes `not_enough_info` (check `quote_present`).
   - Every number in the claim must appear in the quote; otherwise `supported` becomes `contradicted` (check `numbers`). This catches 90% vs 72%.
6. **Store:** `POST /jobs/{id}/claims` with `claim_id, sentence_id, version, text, type, verdict, quote, chunk_id, reasoning, confidence, checks` (PR #13 adds the columns).
7. **Score:** share of `supported` claims among the live sentences' claims. This is a placeholder until layer 5.
8. **Fix loop:** a sentence fails if any of its claims is not `supported`. `FixRequest(failed_claim_ids=[...])` carries **sentence ids**, so `shared/messages.py` stays unchanged; Pitch already rewrites whole sentences by id. Version 2 goes straight to `Verified`, as today.
9. **LLM:** `fetch_hackkit.ASI1` satisfies `StructuredLLM` (it has `structured()`), and fetch-hackkit is already in `requirements.txt`. Without `ASI_ONE_API_KEY` the agent keeps the placeholder verifier, so the keyless smoke test still runs.

This works the same for local, mailbox and hosted agents: the Verifier only talks to the job store over HTTP and to ASI:One. Hosted Agentverse agents would need `pydantic`, `rapidfuzz` and `fetch-hackkit` available there.

## Questions for Nergis

1. **Imports:** may I switch the layers to package-relative imports (`from .models import ...`) and keep the tests green? If not, I'll load them through a small adapter that puts `agents/verifier` on `sys.path`, with no change to your files.
2. **Number check:** do you want to build it in `checks.py` (layer 4 as planned)? If so, the guard in step 5 calls yours. Otherwise I keep the guard in the adapter.
3. Is the `claim_id` format `s<sentence>-c<n>` what `extract_claims` produces, or should the adapter assign ids?
4. When do you expect layers 2 and 5? Until then the evidence is "all chunks, capped" and the score is "share supported".

## Tests that will come with it

- Atomic claims end to end: one sentence with 2 claims, both stored and shown (builds on PR #13's tests).
- 90% vs 72% gives `contradicted`; an empty quote is never `supported`.
- Version 2 re-checks only rewritten sentences, and the v1 verdicts of those sentences are not shown.
- A fake `StructuredLLM` (like `agents/verifier/tests/fakes.py`), so the tests need no API key.
