# Codex trace schema

## Rollout v3 (Codex CLI 0.171.0)

```text
trace-<writer-generated-name>/
  manifest.json
  trace.jsonl
  payloads/000001.zst
  [state.json]
```

The manifest contains `schema_version`, `trace_id`, `rollout_id`,
`root_thread_id`, `started_at_unix_ms`, `raw_event_log`, and `payloads_dir`.
The raw envelope uses `schema_version`, `seq`, `wall_time_unix_ms`,
`rollout_id`, `thread_id`, `codex_turn_id`, and a tagged `payload`.
The presence of `recording_completed` marks sealing. The dashboard delegates
semantic replay to the recording executable and consumes schema v3 reduced
state. Reductions normally use a private temporary output directory. [Manifest](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/src/bundle.rs) · [Raw events](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/src/raw_event.rs)

`raw_payload_id` and `shard` resolve each retained body. Zstandard records
contain little-endian u16 ID length, u64 body length, UTF-8 ID and body bytes.
Composite bodies interleave a JSON array of string fragments with ordered
child references from `parts`. References can describe truncated or omitted
captures. Missing descendants occupy explicit slots. Direct exports require
complete bytes. An active shard can contain readable full records before the
frame footer appears. [Shard reader](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/src/shard.rs) · [Payload reference](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/src/payload.rs)

| Reduced record | Correlation |
| --- | --- |
| `threads` | Thread IDs, agent origin and parent |
| `codex_turns` | Activation ID and owning thread |
| `inference_calls` | Request/response item lists, attempt ID, transport refs and usage |
| `conversation_items` | Stable reduced ID, Responses item ID, producing object, role, channel and call ID |
| `tool_calls` | Model-visible call/output IDs, execution and runtime invocations |
| `code_cells` | Model-visible dispatch, runtime-only descendants and model-visible output items |
| `terminal_operations` | Tool ID, runtime process result and caller-visible observations |
| `compactions` | Before/replacement item IDs and linked request attempts |
| `interaction_edges` | Typed explicit agent flow anchors |

For streaming inference the observed response JSON includes
`response_id`, `upstream_request_id`, `output_items`, and `token_usage`.
Raw stream deltas and per-inference first-token times were unavailable.
`inference_calls.usage` applies to that inference's completed response.
Input token totals already include cached input. [Reduced trace model](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/src/model/mod.rs) · [Runtime model](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/src/model/runtime.rs)

## Fallback envelopes

Session JSONL stores `timestamp`, `type`, and `payload`. Recognized entries
include `session_meta`, `turn_context`, `response_item`, `event_msg`, and
`compacted`. A `token_usage_record` can contain `response_id`, per-response
`usage`, `turn_token_usage`, and `thread_token_usage`. The adapter dedupes
by response ID and uses the latest cumulative identity-consistent snapshot
for aggregate usage. Legacy `token_count` keeps the latest cumulative totals.

CLI exec JSONL uses top-level discriminated types such as `thread.started`,
`turn.started`, `turn.completed`, and `item.completed`. Item lifecycle uses
item IDs. Turn usage is summed once per completed observed turn. This source
can omit the user prompt, wall-clock times and individual inference calls.
[Protocol schema](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/protocol/src/protocol.rs#L2424) · [Exec events schema](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/exec/src/exec_events.rs)
