#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
printf 'Platform: %s %s\n' "$(uname -s)" "$(uname -m)"
printf 'Python: '; "${OBS_PYTHON:-python3.12}" --version
printf 'Node: '; node --version
printf 'npm: '; npm --version
codex_cli="${OBS_CODEX:-codex}"
command -v "$codex_cli"
"$codex_cli" --version
"$codex_cli" login status || true
if "$codex_cli" debug trace-reduce --help >/dev/null 2>&1; then
  printf 'Rollout trace reducer: available\n'
else
  printf 'Rollout trace reducer: unavailable; JSONL fallback available\n'
fi
if [[ -x .venv/bin/python ]]; then
  PYTHONPATH=backend .venv/bin/python - <<'PY'
from observatory.config import Settings

settings = Settings()
print(f"Trace root: {settings.trace_root}")
print(f"Database: {settings.database}")
PY
fi
