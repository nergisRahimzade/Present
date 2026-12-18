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
| Env vars | `ASI_ONE_API_KEY`, `GITHUB_TOKEN`, `AGENT_MODE=local` (see step 3 for `mailbox`) |

Check it: `https://<backend>.onrender.com/health` returns `{"ok": true}` and `/docs` shows the API.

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

The three submitted agents (`@coby-scraper`, `@coby-pitch`, `@coby-verifier`) are registered
under Coby's Agentverse account as **mailbox** agents. Two ways to serve them:

**A. Mailbox from the backend container (recommended).** Set on the backend service:
`AGENT_MODE=mailbox`, `SCRAPER_SEED`, `PITCH_SEED`, `VERIFIER_SEED` (Coby's three seeds),
`TTS_SEED` (any new secret phrase), and Coby's `AGENTVERSE_API_KEY`.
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
