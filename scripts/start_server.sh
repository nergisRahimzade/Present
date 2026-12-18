#!/usr/bin/env bash
# One-container backend for Render (or any Linux host): the four pipeline
# agents in the background and the job store in front on $PORT.
#
# Render "Web Service" settings:
#   Build command:  pip install -r requirements.txt
#   Start command:  bash scripts/start_server.sh
#   Env vars:       ASI_ONE_API_KEY, GITHUB_TOKEN, AGENT_MODE (local or mailbox),
#                   and in mailbox mode SCRAPER_SEED, PITCH_SEED, VERIFIER_SEED,
#                   TTS_SEED (+ AGENTVERSE_API_KEY). Never commit them.
# There is no macOS `say` on Linux, so audio comes from a bought TTS agent or
# the website's browser-voice fallback (audio_error is set).
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
# Agents reach the job store inside the container.
export JOBSTORE_URL="${JOBSTORE_URL:-http://127.0.0.1:${PORT:-8000}}"
for a in scraper pitch verifier tts; do
  "$PY" -m "agents.${a}_agent" &
done
exec "$PY" -m uvicorn store.main:app --host 0.0.0.0 --port "${PORT:-8000}"
