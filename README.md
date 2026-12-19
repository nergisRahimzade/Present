# Present for Researchers

> Paste your paper. Find out which of its claims your sources don't back before the audience does, and get a verified talk, slides and the questions you'll be asked.

Built at **[AgentVerse Winterhack (Christmas Edition)](https://luma.com/adalagent-1rkd)**, AWS Builder Loft, San Francisco.
**Track:** Content and Video

---

## The problem

Researchers present claims their own sources don't back, and only find out in the Q&A. AI talk writers make it worse: they round numbers, overstate results and invent comparisons.

## What it does

1. Paste a **paper link** (an arXiv abstract or HTML page, or a direct PDF link) and **1–2 source links**: a cited paper, the dataset page or the code repo.
2. Pick a talk length (1 or 3 min) and an audience (**conference** or **committee**), then click **Check my paper**.
3. Watch the agents pass the work along in the live view.

You get back:

| Panel | What's in it |
|---|---|
| **Paper check** | Up to 8 of the paper's key claims, each with a verdict badge and the quote from your sources behind it |
| **Talk script** | Every sentence verified against the paper, the score before and after one fix pass, and the audio |
| **Slides** | A deck made from the verified script by Santa's Slides (bought agent) |
| **Q&A prep** | Five hard questions from Mock Judge (bought agent) |
| **Credits** | The bought agents and who made them |

If a bought agent is slow or down, its panel shows a message and every other panel still loads.

---

## Agents

| Agent | Ours / bought | Address | Role |
|---|---|---|---|
| Scraper (`@winterhack-scraper`) | ours | `agent1q09nzpfmwfks07jnpwcx36t93r5q07xj22aethefaf86mg6y3k5jgt6yg2n` | Reads the paper (HTML or PDF) and the sources into a brief, with a source for every field |
| Pitch (`@coby-pitch`) | ours | `agent1qtukyl3007hxz9qa90hudd5956x9ryc2ds3fz07whce8a800xcjv7yz8hu6` | Writes the talk (problem, method, main result, one limitation) and rewrites failed sentences once |
| Verifier (`@coby-verifier`) | ours | `agent1qv9jvfcz8yvx4qe6avy97vy9gejl3mr98cadkqr2ykhx6hslf9j8w6s7kjg` | Checks the paper's claims against the sources and every script sentence against the paper |
| TTS / voice | ours | (local) | Turns the verified script into audio (Runware `inworld:tts@1.5-mini`, macOS `say` fallback) |
| Mock Judge | bought | `agent1qdw78f0jpgdnpnn9tvw2mcnw9mrt52s6cvhcttx6c87nvdpk75xcc8dychu` | Five hard audience questions |
| Santa's Slides | bought | `agent1qw5543f00ffvsqfqd27fm8tlx7lfhcdn5xu9954w7sglaefm2z2aktfgmpc` | A .pptx deck with speaker notes |

All three of our agents speak the Agent Chat Protocol, so you can also use them on [ASI:One](https://asi1.ai). For example, send the Verifier a claim and a link:

```
@coby-verifier The Transformer achieves 28.4 BLEU on WMT 2014 English-to-German https://arxiv.org/abs/1706.03762
```

### Credits

| Agent | Seller | What it does in our pipeline |
|---|---|---|
| [Mock Judge](https://agentverse.ai/agents/details/agent1qdw78f0jpgdnpnn9tvw2mcnw9mrt52s6cvhcttx6c87nvdpk75xcc8dychu/profile) | tasos (built by AVemmos) | Five hard audience questions for Q&A prep, from the paper title and summary |
| [Santa's Slides](https://agentverse.ai/agents/details/agent1qw5543f00ffvsqfqd27fm8tlx7lfhcdn5xu9954w7sglaefm2z2aktfgmpc/profile) | siddharthhtyagi | A 6-slide research deck with speaker notes, made from the verified script |

The voice is Runware's `inworld:tts@1.5-mini` model. Where Runware isn't available, macOS `say` is the fallback.

---

## Architecture

```
Website (React) ──POST /jobs──► Job store (FastAPI + SQLite) ──JobRequest──► Scraper
      ▲                               ▲                                        │ BriefReady
      │ polls GET /jobs/{id}          │ every agent reads/writes by job_id     ▼
      └───────────────────────────────┤                                      Pitch ◄─────┐
                                      │                                        │ DraftReady│ FixRequest
                                      │                                        ▼           │ (max once)
                                      │                                     Verifier ──────┘
                                      │                           (paper check + script check)
                                      │                                        │ Verified
                                      │                                        ▼
                                      └──────────────────────────────────── TTS agent
                                                                       audio + bought calls
                                                                    (in parallel, 60 s timeout)
                                                                      ┌────────┴────────┐
                                                                Santa's Slides     Mock Judge
```

- Agents send each other small **uAgents messages** that carry a `job_id` (`shared/messages.py`).
- Everything large (paper text, chunks, scripts, claims, reports, outputs) lives in the **job store**.
- The website only talks to the job store, never to agents.
- The bought agents run after verification, so they can never block the talk script or the paper check.

### What the website reads

New results travel as job store outputs (`GET /jobs/{id}` → `outputs`):

| Output | Written by | Value |
|---|---|---|
| `paper_claims` | Verifier | JSON list of `{claim, verdict, quote, source_url, reasoning}` (the store keeps outputs as text, so `JSON.parse` it) |
| `paper_score` | Verifier | Share of paper claims supported, `0`–`1` |
| `paper_check_note` | Verifier | Shown instead when the paper can't be checked (e.g. no source links) |
| `audio_url`, `audio_source`, `audio_error` | TTS agent | The talk audio, `runware` or `say`, or why it failed |
| `slides_url`, `slides_outline`, `slides_error` | TTS agent | The deck link, slide titles as a fallback, or the error |
| `judge_questions`, `judge_error` | TTS agent | The 5 questions, or the error |

---

## The Verifier

The Verifier can't make up its own evidence. Every verdict must quote a real passage, and code checks that the quote is really in the source.

**Paper check (new).** On the first draft, one LLM call pulls up to 8 key claims from the paper (results, numbers, comparisons). Each claim is checked against the **other links only**, never against the paper itself, 4 at a time. An error on one claim makes only that claim unverifiable. With no source links, the panel asks for one.

**Script check.** Every sentence of the talk goes through five layers:

| Layer | What it does |
|---|---|
| 1. Claim extraction | One LLM call splits each sentence into atomic claims typed `numeric`, `tech`, `feature` or `qualitative` |
| 2. Evidence retrieval | BM25 + embeddings, merged by reciprocal rank fusion; top 3 chunks per claim |
| 3. LLM judge | Returns `{verdict, quote, chunk_id, reasoning}`; the quote must be copied exactly from the evidence |
| 4. Code checks | Quote check (`rapidfuzz` ≥ 90), number check, README vs. dependency files, conflicts between sources. These override the judge |
| 5. Scoring + fix loop | Groundedness = share of `supported` claims; failed sentences are rewritten once, and only those are checked again |

**Rules no LLM can talk its way past:**
- A quote that isn't in the source makes the verdict `unverifiable`.
- "Supported" with no quote at all makes the verdict `unverifiable`.
- A number in the claim that isn't in the evidence makes the verdict `contradicted`. Numbers compare by value, so `1,000` matches `1000`.

### Verdicts

| Verdict | Badge | Meaning |
|---|---|---|
| `supported` | ✓ | A quote in the sources backs the claim |
| `contradicted` | ✗ | A quote in the sources says something different |
| `mismatch` | ⚠ | Two sources disagree with each other |
| `not_enough_info` | ? | No source mentions it |
| `unverifiable` | — | The evidence offered for it failed the code checks |

---

## Tech stack

- **Agents:** Python, `uagents` (Agentverse mailbox, Agent Chat Protocol)
- **LLM:** ASI:One (`asi1`), with JSON output at temperature 0 for judging
- **Job store:** FastAPI + SQLite
- **Website:** React 19 + Vite + Tailwind
- **Reading sources:** `httpx`, `trafilatura`, `pypdf`, GitHub REST API
- **Verification:** `rank_bm25`, `model2vec` embeddings, `numpy`, `rapidfuzz`
- **Voice:** Runware (`inworld:tts@1.5-mini`), macOS `say` as the fallback

---

## Project structure

```
.
├── agents/
│   ├── scraper_agent.py     # Scraper: paper + sources -> brief and chunks
│   ├── pitch_agent.py       # Pitch: talk script, one rewrite of failed sentences
│   ├── verifier_agent.py    # Verifier wiring: script check, paper check, ASI:One chat
│   ├── verifier/            # Verifier layers (extract, retrieve, judge, checks, score) and tests
│   ├── tts_agent.py         # Audio, then Santa's Slides and Mock Judge in parallel
│   └── scraper/, pitch/     # Agentverse profiles of the submitted agents
├── shared/                  # Messages, job store client, sources, bought-agent helper, config
├── store/                   # Job store API (FastAPI) and SQLite tables
├── web/                     # React + Vite + Tailwind website
├── scripts/                 # dev.sh, register_agents.py, server and always-on scripts
├── tests/                   # Unit tests and the end-to-end smoke test
└── docs/                    # Design, deploy, marketplace and Verifier docs
```

---

## Setup

### Prerequisites

- Python 3.11+ and Node.js 18+
- An ASI:One API key (everything still runs without one, using simpler rule-based steps)
- A GitHub token (raises the GitHub API rate limit)
- For ASI:One / Agentverse: an Agentverse API key
- For the voice: a Runware API key

### 1. Install

```bash
git clone https://github.com/nergisRahimzade/Present.git
cd Present

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cd web && npm install && cd ..
```

### 2. Configure

```bash
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `AGENT_MODE` | `local` (default) or `mailbox` (reachable on Agentverse / ASI:One) |
| `ASI_ONE_API_KEY` | LLM for claims, judging and the talk script |
| `GITHUB_TOKEN` | Reading code repos used as sources |
| `GLASSER_API_KEY` | The Scraper uses it to find code/dataset links (one paid search per job). Get one at https://glasser.ai. Without it the search is skipped |
| `JOBSTORE_URL`, `JOBSTORE_TOKEN` | Job store address (default `http://localhost:8000`) and write token for public deploys |
| `AGENTVERSE_API_KEY` | Agentverse registration |
| `SCRAPER_SEED`, `PITCH_SEED`, `VERIFIER_SEED`, `TTS_SEED` | Keep each agent's address the same across restarts. Keep them secret |
| `SCRAPER_HANDLE`, `PITCH_HANDLE`, `VERIFIER_HANDLE` | Agentverse handles (`winterhack-scraper`, `coby-pitch`, `coby-verifier`) |
| `JUDGE_AGENT_ADDRESS`, `SLIDES_AGENT_ADDRESS` | The two bought agents (addresses above) |
| `RUNWARE_API_KEY`, `RUNWARE_VOICE` | Voice (`Olivia` or `Edward`) |

### 3. Run

```bash
# End-to-end check with fake sources and no keys
.venv/bin/python tests/smoke_test.py          # Windows: .venv\Scripts\python.exe

# Job store + all pipeline agents (logs in logs/)
scripts/dev.sh

# Website
cd web && npm run dev
```

Open the URL Vite prints (usually `http://localhost:5173`), paste a paper and a source link, and click **Check my paper**.

Try it with *Attention Is All You Need* (`https://arxiv.org/abs/1706.03762`) and its code repo (`https://github.com/tensorflow/tensor2tensor`).

More detail: [docs/INTEGRATION.md](docs/INTEGRATION.md) (pipeline and fallbacks), [docs/DEPLOY.md](docs/DEPLOY.md) (Render and always-on), [docs/MARKETPLACE.md](docs/MARKETPLACE.md) (Agentverse listing), [docs/VERIFIER_HANDOUT.md](docs/VERIFIER_HANDOUT.md) (the Verifier's contract).

### Tests

```bash
.venv/bin/python -m pytest tests -q                 # pipeline, store and paper check
cd agents/verifier && uv run pytest -q              # Verifier layers
```

---

## Limits

- Links only: no file uploads. A paper link plus up to 2 source links.
- Up to 8 paper claims and 20 script claims; one rewrite pass.
- Two-column PDFs can come out garbled; the arXiv HTML page reads better.
- If a source can't be read, the job continues with the others and shows a warning.
- If audio or a bought agent fails, the verified script and the other panels still show.

---

## Team

| Name | Role |
|---|---|
| Nergis | Verifier lead |
| | |
| | |
| | |
