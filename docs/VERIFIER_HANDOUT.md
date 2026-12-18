# Verifier handout: what changed and what you need to do

The Verifier now follows `VERIFIER_SPEC` end to end. Every claim carries the judge's
verdict and the final verdict after code checks, the fix loop sends **claim ids**, and
version 2 re-checks only sentences whose text changed. Full audit:
[docs/VERIFIER_AUDIT.md](VERIFIER_AUDIT.md).

Nothing in `shared/messages.py` changed.

## Branches (local, not pushed yet). Merge in this order

| Branch | What | Touches files owned by |
|---|---|---|
| `fix/smoke-test-windows-encoding` | Smoke test no longer hangs on Windows (see below) | Integration (`tests/`) |
| `verifier/retrieval` → `verifier/marketplace` | Earlier verifier layers, rebased on current `main` | Verifier |
| `verifier/spec-audit` | Spec audit + fixes | Verifier, **Integration** (`store/`), **Pitch** (`write_fix`), **Frontend** (1 line) |
| `verifier/standalone` | `VerifyRequest` / `VerifyResponse` for the marketplace | Verifier |
| `docs/verifier-handout` | This file | — |

Each branch is stacked on the one above it, so one PR from `docs/verifier-handout` into
`main` contains all of the verifier work (the smoke-test fix is separate, from `main`).

## The contract in one place

**Messages:** unchanged. The Verifier receives `DraftReady(job_id, version)` and sends
either `FixRequest(job_id, failed_claim_ids)` to Pitch (version 1 only, at most once) or
`Verified(job_id, score)` to TTS.

**`failed_claim_ids` are now atomic claim ids**, e.g. `v1-c2-c1` (version, sentence id,
claim number). Failed = `contradicted`, `not_enough_info`, `mismatch`, `unverifiable`.

**Claim rows** (`POST /jobs/{id}/claims`, one per atomic claim):

| Field | Example | Note |
|---|---|---|
| `claim_id` | `v1-c2-c1` | |
| `version` | `1` | script version the claim came from |
| `sentence_id` | `c2` | the script's sentence key (Pitch calls it `claim_id` in scripts) |
| `text`, `type` | `"StudyBuddy is built with React"`, `tech` | type: numeric / tech / feature / qualitative |
| `entity` | `react` | tech claims only |
| `judge_verdict` | `supported` | what the LLM said |
| `verdict` | `contradicted` | final, after code checks |
| `quote`, `chunk_id`, `url` | | exact source text (checked by code) |
| `reasoning`, `confidence` | | confidence 0–1 |
| `checks` | `[{name, status, result, detail, ...}]` | see below |
| `conflict` | `{quote_a, chunk_a, url_a, quote_b, chunk_b, url_b}` | set for `mismatch` |

**Checks:** `name` is `quote`, `number`, `readme_vs_code`, `conflict`, `retrieval`, `judge`
or `verifier`. `status` ∈ `pass / fail / changed / skipped` (`changed` = code overrode
the judge). `result` ∈ `pass / fail / skipped` is kept for the website panel.
`readme_vs_code` also has `package`, `file`, `searched`.

**Job status** set by the Verifier: `verifying` → `fixing` (sent back to Pitch) or
`verified` (sent to TTS). **Outputs:** `score_v1`, `score_v2`. Reports per version are
still written (with `rejected_quotes`).

**Events** for the live view: "Extracting claims from 8 sentences", "Found 15 claims",
"Judging 15 claims", "Rejected 1 quote(s) not found in source — re-judging",
"Score 60% (9/15)", "Final score 93% — sent to TTS", and so on.

## What each of you needs to do

**Integration lead (job store, smoke test)**
- Review the store commit on `verifier/spec-audit`:
  - Four claim columns (`entity`, `judge_verdict`, `url`, `conflict`), added through
    your `MIGRATIONS` list.
  - A new status, `verified`, which the watchdog treats as owned by TTS.
  - `rejected_evidence` now counts failed quote checks.
  - Tests are in `tests/test_store_claims.py`.
- Merge `fix/smoke-test-windows-encoding`.

**Pitch lead**
- `write_fix` now maps claim ids → sentences through the claims table (keyless
  sentence ids still work). Please review the commit "Pitch agent: map FixRequest
  claim ids…".
- Seen in a real-LLM run: a `not_enough_info` claim has no quote/chunk, so `rewrite()`
  gets no evidence, and the LLM wrote *"No evidence was provided about the stack."* into
  the pitch. Suggestion: when there's no evidence, drop the sentence, or rewrite it
  from the brief.
- Version 2 is compared with version 1 by **sentence text**. A sentence you leave
  unchanged keeps its claims, even if you list it in `rewritten`.

**Frontend**
- `ReadmeVsCodePanel` now hides checks with `result: "skipped"` (one-line change).
- New data you can show:
  - `judge_verdict` vs `verdict`, to show where code overrode the judge.
  - `conflict` for `mismatch` claims (both quotes and URLs).
  - `checks[].status`.
- Claim ids now look like `v1-c2-c1`. Group by `sentence_id` (you already do).

**Scraper**
- Keep storing dependency files as chunks whose text starts `[requirements.txt]`,
  `[package.json]`, `[pyproject.toml]`. `shared.sources.fetch_github` already does
  this.
- If none are present and a GitHub link exists, the Verifier fetches them itself and
  adds them as chunks.

## Running it

```bash
cd agents/verifier && uv run pytest -q            # 86 unit tests, fake LLM, no network
uv run pytest -m live -s                          # 5 live tests (uses the ASI:One key in .env)
uv run python -m agents.verifier.test_set         # 10-claim test set (last run: 10/10)
cd ../.. && .venv/bin/python tests/smoke_test.py  # Windows: .venv\Scripts\python.exe
```

Env vars:
- `LLM_PROVIDER`: `asi1` (default) or `openai`.
- `LLM_MODEL`.
- `LLM_API_KEY` / `ASI_ONE_API_KEY`.
- `EMBED_MODEL`: default is a local model2vec model. `text-embedding-*` plus
  `EMBEDDING_API_KEY` switches to OpenAI.
- `GITHUB_TOKEN`.

## Why the smoke test failed on Windows

The verifier's chat reply starts with "✓". On Windows a piped stdout uses the cp1252
encoding, which has no "✓":
1. `print()` in `tests/chat_probe.py` raised `UnicodeEncodeError` inside its message
   handler.
2. So `os._exit(0)` never ran.
3. The smoke test then waited for its 120 s timeout.

It passed on macOS (UTF-8 by default). It also passed on Windows whenever
`PYTHONIOENCODING=utf-8` happened to be set.

The fix: the probe and the smoke test write UTF-8, and the probe exits even if
printing fails. Results with the fix: 12/12 keyless and 12/12 with the real LLM.

## Decision: how people and agents reach the Verifier

Two entry points, no extra chat handler:

- **ASI:One users → chat protocol.** ASI:One only speaks the chat protocol. The Verifier
  already answers it (`BoughtChat` in `agents/verifier_agent.py` → `verify_chat_layers`).
  Paste a claim and up to 3 links and you get each atomic claim's verdict, the exact
  quote, the source and a confidence.
- **Other agents → `VerifyRequest` / `VerifyResponse`** (`agents/verifier/standalone_messages.py`).
  Structured, at most 20 claims and 3 links, one result per claim
  `{claim, verdict, quote, url}`.

For ASI:One to find it, the agent must run in mailbox mode with its Agentverse profile
(`docs/agents/verifier.md`) published; see `docs/MARKETPLACE.md`.

## Live agent

- Address `agent1qvxtuwej58zdn8htcye2x4ckzeltpyq3neh8a567s055tnx6pwygsv86rc8`, handle `@present-verifier`.
  The submitted template agent is still `@coby-verifier` (`agents/verifier/README.md`); which one the
  submission uses is an open question for the team.
- Kept online with `scripts/keep_verifier_running.py` (restarts it if it stops) and, on Windows,
  `scripts/install_verifier_task.ps1` (starts it at logon). 24/7 options: `docs/DEPLOY.md`, "Always on".
