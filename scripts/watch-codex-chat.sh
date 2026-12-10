#!/usr/bin/env bash
set -euo pipefail
project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python="$project/.venv/bin/python"
[[ -x "$python" ]] || { echo 'Run make setup first.' >&2; exit 1; }
if [[ "$#" -gt 1 ]]; then
  echo 'Usage: watch-codex-chat.sh [thread-uuid]' >&2
  exit 2
fi
"$python" - "${1:-${CODEX_THREAD_ID:-}}" <<'PY'
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from uuid import UUID

try:
    thread_id = str(UUID(sys.argv[1]))
except ValueError:
    raise SystemExit("Run this in a Codex chat or supply its thread UUID.")

home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
paths = [path for path in (home / "sessions").rglob(f"rollout-*-{thread_id}.jsonl")
         if path.is_file() and not path.is_symlink()]
if len(paths) != 1:
    raise SystemExit("Expected exactly one local JSONL for this chat. Cloud or unsaved chats may lack a local file.")

request = urllib.request.Request("http://127.0.0.1:8765/api/watches",
    data=json.dumps({"path": str(paths[0]), "source_type": "session_jsonl"}).encode(),
    headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.load(response)
except urllib.error.HTTPError as error:
    raise SystemExit(f"The dashboard rejected the watch (HTTP {error.code}).")
except urllib.error.URLError:
    raise SystemExit("Start the local dashboard with make dev.")
if not result.get("watch"):
    errors = "; ".join(row["error"] for row in result["errors"])
    raise SystemExit(errors or "The dashboard did not register a watch.")
query = urllib.parse.urlencode({"session": "session_jsonl:" + thread_id})
print(f"Live watch ID: {result['watch']['id']}")
print(f"http://localhost:3000/#/sessions?{query}")
PY
