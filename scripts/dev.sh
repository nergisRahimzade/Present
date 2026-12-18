#!/usr/bin/env bash
# Start the job store and the four pipeline agents. Ctrl-C stops them all.
# Logs go to logs/<name>.log. Run from anywhere: scripts/dev.sh
# PITCH_AGENT=hackkit scripts/dev.sh runs Coby's agents/pitch/agent.py (pipeline +
# ASI:One chat as @coby-pitch) as the Pitch step instead of agents/pitch_agent.py.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
mkdir -p logs
pids=()
cleanup() { kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

$PY -m uvicorn store.main:app --port "${STORE_PORT:-8000}" >logs/store.log 2>&1 & pids+=($!)
for a in scraper pitch verifier tts; do
  if [ "$a" = pitch ] && [ "${PITCH_AGENT:-}" = hackkit ]; then
    agents/pitch/.venv/bin/python agents/pitch/agent.py >logs/pitch.log 2>&1 & pids+=($!)
    continue
  fi
  $PY -m "agents.${a}_agent" >"logs/${a}.log" 2>&1 & pids+=($!)
done
echo "Job store: http://localhost:${STORE_PORT:-8000}/docs   logs: logs/*.log   (Ctrl-C to stop)"
wait
