#!/usr/bin/env bash
set -euo pipefail
umask 077
project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python="$project/.venv/bin/python"
if [[ ! -x "$python" ]]; then
  echo 'Run make setup before using the trace launcher.' >&2
  exit 1
fi
export PYTHONPATH="$project/backend${PYTHONPATH:+:$PYTHONPATH}"
settings="$("$python" - <<'PY'
from observatory.collector import reducer_fingerprint
from observatory.config import Settings

settings = Settings()
root = settings.trace_root / f"writer-{reducer_fingerprint(settings.reducer)}"
root.mkdir(mode=0o700, parents=True, exist_ok=True)
print(settings.reducer)
print(root)
PY
)"
codex_cli="${settings%%$'\n'*}"
export CODEX_ROLLOUT_TRACE_ROOT="${settings#*$'\n'}"
if ! "$codex_cli" debug trace-reduce --help >/dev/null 2>&1; then
  echo 'This Codex CLI has no trace reducer. Record codex exec --json for fallback import.' >&2
  exec "$codex_cli" "$@"
fi
printf 'Rollout trace root: %s\n' "$CODEX_ROLLOUT_TRACE_ROOT" >&2
for option in "$@"; do
  case "$option" in
    --no-daemon|--remote|--remote=*) exec "$codex_cli" "$@" ;;
  esac
done
exec "$codex_cli" --no-daemon "$@"
