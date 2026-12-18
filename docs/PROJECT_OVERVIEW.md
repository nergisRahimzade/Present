# Project overview & system design

**Verified Pitch Generator** · AgentVerse Winterhack (Christmas Edition), AWS Builder Loft, San Francisco

> We turn a project's links into a pitch script and audio where every claim is checked against the sources. A team pastes its repo and demo links, our agents write the pitch, and the Verifier proves each sentence with a quote from the sources or flags it.

---

## 1. Summary

**Problem.** Hackathon teams, students and founders write pitches fast and from memory. AI pitch writers make this worse: they overclaim features, invent numbers and drift from what the code actually does.

**Solution.** Three Fetch.ai agents work as one pipeline:

- **Scraper + Cleaner** turns links into a structured project brief, with a source URL for every field.
- **Pitch agent** writes a pitch script from the brief.
- **Verifier** checks every claim against the sources, rejects any evidence it can't find in the source text, and sends failed claims back for a rewrite.

**Target track:** Content and Video (backup: Build a Startup).
**Target prizes:** Fetch.ai Best Use, Fetch.ai Most Popular Agent (by selling the Verifier), BAND Agent-to-Agent.

### Hackathon rules that shape the design

- Build at least 3 agents with uAgents, register them on Agentverse, and make them findable on ASI:One.
- Combine our work with at least 2 creations from 2 different people, show how they work together, and credit every creator.
- Everyone gets 100 marketplace credits. No fake trades, second accounts or buying our own work.
- The demo is 3 minutes: what we built, what we bought and who made it.
- Submission needs the track, our 3 agent addresses, a list of purchases and sellers, the repo, and a 2–3 minute demo video. Due 6:00 PM.

---

## 2. Scope

We ship one workflow and make it reliable: **links in → verified pitch script + audio out.** The Verifier is the technically deep part; every other component stays as simple as possible.

### Core workflow

1. The user pastes 2–3 links (GitHub repo, live demo URL, optional doc URL) and picks a length (1 or 3 min) and an audience (judges or investors).
2. The Scraper + Cleaner builds the project brief and stores the source chunks.
3. The Pitch agent writes the script, one `claim_id` per sentence.
4. The Verifier checks every claim and produces a report with a groundedness score.
5. Failed claims go back to the Pitch agent for one rewrite. Only the rewritten sentences are verified again.
6. The bought TTS agent produces audio from the final script.
7. The results page shows the script with verdict badges, the source quotes, the score before and after the fix, and the audio.

### Definition of done

- Runs end to end on all 5 test projects without manual help.
- Every agent-to-agent message matches the agreed schema.
- Every failure (page can't be scraped, LLM timeout, bought agent down) shows a clear message on the website instead of hanging.
- One perfect run is cached as a demo backup.

### Add-on: agents vote on the pitch angle

Built only if the core workflow is done by 4:30 PM. Before the script is written, three agents each propose an angle and vote: the Pitch agent proposes a technical angle, the Verifier argues for the angle the sources support best, and a bought persona agent proposes the audience's angle. The winner reaches the Pitch agent as one parameter, `angle`. If the add-on is cut, `angle` defaults to `"technical"` and nothing else changes.

### Out of scope

- Slides, video, translation, rehearsal mode, Q&A prep, exports
- PDF uploads (links only)
- User accounts, saved history, deployment beyond the demo laptop

---

## 3. System architecture

Agents hand work to each other directly through uAgents messages, the job store holds all data, and the website only talks to the job store.

```
                    POST /jobs
  Website (React) ─────────────►  Job store (FastAPI + SQLite)
        ▲          poll status        │   tables: jobs, chunks, brief, scripts,
        └─────────────────────────────┤           claims, events, outputs
                                      │ JobRequest (REST)
                                      ▼
   ┌──────────────── Fetch.ai agents (uAgents on Agentverse) ────────────────┐
   │                                                                          │
   │                         Scraper + Cleaner                                │
   │                                │ BriefReady                              │
   │                                ▼                                         │
   │   Persona voter ─ vote ─►  Pitch agent  ◄───────┐                        │
   │   (bought, add-on)             │ DraftReady     │ FixRequest (max once)  │
   │                                ▼                │                        │
   │                            Verifier ────────────┘                        │
   │                                │ Verified                                │
   │                                ▼                                         │
   │                         TTS / voice (bought)                             │
   └──────────────────────────────────────────────────────────────────────────┘
        Every agent reads and writes data in the job store by job_id
```

### Components and where they run

| Component | Technology | Runs on |
|---|---|---|
| Agents | Python `uagents`, one process per agent, Agentverse mailbox on | Demo laptop |
| Job store | FastAPI + SQLite | Demo laptop |
| Website | React + Vite + Tailwind; polls `GET /jobs/{id}` and `/events` | Demo laptop |
| External APIs | LLM (structured JSON output), embeddings, GitHub REST API, bought agents | Hosted |
| Libraries | `httpx`, `trafilatura`, `rank_bm25`, `numpy`, `rapidfuzz` | — |

---

## 4. Agents and message contracts

Agents pass only small messages with a `job_id`. Large data (scraped text, chunks, scripts, reports) lives in the job store. The contracts are agreed in the first 30 minutes and don't change after that.

| Agent | Owner | Receives | Does | Sends |
|---|---|---|---|---|
| Scraper + Cleaner | ours | `JobRequest` (REST from the job store) | Fetches pages and GitHub files, cleans text, chunks it, builds the brief | `BriefReady` → Pitch agent |
| Pitch agent | ours | `BriefReady`, `FixRequest` | Writes the script (version 1) or rewrites failed sentences (version 2) | `DraftReady` → Verifier |
| Verifier | ours | `DraftReady` | Runs the 5 verification layers | `FixRequest` → Pitch agent, or `Verified` → TTS |
| TTS / voice | bought | `Verified` (or its own input format) | Turns the final script into audio | audio URL → job store |
| Persona voter (add-on) | bought | angle proposals | Votes on the pitch angle | vote → Pitch agent |

Message models live in [`shared/messages.py`](../shared/messages.py), which every agent imports:

```python
from uagents import Model

class JobRequest(Model):
    job_id: str
    urls: list[str]
    length_sec: int        # 60 or 180
    audience: str          # "judges" | "investors"

class BriefReady(Model):
    job_id: str

class DraftReady(Model):
    job_id: str
    version: int           # 1 = first draft, 2 = after fixes

class FixRequest(Model):
    job_id: str
    failed_claim_ids: list[str]

class Verified(Model):
    job_id: str
    score: float           # groundedness, 0-1
```

### Job store records

SQLite tables, or JSON columns keyed by `job_id`:

| Table | Fields |
|---|---|
| `jobs` | `job_id, status, urls, length_sec, audience, angle, created_at` |
| `chunks` | `chunk_id, job_id, url, text, start_offset, end_offset` |
| `brief` | `job_id, problem, solution, features[], tech_stack[], metrics[]`, each item with its `chunk_id` |
| `scripts` | `job_id, version, sentences[{sentence_id, text}]` |
| `claims` | `claim_id, job_id, sentence_id, text, type, verdict, quote, chunk_id, confidence, checks[]` |
| `events` | `job_id, agent, message, ts` (feeds the live agent view) |
| `outputs` | `job_id, audio_url, score_v1, score_v2` |

### Job store API

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/jobs` | Create a job and send `JobRequest` to the Scraper's REST endpoint |
| `GET` | `/jobs/{id}` | Status, script, claims, scores, audio URL |
| `GET` | `/jobs/{id}/events` | Agent events for the live view (the website polls every second) |
| `POST` | `/jobs/{id}/events` | Agents report status |

---

## 5. Verifier design

The Verifier can't make up its own evidence: every verdict must quote a real passage, and code checks that the quote exists in the source. This is the feature we lead the demo with.

**Layer 1: Claim extraction.** One LLM call with structured output splits each script sentence into atomic claims and types them: `numeric` ("90% accuracy"), `tech` ("built with React"), `feature` ("supports 3 languages") or `qualitative`.

**Layer 2: Evidence retrieval.** Hybrid search over the job's chunks: BM25 keyword scores (`rank_bm25`) plus embedding cosine similarity, held in memory with numpy. Each claim gets its top 3 chunks. No vector database.

**Layer 3: LLM judge with a forced quote.** For each claim and its evidence, the judge returns `{verdict, quote, chunk_id, reasoning}`, where `verdict` is `supported`, `contradicted` or `not_enough_info`, and `quote` must be copied exactly from the evidence.

**Layer 4: Code checks.** These run after the judge and can override it.

- **Quote check:** the quote must appear in its chunk (exact match, or a `rapidfuzz` partial ratio of at least 90). If it fails, the judge runs once more; a second failure marks the claim `unverifiable`.
- **Number check:** numbers pulled by regex from the claim and the quote must match. A `supported` verdict with different numbers becomes `contradicted`.
- **README vs code check:** `tech` claims are checked against the dependency files fetched through the GitHub API (`package.json`, `requirements.txt`, `pyproject.toml`), not only the README.
- **Cross-source conflicts:** two sources giving different values for the same fact produce a `mismatch` with both quotes.

**Layer 5: Scoring and the fix loop.** Each claim's confidence combines the judge verdict, the retrieval score and the code-check results. The groundedness score is the share of claims that end `supported`. Failed claims go to the Pitch agent in one `FixRequest`; on version 2, only rewritten sentences are verified again. The loop runs at most once.

### Verdicts shown to the user

| Verdict | Badge | Meaning |
|---|---|---|
| `supported` | ✓ | A quote in the sources backs the claim |
| `contradicted` | ✗ | A quote in the sources says something different |
| `mismatch` | ⚠ | Two sources disagree with each other |
| `not_enough_info` | ? | No source mentions it |
| `unverifiable` | — | The judge's quote failed the quote check twice |

### Build order (each step leaves a working Verifier)

1. Layers 1 + 3: extraction and the judge with a forced quote (~45 min)
2. Layer 4 quote check (~20 min)
3. Layer 2 hybrid retrieval; before this, the judge reads all chunks (~40 min)
4. Layer 4 number and README vs code checks (~40 min)
5. Layer 5 score and incremental re-verify (~30 min)

---

## 6. Website

Two pages. The website talks only to the job store API and never calls agents directly.

**Page 1: Input**

- 2–3 URL fields (repo, demo, optional doc) with basic validation
- Length toggle (1 min / 3 min) and audience toggle (judges / investors)
- **Generate verified pitch** → `POST /jobs` → redirect to the results page

**Page 2: Results (`/jobs/:id`)**

- **Live agent view:** one row per agent with its status (waiting, working, done, failed) and latest event
- **Script with verdict badges:** clicking a badge opens a side panel with the source text, the quote highlighted, and a link to the URL
- **Score:** groundedness before and after the fix loop (version 1 vs version 2)
- **Verifier panels:** README vs code results for `tech` claims, and a counter for evidence the Verifier rejected
- **Audio player:** the TTS audio, with actual duration next to the target length
- **How the agents decided (add-on):** the three angle proposals, the votes and the winner
- **Credits:** each bought agent, its creator and what it did in the pipeline

**Error states:** a source that can't be scraped shows a warning on that URL and the job continues with the other sources. A failed agent shows its row as failed with the error message. If TTS fails, the script is still shown.

---

## 7. Marketplace

We buy 2 agents from 2 different people and keep both out of the critical path, so neither can break the core workflow. We sell the Verifier as a standalone agent.

| Slot | What to look for | Backup if nobody sells it | Fallback in our code |
|---|---|---|---|
| Bought #1 (core workflow) | TTS / voice agent | Any audio or voice-cloning agent | Our own basic TTS call |
| Bought #2 (add-on) | Persona or audience-simulator agent | Any agent that gives an opinion on a pitch | Skip the add-on; `angle = "technical"` |

Before buying, run the seller's test prompt and confirm its input/output format fits our message contracts.

**Selling.** The Verifier is listed on the marketplace with a clear test prompt: *send a claim + source URLs, get verdicts with quotes.*

---

## 8. Risks

| Risk | Fallback |
|---|---|
| A page is JS-heavy or blocks scraping | Use the GitHub API for README and files; skip the failed URL with a warning |
| LLM latency makes the demo slow | One judge call per 5 claims; cap at 20 claims per script |
| Agentverse mailbox delays messages | Run all agents locally with mailbox on; test the full chain early |
| A bought agent breaks or changes format | Our own TTS fallback; the add-on can be skipped |
| Message size limits on Agentverse | Only `job_id` and small fields in messages; data in the job store |
| The fix loop never ends | Hard limit of one rewrite pass |

---

## 9. Demo script (3 minutes)

1. **0:00** The problem: AI pitches overclaim, and nobody checks them.
2. **0:20** Paste our own repo link and start a job; the live agent view shows the agents passing work.
3. **1:00** Show a ⚠ or ? badge the Verifier caught, with the source quote highlighted.
4. **1:30** The fix loop runs; the score goes up (e.g. 62% → 100%) and only the changed sentences are re-checked.
5. **2:10** Play 15 seconds of the audio.
6. **2:30** What we built, what we bought, who made it: the credits panel.

---

## 10. Open questions

- Which LLM and embedding provider do we use, and whose API keys?
- Do we build our own TTS fallback, or rely fully on the bought agent?
- Is code written before the event allowed? (Check with the organizers.)
- What does "findable on ASI:One" require from each agent (e.g. a chat protocol handler)?
- Do we route messages through BAND for the agent-to-agent prize?
- Who presents the demo?
