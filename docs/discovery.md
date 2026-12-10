# Discovery

Verified December 10, 2026 in Asia/Seoul on macOS Apple Silicon. The launcher at
`/opt/homebrew/bin/codex` reported `codex-cli 0.171.0`. `codex login status`
reported ChatGPT authentication. No additional API key was configured for the
probe. The default sandbox prevented app-server startup and Codex state writes.
The local execution review permitted a disposable probe with Codex's own
`workspace-write` tool sandbox and `-a never`.

| Command | Result |
| --- | --- |
| `which codex` | `/opt/homebrew/bin/codex` |
| `codex --version` | `codex-cli 0.171.0` |
| `codex --help` | CLI includes exec, app-server, debug, and the global no-daemon switch |
| `codex debug --help` | General help omits the hidden reducer |
| `codex debug trace-reduce --help` | Accepted. Takes a bundle and optional `-o` |
| `codex login status` | Logged in using ChatGPT |

## Recording experiment

A disposable Git repository contained a two-line calculator with a failing
addition function and a unittest that expected `add(2, 3) == 5`. Codex
inspected the repository, read both files, edited the implementation, ran a
passing unittest, and sent a final response. `CODEX_ROLLOUT_TRACE_ROOT`
produced a manifest, growing JSONL and Zstandard shard. The recording
executable reduced the bundle before exit as an unclosed capture. That snapshot
already contained seven started attempts and six completed attempts. The
sealed capture added the final response and terminal events.

Observed after sealing:

| Evidence | Result |
| --- | --- |
| Session captures / Codex turns | 1 / 1 |
| Inference attempts / runtime tool dispatches | 7 / 16 |
| Tool breakdown | 6 model-visible code-mode exec calls, 9 shell operations, 1 patch |
| Model request | Outbound WebSocket messages, including `previous_response_id` |
| Prepared prompt | Separate structured core input, including `additional_tools` |
| Response | Output items, response ID and usage in a non-delta stream summary |
| Usage totals | 143,955 input, 134,784 cached input, 476 output, 45 reasoning output |
| Per-attempt latency | Interval from native inference start to completion |
| Per-turn time to first token | Present in native `turn_complete` protocol envelope when emitted |
| First two prepared contexts | 12 and 15 structural items after splitting explicitly classified message parts |
| Second continuation view | Partial because an ancestor precedes the captured trace |
| Compaction / child agents / retry | None in this baseline |

The first outbound message already referenced an upstream response outside the
bundle. The dashboard retained the reference and propagated the gap for
subsequent logical context reconstructions. A branch of the real code-mode
linkage used `model_visible_call_item_ids`: the probe's explicit
`tool_call_ids_started_by_response` arrays were empty. Matching reduced
conversation-item IDs connected those calls without relying on timing.
Similarly, `input_item_ids` was empty in the observed turn. Prepared
`user.*` content metadata identified the original prompt by turn and item ID.

The matching Session JSONL identified seven completed response IDs and 16 tool
observations with session-level cumulative usage. The `exec --json` export
identified ten tool execution items and reported turn usage. Its records lacked
inference boundaries and timestamps. The sources agree on the input-token total
for the probe.

## Additional probes

- The Launcher captured a second disposable calculator fix. The local
  WebSocket delivered open snapshots from 0 through 5 attempts and then a
  complete snapshot with 5 attempts and 10 tool dispatches. The unittest and
  the HTTP verification script passed.
- A read-only CLI run with multi_agent_v2 enabled yielded two threads and two
  turns. The graph preserved spawn, result delivery and close relationships.
  The spawn target was a conversation-item anchor, whose observed thread ID
  resolved to the child agent. The API retains original anchors for provenance.
- The same CLI's stdio app-server accepted a one-turn conversation followed by
  a manual compaction request. The trace contained one remote request, its
  request/response payloads, and one checkpoint with seven items on each
  side. Checkpoint membership changed even though the item count stayed equal.
- The installed ChatGPT Desktop bundle includes a separate CLI that reports
  0.171.0-alpha.13.2 and exposes trace-reduce help. The Desktop app itself
  was not used for capture. Its writer and daemon environment inheritance
  remain unverified. The Desktop-bundled CLI is a different build from the
  Homebrew recording executable. Native retry lineage also remains unverified.

## Release source review

- The tagged CLI defines the reducer and `-o` output. [CLI main](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/cli/src/main.rs)
- Core records pre-formatting context and request attempts. The API crate implements the WebSocket transport. [Core client](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/core/src/client.rs) · [WebSocket endpoint](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/codex-api/src/endpoint/responses_websocket.rs)
- The local writer and reducer establish versioned evidence and same-executable replay. [Rollout Trace](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/README.md)
- The persistent rollout recorder, exec JSONL types, app-server lifecycle and OTEL are separate sources. [Rollout recorder](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout/src/recorder.rs) · [Exec events](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/exec/src/exec_events.rs) · [App server](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/app-server/src/lib.rs) · [OTEL](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/otel/src/lib.rs)
