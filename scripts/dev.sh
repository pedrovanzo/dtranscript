#!/usr/bin/env bash
# One-command dev launch: FastAPI backend + Next.js frontend, both foregrounded here.
set -euo pipefail
cd "$(dirname "$0")/.."

cleanup() { kill 0; }
trap cleanup EXIT INT TERM

source .venv/bin/activate
python3 app.py &

(cd frontend && npm run dev) &

wait
