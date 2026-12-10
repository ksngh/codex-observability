#!/usr/bin/env bash
set -euo pipefail
umask 077
project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python="$project/.venv/bin/python"
[[ -x "$python" ]] || { echo 'Run make setup first.' >&2; exit 1; }
export PYTHONPATH="$project/backend${PYTHONPATH:+:$PYTHONPATH}"
app="$("$python" -c 'from observatory.config import Settings; print(Settings().desktop_app)')"
engine="$("$python" -c 'from observatory.config import Settings; print(Settings().desktop_binary)')"
[[ -x "$engine" ]] || { echo "Desktop engine missing: $engine" >&2; exit 1; }
case "${1:---check}" in
  --check)
    /usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$app/Contents/Info.plist"
    "$engine" --version
    "$engine" debug trace-reduce --help >/dev/null
    open_help="$(/usr/bin/open -h 2>&1 || true)"
    if [[ "$open_help" == *--env* ]]; then
      printf '%s\n' 'LaunchServices supports passing a launch-scoped environment.'
    fi
    printf '%s\n' 'Use watch-codex-chat.sh for an already-running local chat.'
    ;;
  --launch)
    if /usr/sbin/lsof -t "$app/Contents/MacOS/ChatGPT" >/dev/null 2>&1 ||
       /usr/bin/pgrep -f "^$app/Contents/MacOS/ChatGPT( |$)" >/dev/null 2>&1; then
      echo 'ChatGPT is running. Quit it normally when all active work is finished, then retry.' >&2
      exit 1
    fi
    "$engine" debug trace-reduce --help >/dev/null
    root="$("$python" - <<'PY'
from observatory.collector import reducer_fingerprint
from observatory.config import Settings

settings = Settings()
root = settings.trace_root / f"writer-{reducer_fingerprint(str(settings.desktop_binary))}"
root.mkdir(mode=0o700, parents=True, exist_ok=True)
print(root)
PY
)"
    /usr/bin/open -a "$app" --env "CODEX_ROLLOUT_TRACE_ROOT=$root"
    printf 'Desktop launch requested with trace root %s\n' "$root"
    printf '%s\n' 'Verify a bundle appears after the next local turn. Capture may cover other local chats opened by this engine.'
    ;;
  *)
    echo 'Usage: desktop-observe.sh [--check|--launch]' >&2
    exit 2
    ;;
esac
