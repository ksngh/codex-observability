#!/usr/bin/env bash
set -euo pipefail
umask 077
project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$project/.local"
probe="$(mktemp -d "$project/.local/probe.XXXXXX")"
export OBS_TRACE_ROOT="${OBS_TRACE_ROOT:-$probe/traces}"
mkdir "$probe/repo"
cd "$probe/repo"
git init -q
cat > calculator.py <<'PY'
def add(a, b):
    return a - b
PY
cat > test_calculator.py <<'PY'
import unittest

from calculator import add


class CalculatorTest(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)
PY
"$project/scripts/codex-observe.sh" -a never exec --sandbox workspace-write --json \
  -c 'web_search="disabled"' -c 'otel.exporter="none"' -c 'otel.trace_exporter="none"' \
  'This is a disposable integration-test repository. Inspect its file structure and read both Python files. Fix add(), run python3 -m unittest, then report the result. Use only files in this repository. Do not use network commands, web search, or connectors.' \
  </dev/null > "$probe/exec.jsonl"
python3.12 -m unittest
thread_id="$(python3.12 - "$probe/exec.jsonl" <<'PY'
import json
import sys

with open(sys.argv[1]) as stream:
    for line in stream:
        event = json.loads(line)
        if event.get("type") == "thread.started":
            print(event["thread_id"])
            break
PY
)"
bundle="$(find "$OBS_TRACE_ROOT" -type d -name "trace-*-$thread_id" -print -quit)"
if [[ -z "$bundle" ]]; then
  echo 'The Codex invocation did not produce a rollout bundle.' >&2
  exit 1
fi
cd "$project"
printf 'Bundle: %s\n' "$bundle"
make verify-trace BUNDLE="$bundle"
