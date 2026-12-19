# Verified Pitch Generator

> Paste your project links. Get a pitch script and audio where every claim is proven by a quote from your sources.

Built at **[AgentVerse Winterhack (Christmas Edition)](https://luma.com/adalagent-1rkd)**, AWS Builder Loft, San Francisco.
**Track:** Content and Video

📄 Full system design: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md)

---

## The problem

Hackathon teams, students and founders write pitches fast and from memory. AI pitch writers make it worse: they overclaim features, invent numbers and drift from what the code actually does.

## What it does

1. You paste 2–3 links (GitHub repo, live demo, optional doc) and pick a length (1 or 3 min) and an audience (judges or investors).
2. Our agents scrape the sources, write a pitch script, and **verify every sentence against the sources**.
3. Claims that fail are sent back for one rewrite.
4. You get the final script with a verdict badge on every claim, the source quote behind it, a groundedness score (before and after the fix), and the audio.

---

## Agents

| Agent | Owner | Agentverse address | Role |
|---|---|---|---|
| Scraper + Cleaner | ours | `agent1q09nzpfmwfks07jnpwcx36t93r5q07xj22aethefaf86mg6y3k5jgt6yg2n` | Turns links into a structured project brief, with a source for every field |
| Pitch agent | ours | `agent1qtukyl3007hxz9qa90hudd5956x9ryc2ds3fz07whce8a800xcjv7yz8hu6` | Writes the script (one `claim_id` per sentence) and rewrites failed claims |
| Verifier | ours | `agent1qv9jvfcz8yvx4qe6avy97vy9gejl3mr98cadkqr2ykhx6hslf9j8w6s7kjg` | Checks every claim against the sources and rejects evidence it can't find |
| TTS / voice | ours | (local) | Turns the final script into audio (Runware `inworld:tts@1.5-mini`, macOS `say` fallback) |
| Mock Judge | bought | `agent1qdw78f0jpgdnpnn9tvw2mcnw9mrt52s6cvhcttx6c87nvdpk75xcc8dychu` | Asks the five hard Q&A questions |
| Santa's Slides | bought | `agent1qw5543f00ffvsqfqd27fm8tlx7lfhcdn5xu9954w7sglaefm2z2aktfgmpc` | Turns the verified script into a .pptx deck |

### Credits (bought agents)

| Agent | Creator | What it does in our pipeline |
|---|---|---|
| [Mock Judge](https://agentverse.ai/agents/details/agent1qdw78f0jpgdnpnn9tvw2mcnw9mrt52s6cvhcttx6c87nvdpk75xcc8dychu/profile) | tasos (built by AVemmos) | Five hard audience questions for Q&A prep, from the paper title and summary |
| [Santa's Slides](https://agentverse.ai/agents/details/agent1qw5543f00ffvsqfqd27fm8tlx7lfhcdn5xu9954w7sglaefm2z2aktfgmpc/profile) | _seller from SUBLET listing_ | A 6-slide research deck with speaker notes, made from the verified script |

---

## Architecture

```
Website (React) ──► Job store API (FastAPI + SQLite) ──► Scraper + Cleaner
                          ▲                                   │ BriefReady
                          │ read/write by job_id              ▼
                          │                              Pitch agent ◄──┐
                          │                                   │ DraftReady │ FixRequest
                          │                                   ▼            │ (max once)
                          │                               Verifier ────────┘
                          │                                   │ Verified
                          │                                   ▼
                          └────────────────────────────── TTS agent (bought)
```

- Agents talk to each other directly with **uAgents messages** that carry only a `job_id` and small fields.
- All large data (scraped text, chunks, scripts, claims, reports) lives in the **job store**.
- The website talks **only** to the job store. It never calls agents directly.

### Message contracts (`shared/messages.py`)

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

---

## The Verifier

The Verifier can't make up its own evidence. Every verdict must quote a real passage, and code checks that the quote exists in the source.

| Layer | What it does |
|---|---|
| 1. Claim extraction | One LLM call splits each sentence into atomic claims typed `numeric`, `tech`, `feature` or `qualitative` |
| 2. Evidence retrieval | Hybrid search: BM25 (`rank_bm25`) + embedding cosine similarity in numpy; top 3 chunks per claim |
| 3. LLM judge | Returns `{verdict, quote, chunk_id, reasoning}`; the quote must be copied exactly from the evidence |
| 4. Code checks | Quote check (`rapidfuzz` ≥ 90), number check (regex), README vs. dependency files, cross-source conflicts. These can override the judge |
| 5. Scoring + fix loop | Groundedness = share of `supported` claims; failed claims are rewritten once, and only rewritten sentences are verified again |

### Verdicts

| Verdict | Badge | Meaning |
|---|---|---|
| `supported` | ✓ | A quote in the sources backs the claim |
| `contradicted` | ✗ | A quote in the sources says something different |
| `mismatch` | ⚠ | Two sources disagree with each other |
| `not_enough_info` | ? | No source mentions it |
| `unverifiable` | — | The judge's quote failed the quote check twice |

The Verifier is also listed on the Agentverse marketplace as a standalone agent: **send a claim + source URLs, get verdicts with quotes.**

---

## Tech stack

- **Agents:** Python, `uagents` (Agentverse mailbox)
- **Job store:** FastAPI + SQLite
- **Website:** React + Vite + Tailwind
- **Scraping:** `httpx`, `trafilatura`, GitHub REST API
- **Verification:** `rank_bm25`, `numpy`, `rapidfuzz`, an LLM with structured JSON output, an embeddings API

---

## Project structure

```
.
├── shared/
│   └── messages.py          # uAgents message models every agent imports
├── agents/
│   ├── scraper_agent.py     # Scraper + Cleaner (REST endpoint for JobRequest)
│   ├── pitch_agent.py       # Pitch agent (draft + fix mode)
│   └── verifier/
│       ├── agent.py         # Verifier agent (message handlers)
│       ├── extract.py       # Layer 1: claim extraction
│       ├── retrieve.py      # Layer 2: hybrid retrieval
│       ├── judge.py         # Layer 3: LLM judge
│       ├── checks.py        # Layer 4: code checks
│       └── score.py         # Layer 5: scoring + fix loop
├── store/
│   ├── main.py              # Job store API (FastAPI)
│   └── db.py                # SQLite tables
├── web/                     # React + Vite + Tailwind website
├── tests/                   # Test projects and the Verifier test set
├── docs/
│   └── PROJECT_OVERVIEW.md  # Full system design
├── requirements.txt
└── .env.example
```

---

## Setup

### Prerequisites

- Python 3.11+
- Node.js 18+
- An LLM API key and an embeddings API key
- A GitHub token (raises the GitHub API rate limit)

### 1. Clone and install

```bash
git clone <repo-url>
cd <repo-folder>

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cd web && npm install && cd ..   # after the web app is scaffolded, see web/README.md
```

### 2. Configure environment

```bash
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `AGENT_MODE` | `local` (default) or `mailbox` (Agentverse / ASI:One) |
| `ASI_ONE_API_KEY` | ASI:One LLM for the pitch and judging (stubs run without it) |
| `AGENTVERSE_API_KEY` | Agentverse registration |
| `EMBEDDING_API_KEY` | Embeddings for retrieval |
| `GITHUB_TOKEN` | README and dependency files |
| `JOBSTORE_URL` | Default `http://localhost:8000` |
| `SCRAPER_SEED`, `PITCH_SEED`, `VERIFIER_SEED`, `TTS_SEED` | Seeds that keep each agent's address the same across restarts |
| `JUDGE_AGENT_ADDRESS` | Mock Judge (bought): Q&A questions |
| `SLIDES_AGENT_ADDRESS` | Santa's Slides (bought): .pptx deck |
| `TTS_AGENT_ADDRESS` | Address of the bought TTS agent |
| `PERSONA_AGENT_ADDRESS` | Address of the bought persona agent (optional) |
| `SOURCE_AGENT_ADDRESS` | Bought agent that reads pages we can't scrape (optional) |

### 3. Run

```bash
# End-to-end check, no keys needed
.venv/bin/python tests/smoke_test.py

# Job store + all four pipeline agents (logs in logs/)
scripts/dev.sh

# Website
cd web && npm run dev
```

See [docs/INTEGRATION.md](docs/INTEGRATION.md) for the pipeline, bought-agent fallbacks and Agentverse registration (`scripts/register_agents.py`).

Open the URL Vite prints (usually `http://localhost:5173`), paste your links and click **Generate verified pitch**.

---

## Job store API

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/jobs` | Create a job and send `JobRequest` to the Scraper |
| `GET` | `/jobs/{id}` | Status, script, claims, scores, audio URL |
| `GET` | `/jobs/{id}/events` | Agent events for the live view (polled every second) |
| `POST` | `/jobs/{id}/events` | Agents report status |

---

## Limits

- Links only (no PDF uploads)
- At most 20 claims per script; the judge checks claims in batches of 5
- One rewrite pass
- If a source can't be scraped, the job continues with the other sources and shows a warning
- If TTS fails, the verified script is still shown

---

## Team

| Name | Role |
|---|---|
| Nergis | |
| | |
| | |
| | |