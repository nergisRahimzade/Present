#!/usr/bin/env bash
# Start the job store and the four pipeline agents. Ctrl-C stops them all.
# Logs go to logs/<name>.log. Run from anywhere: scripts/dev.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
mkdir -p logs
pids=()
cleanup() { kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

$PY -m uvicorn store.main:app --port "${STORE_PORT:-8000}" >logs/store.log 2>&1 & pids+=($!)
for a in scraper pitch verifier tts; do
  $PY -m "agents.${a}_agent" >"logs/${a}.log" 2>&1 & pids+=($!)
done
echo "Job store: http://localhost:${STORE_PORT:-8000}/docs   logs: logs/*.log   (Ctrl-C to stop)"
wait
