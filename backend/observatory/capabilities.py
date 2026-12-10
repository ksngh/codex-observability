from .payloads import DIRECT, PARTIAL, RECONSTRUCTED, UNAVAILABLE

CAPABILITIES = [
    ("inference", "Inference attempts", DIRECT, "Rollout v3 records each upstream inference ID and execution interval."),
    ("prepared", "Prepared prompt", DIRECT, "Core symbols and payload references capture prompt inputs before transport formatting."),
    ("wire", "Wire request", DIRECT, "Rollout payload captures the outbound body or WebSocket message when retained."),
    ("response", "Response and usage", PARTIAL, "Rollout captures output items and usage. The recorded streaming response summary omits deltas."),
    ("reconstructed", "Continuation context", RECONSTRUCTED, "Follows captured previous_response_id links in the same thread and marks missing ancestors."),
    ("instructions", "Instructions and schemas", PARTIAL, "Roles and schemas are captured. Attribution to individual AGENTS.md or skill sources may depend on heuristics."),
    ("tools", "Tools and execution", DIRECT, "Reduced IDs connect model and nested tool dispatch, captured results and subsequent request items."),
    ("parallel", "Parallel execution groups", RECONSTRUCTED, "Sibling overlap uses captured execution intervals."),
    ("compaction", "Compaction", DIRECT, "A CLI app-server probe verified a remote attempt, its payloads, and an installed checkpoint."),
    ("agents", "Subagents", DIRECT, "A multi_agent_v2 CLI probe verified spawn, result, close, and explicit parent relationships."),
    ("retry", "Retry correlation", PARTIAL, "Native attempts retain status. Identical-context continuations after failed attempts can receive a possible-retry edge."),
    ("ttft", "Time to first token", UNAVAILABLE, "The reduced streaming summary lacks first-token timestamps."),
    ("fallback", "JSONL fallback", PARTIAL, "Session transcripts may carry identified completed responses and usage. Raw request and most model timing are absent."),
    ("desktop", "Desktop live chat", PARTIAL, "Existing local chats can be watched through their session JSONL. The Desktop-bundled engine emitted a full rollout under a fresh app-server process."),
    ("claude", "Claude Code", PARTIAL, "Import local transcripts or watch the SDK event stream. Response IDs, exposed content, tools and usage appear when recorded. Wire requests are unavailable."),
    ("otel", "OpenTelemetry", UNAVAILABLE, "This build uses local trace or JSONL ingestion."),
    ("reasoning", "Private model reasoning", UNAVAILABLE, "Only response items or summaries exposed to the client can appear."),
]


def capability_list():
    return {"items": [{"id": id_, "label": label, "status": status, "detail": detail}
                      for id_, label, status, detail in CAPABILITIES]}
