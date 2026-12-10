#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
PYTHONPATH=backend .venv/bin/python -m uvicorn observatory.main:app --host 127.0.0.1 --port 8765 --no-access-log &
api_pid=$!
frontend_pid=
cleanup() {
  kill "$api_pid" 2>/dev/null || true
  if [[ -n "$frontend_pid" ]]; then
    kill "$frontend_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd frontend
node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 3000 --strictPort &
frontend_pid=$!
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
  sleep 1
done
if ! kill -0 "$api_pid" 2>/dev/null; then wait "$api_pid"; fi
if ! kill -0 "$frontend_pid" 2>/dev/null; then wait "$frontend_pid"; fi
