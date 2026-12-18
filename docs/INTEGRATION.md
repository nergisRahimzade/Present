# Integration guide

How the pipeline is wired, how to run it, and where each teammate's work plugs in.

## Run it

```bash
.venv/bin/python tests/smoke_test.py   # full end-to-end check, no keys needed (~30 s)
scripts/dev.sh                         # job store + 4 agents; logs in logs/
```

Job store API docs: http://localhost:8000/docs

## Pipeline

```
POST /jobs ─► store ─REST /job─► scraper_agent ─BriefReady─► pitch_agent ─DraftReady v1─► verifier_agent
                                                              ▲                              │
                                                              └──── FixRequest (once) ───────┤
                                                                                             ▼
                                         pitch_agent ─DraftReady v2─► verifier_agent ─Verified─► tts_agent ─► done
```

- Messages carry only `job_id` and small fields (`shared/messages.py`). Everything else is in the job store.
- Any step that raises marks the job `failed` with `error = "<agent>: <reason>"` and an error event.
- A link that can't be scraped is skipped with a warning; the job fails only if no link works.
- If audio fails, the job still ends `done` with the verified script and a warning.

Job `status` goes: `created → scraping → writing → verifying → fixing → verifying → tts → done` (or `failed`).

## Files

| File | What it is |
|---|---|
| `shared/messages.py` | Message contracts (unchanged) |
| `shared/config.py` | Ports, seeds, addresses, `make_agent()` for local vs mailbox mode, Agentverse profiles |
| `shared/jobstore.py` | Helpers agents use to read/write the store and to `fail()` a job |
| `shared/llm.py` | ASI:One client (`chat`, `chat_json`); `available()` is false without a key |
| `shared/bought.py` | Chat-protocol client for bought agents with timeout + fallback |
| `store/main.py`, `store/db.py` | FastAPI + SQLite job store |
| `agents/{scraper,pitch,verifier,tts}_agent.py` | Pipeline agents (uAgents) |
| `agents/{scraper,pitch,verifier}/agent.py` | Coby's ASI:One chat agents (fetch-hackkit), untouched |
| `scripts/dev.sh` | Starts everything |
| `scripts/register_agents.py` | One-command Agentverse registration |
| `tests/smoke_test.py`, `tests/fake_bought_agent.py` | End-to-end test and a fake bought agent |

## Where teammates plug in

- **Scraper:** replace `build_brief()` in `agents/scraper_agent.py` (rule-based today) with an LLM brief if wanted. Chunks are already stored.
- **Pitch:** voice and writer in `agents/pitch/pitchcraft.py` (`llm_script()`, `rewrite()`, `quick_pitch()`; `stub_script()` without a key), used by both `agents/pitch_agent.py` and Coby's `agents/pitch/agent.py`. Two voices, `formal` (keynote) and `informal` (demo day), chosen by the optional `tone` on `POST /jobs` (default: formal for investors, informal for judges). Run `PITCH_AGENT=hackkit scripts/dev.sh` to use Coby's agent as the Pitch step; both share the pitch seed, so run only one.
- **Verifier:** replace `verify_one()` in `agents/verifier_agent.py` with the five layers from `agents/verifier/*.py`. Keep its return shape: `{claim_id, version, text, verdict, quote, chunk_id, reasoning}`.
- **Website:** `POST /jobs {urls, length_sec, audience}`, then poll `GET /jobs/{id}` (status, script, claims, score_before/after, audio_url, error) and `GET /jobs/{id}/events?after=<last id>`. Audio at `JOBSTORE_URL + audio_url` when it starts with `/`.

## Bought agents

Set an address in `.env` to use one; leave it empty for the fallback. They only work with `AGENT_MODE=mailbox` (their replies come through Agentverse).

| Variable | Used by | Sent | Expected reply | Fallback |
|---|---|---|---|---|
| `TTS_AGENT_ADDRESS` | tts_agent | the final script text | a message with an audio link | macOS `say` → `/audio/<job>.wav` |
| `PERSONA_AGENT_ADDRESS` | pitch_agent | a vote request | one of technical / impact / market | `technical` |
| `SOURCE_AGENT_ADDRESS` | scraper_agent | "read this URL" for pages we can't scrape | the page text | skip the link |

`BOUGHT_TIMEOUT_SEC` caps the wait. Paid agents (Payment Protocol) aren't handled in code: buy access on Agentverse first. Credit each creator in README.md.

## Register on Agentverse

1. Fill `AGENTVERSE_API_KEY`, `SCRAPER_SEED`, `PITCH_SEED`, `VERIFIER_SEED`, `TTS_SEED` in `.env`.
2. `.venv/bin/python scripts/register_agents.py --check` (shows handles and addresses)
3. `.venv/bin/python scripts/register_agents.py`
4. Set `AGENT_MODE=mailbox` and run `scripts/dev.sh`. The agents reconnect at startup.
5. Copy the addresses into README.md's Agents table.

Note: Coby's three chat agents (`@coby-scraper` etc.) are separate Agentverse identities. The team should decide which set is submitted as "our 3 agents"; the pipeline ones do the real work.
