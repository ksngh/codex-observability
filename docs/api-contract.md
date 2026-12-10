# API contract

All IDs are opaque strings and may contain colons. An interval record exposes
`started_at` and `completed_at` as Unix milliseconds, with nullable
`duration_ms`, `status`, and `sequence_number`. All routes begin with /api.
Collection responses have `items` and `total`. GET /sessions and the
analytics endpoints accept `project`, `model`, `session_id`, `start` and
`end` (Unix ms). Lists support limit and offset.

- /sessions returns records with id, native_id, project, model, source_type,
  status, started_at, completed_at, duration_ms, turn_count, inference_count,
  tool_count and usage (input_tokens, cached_input_tokens, output_tokens,
  reasoning_tokens). /sessions/{id} returns this record plus agents.
  DELETE /sessions/{id} forgets the dashboard record. /sessions/{id}/turns
  returns records with id, native_id, session_id, agent_id, interval fields,
  prompt, final_response, source_type.
- /turns/{id} returns a turn. /turns/{id}/inferences returns interval records
  with id, native_id, agent_id, turn_id, session_id, source_type, observation_status,
  model, provider, usage, previous_response_id, ttft_ms, retry_of, kind.
- /turns/{id}/timeline returns items with id, kind (prompt, inference, tool,
  tool_result, final, compaction, compaction_request, agent), label, interval
  fields, and details. /turns/{id}/graph returns {nodes: same items, edges:
  [{source,target,kind,provenance,confidence}]}.
- /inferences/{id} returns an inference. /prepared-prompt, /request and
  /response return {status, source_type, data, reason, bytes, truncated_preview}.
  status uses the capability enum. ?raw=true explicitly reveals original data.
  ?raw=true&download=true sends an attachment. Preview data can be bounded.
  /context returns {status, view, items:[{id,category,value,bytes,provenance}],
  gaps:[]}. ?view=prepared|wire|reconstructed defaults to prepared.
  /context-diff returns {previous_inference_id, status, items:
  [{id,category,change,before,after}], gaps:[]}.
  /tools returns paginated interval records with id, native_id, name, kind,
  inference_id, call_id, arguments, result, exit_code, output_bytes,
  parallel_group, provenance, context_inference_ids.
- /capabilities returns {items:[{id,label,status,detail}]}.
- POST /import accepts {path:string, source_type?:string}. Path must fall within
  a configured source root. Returns {imported, unchanged, errors}.
- WS /events sends {type:"updated",session_id,source_type} and heartbeat notices.
- Analytics endpoints and experiments are detailed in their implementation.
- GET /health returns {status:"ok", ...}. Source types are
  rollout_trace, session_jsonl, cli_events, demo. Demo sessions are excluded
  unless requested through ?demo=true. Statuses are DIRECTLY_OBSERVABLE,
  RECONSTRUCTABLE, PARTIALLY_OBSERVABLE and NOT_AVAILABLE.

## Backend integration

Storage receives one normalized document per capture with top-level keys
`session`, `agents`, `turns`, `inferences`, `tools`, `compactions`,
`edges`, and optional `events`. The top-level arrays hold records. Edges
carry source, target, kind, provenance, confidence. All rows belong to the
capture keyed by session.id. Adapters emit no raw secrets in metadata beyond
evidence fields, which are masked at storage. Inferences may have internal
metadata `_payloads`, a map from prepared-prompt/request/response to source
payload refs. The original bundle path is stored separately by the collector.
Storage interface in observatory.storage: `Store(engine)`;
`store.list_sessions(filters: dict) -> list[dict]`;
`store.documents(filters: dict) -> list[dict]`;
`store.document(session_id) -> dict|None`;
`store.engine` is a SQLAlchemy engine. Context functions in
observatory.context: `context_snapshot(document, inference_id, view="prepared")`.

## Analytics and experiments

- `GET /analytics/overview` returns total_sessions, total_turns,
  total_inferences, avg_inferences_per_turn, total_tool_calls, usage,
  avg_turn_duration_ms, avg_inference_latency_ms, tool_failure_rate,
  compaction_count, compaction_request_count, total_duration_ms, and
  tool_failure_count. The
  inference_count_status, usage_observation_status, and coverage fields qualify
  counts and sums. Unknown durations, failure rates and token values are null.
  Rates are fractions from 0 to 1.
- `GET /analytics/tokens` returns items with session_id, model, started_at,
  usage, usage_scope, observation_status and inferences_with_input_tokens.
  The collector records a cumulative snapshot once per session or supplies
  per-inference usage. This endpoint never adds those two sources together.
- `GET /analytics/tools` returns groups with name, kind, category, count,
  avg_duration_ms, failure_rate, failure_count, observed_outcome_count,
  avg_output_bytes, context_inclusion_count, cell_context_inclusion_count,
  and repeated_argument_groups.
  Each repeated group has arguments, count and match (`exact` or
  `normalized`, where normalizing folds whitespace and standalone numbers).
  The API works with stored masked previews, so an exact match refers to the
  available representation. Failure rates use known execution outcomes.
- `GET /analytics/context` returns items with session_id, turn_id,
  inference_id, sequence_number, started_at, usage, category_bytes,
  compaction_count, compaction_ids, observation_status, and context_view.
  The categories are Instructions, Conversation History, Tool Schemas,
  Tool Results, Skills and Other Context. Category measurements are
  observed context bytes. Actual token counters remain in usage.
- `POST /experiments` records an experiment definition with name, optional
  description, session_ids, and optional evaluation with a status of
  passed, failed or pending, plus notes. External evaluation defaults to
  pending. `GET /experiments` paginates and accepts `demo=true` to return
  experiments on demo sessions. A definition uses either demo or real
  sessions. `GET /experiments/{id}` retrieves
  a definition with created_at, metrics, and missing_session_ids. Metrics
  derive from current session records and add context_growth_bytes to the
  overview metrics. `DELETE /experiments/{id}` removes the experiment record.

## Additional routes

- GET /sessions/{id}/events returns rollout event-envelope metadata ordered by sequence.
- GET /compaction-requests/{id}/request and /response use the inference payload
  envelope and explicit raw/export controls. Installed checkpoints are timeline
  entries with before and after conversation membership.
- Turn records can include ttft_ms from the turn_complete event. Inference
  records keep ttft_ms null when timestamped deltas are absent.
- Overview and experiment metrics include total_model_requests and
  avg_model_requests_per_turn. Model-request counts include observed
  compaction calls. Total_inferences remains the ordinary inference count.

## Live file subscriptions and Claude Code

- POST /watches accepts the same body as import for one supported JSONL file.
  Its response includes the watch identifier. GET /watches lists registrations
  and DELETE /watches/{watch_id} stops one while keeping imported history.
- Supported additional source types are claude_transcript and claude_stream.
  A Claude assistant message ID represents an observed response, which may
  arrive as multiple records. A matching tool-use ID establishes tool links.
- The response endpoint can return a masked Claude client projection with
  capture_kind client_response and original_available false. Prepared prompts,
  wire requests and unavailable timing fields retain their normal missing-data
  behavior.
