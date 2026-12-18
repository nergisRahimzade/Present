#!/usr/bin/env bash
# One-container backend for Render (or any Linux host): the four pipeline
# agents plus the job store on $PORT, under a supervisor that refuses to report
# healthy until every agent answers and exits if any of them dies.
#
# Render "Web Service" settings:
#   Build command:      pip install -r requirements.txt
#   Start command:      bash scripts/start_server.sh
#   Health check path:  /health
#   Env vars: see docs/DEPLOY.md. Never commit them.
set -euo pipefail
cd "$(dirname "$0")/.."
exec "${PYTHON:-python}" scripts/run_server.py
