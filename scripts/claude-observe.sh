#!/usr/bin/env bash
set -euo pipefail
umask 077
project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python="$project/.venv/bin/python"
[[ -x "$python" ]] || { echo 'Run make setup first.' >&2; exit 1; }
export PYTHONPATH="$project/backend${PYTHONPATH:+:$PYTHONPATH}"
bin="$("$python" -c 'import os; from observatory.config import Settings; print(os.getenv("OBS_CLAUDE", "claude"))')"
command -v "$bin" >/dev/null || { echo 'Install Claude Code and sign in first.' >&2; exit 1; }
if [[ "${1:-}" == --interactive ]]; then
  shift
  exec "$bin" "$@"
fi
root="$("$python" - <<'PY'
from observatory.config import Settings

root = Settings().claude_stream_root
root.mkdir(parents=True, exist_ok=True, mode=0o700)
print(root)
PY
)"
temp="$(mktemp "$root/claude.XXXXXX")"
file="$temp.jsonl"
mv "$temp" "$file"
printf 'Claude stream: %s\n' "$file" >&2
"$bin" -p --verbose --output-format stream-json --include-partial-messages "$@" | tee "$file"
