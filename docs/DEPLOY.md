# Deploying

Today https://present-gnvj.onrender.com/ is the **website only** (a static site), built in
mock mode: every path returns the page, and there is no job store behind it.
To make it run real jobs:

## 1. Backend: one Render Web Service

Job store + the four pipeline agents in one container (they talk over localhost).

| Setting | Value |
|---|---|
| Root directory | repo root |
| Build command | `pip install -r requirements.txt` |
| Start command | `bash scripts/start_server.sh` |
| Health check path | `/health` |
| Env vars | `ASI_ONE_API_KEY`, `GITHUB_TOKEN`, `GLASSER_API_KEY`, `JOBSTORE_TOKEN` (any long random string), `AGENT_MODE=local` (see step 3 for `mailbox`) |

The Scraper uses `GLASSER_API_KEY` to find code/dataset links, with one paid search per job. Get a key at
https://glasser.ai. Without it the Scraper still starts, and each job gets a "Glasser skipped" warning.

`scripts/start_server.sh` runs a supervisor (`scripts/run_server.py`):
- the job store only starts once all four agents pass the uAgents readiness probe for their own
  address (`HEAD /submit` → `x-uagents-status: ready`; a 503 or any other answer is not ready); if one exits or isn't
  ready within `READY_TIMEOUT_SEC` (60 s), the deploy fails instead of looking healthy;
- `/health` returns `{"ok": true, "agents": {...}}` only while every agent passes that probe, and 503 otherwise;
- if any process dies later, the service exits so Render restarts it.

**Writes are protected:** on Render (or with `PUBLIC_DEPLOY=1`) the service refuses to start
without `JOBSTORE_TOKEN`. With it set, every internal write route (`POST /jobs/{id}/...`)
needs the header `X-Jobstore-Token`. The agents send it automatically. The website only uses
`POST /jobs` and GETs, which stay open. Set the same token anywhere agents run outside this container.

Notes:
- SQLite and audio files live on the container disk and are wiped on redeploy. Fine for the demo.
- Render's free tier sleeps after 15 min idle; the first request then takes ~1 min. Open `/health` before the demo.
- No macOS `say` on Linux: audio comes from the bought TTS agent if set, otherwise the website uses the browser voice (`audio_error` is set).

## 2. Website: point it at the backend

On the static site's settings, add these env vars and redeploy (Vite reads them at build time):

```
VITE_USE_MOCK=false
VITE_API_URL=https://<backend>.onrender.com
```

The job store already allows cross-origin requests, so no proxy is needed.

## 3. Agentverse / ASI:One

The three submitted agents (`@winterhack-scraper`, `@coby-pitch`, `@coby-verifier`, as set in `agents/*/agent.py` on main) are registered
under Coby's Agentverse account as **mailbox** agents. Two ways to serve them:

**A. Mailbox from the backend container (recommended).** Set on the backend service:
`AGENT_MODE=mailbox`, `SCRAPER_SEED`, `PITCH_SEED`, `VERIFIER_SEED` (Coby's three seeds),
`TTS_SEED` (any new secret phrase), Coby's `AGENTVERSE_API_KEY`, and the handles explicitly:

```
SCRAPER_HANDLE=winterhack-scraper
PITCH_HANDLE=coby-pitch
VERIFIER_HANDLE=coby-verifier
```

Without them, seeds from the root env default to `@present-*` handles, and the agents would
re-publish their profiles under new names. `python scripts/register_agents.py --check` prints
the handle and address each agent will use; check them against the submitted agents' handles and addresses first.
The agents then keep their addresses, are reachable on ASI:One, and still talk to the job store
and each other over localhost. Only one machine may run a given seed at a time, so stop the
same agents on laptops.

**B. Hosted agents on Agentverse.** Hosted code runs on Agentverse's servers, so it can't reach
`localhost`. It would need:
- the job store's public URL as `JOBSTORE_URL` (e.g. `https://<backend>.onrender.com`);
- the job store to send `JobRequest` as an Agentverse message instead of the REST call to
  `SCRAPER_URL` (code change in `store/main.py`, not built yet);
- the agent code and its libraries (`httpx`, `trafilatura`, `rapidfuzz`, ...) to be supported by
  the hosted runtime. Check this with Coby before choosing B.

The job store has no auth, so with B anyone who finds the URL can write to it. Acceptable for
the demo; add a shared token header if it stays up.

## 4. Always on

An agent is reachable on ASI:One only while its process is running and connected to its
Agentverse mailbox. Messages sent while it is down wait in the mailbox and are answered when it
comes back. Two ways to keep it up:

**On a laptop (while it is on).** `scripts/keep_verifier_running.py` runs the Verifier in mailbox
mode and restarts it when it exits (5 s, doubling to 5 min). On Windows,
`scripts/install_verifier_task.ps1` makes it a scheduled task that starts at logon with no window;
`-Uninstall` removes it. Log: `logs/verifier-always-on.log`. Stop any other copy of the same seed
first, here or on the backend.

**24/7 (backend on Render, option A in step 3).** Free web services sleep after 15 min with no
*incoming* HTTP request. The mailbox client only makes outgoing calls, so it does not keep the
service awake, and a sleeping agent answers ASI:One only once something wakes it. Either:
- have an uptime monitor (e.g. UptimeRobot or cron-job.org, free) `GET /health` every 10 min, or
- use a paid instance, which never sleeps.

Check the free tier's monthly instance hours cover one service running all month.
