# Observability capability matrix

The first column describes evidence available with Codex CLI 0.171.0. Values
are per source and remain nullable when a specific record is missing or capped.
The verification column describes the disposable integration run.

| Capability | Rollout v3 | Session JSONL | CLI Events | Verification |
| --- | --- | --- | --- | --- |
| Session and turn IDs | DIRECTLY_OBSERVABLE | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | CLI turn ID may be absent |
| Individual inference attempts | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | JSONL can identify completed response IDs |
| Prepared prompt | DIRECTLY_OBSERVABLE | NOT_AVAILABLE | NOT_AVAILABLE | Separate core payload in all 7 attempts |
| Wire request body | DIRECTLY_OBSERVABLE | NOT_AVAILABLE | NOT_AVAILABLE | Outgoing WS message in all 7 attempts |
| Response output and usage | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | Rollout non-delta response summary |
| Wire streaming deltas | NOT_AVAILABLE | NOT_AVAILABLE | NOT_AVAILABLE | Individual deltas absent |
| Previous-response continuation | RECONSTRUCTABLE | NOT_AVAILABLE | NOT_AVAILABLE | First ancestor absent and marked |
| Roles and tool definitions | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Prepared message roles and additional tools |
| AGENTS.md and skill attribution | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Metadata preferred, heuristics labeled |
| Tool invocations and results | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | Exact item/call IDs and code-cell nesting |
| Tool result reused as context | DIRECTLY_OBSERVABLE | NOT_AVAILABLE | NOT_AVAILABLE | Reduced result ID appears in later input |
| Parallel execution groups | RECONSTRUCTABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Interval overlap among linked siblings |
| Inference wall-clock latency | DIRECTLY_OBSERVABLE | NOT_AVAILABLE | NOT_AVAILABLE | Native inference start and end |
| First-token time | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Turn scope if emitted. Per-inference absent |
| Token usage per inference | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Completed response use in both v3 sources |
| Aggregate tokens | DIRECTLY_OBSERVABLE | DIRECTLY_OBSERVABLE | DIRECTLY_OBSERVABLE | Scopes exposed and aggregated once |
| Installed compaction checkpoint | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Real CLI app-server request and checkpoint |
| Subagent parent/thread relationship | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | Real multi_agent_v2 spawn, result, close and parent edges |
| Retry correlation | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | NOT_AVAILABLE | Fixture-verified possible retry. Ambiguous parent stays null |
| Live CLI capture | DIRECTLY_OBSERVABLE | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | Rollout flush and open reduction observed |
| Desktop live capture | PARTIALLY_OBSERVABLE | PARTIALLY_OBSERVABLE | NOT_AVAILABLE | Current desktop JSONL live. Full trace verified with the bundled engine in an isolated process |
| OpenTelemetry ingestion | NOT_AVAILABLE | NOT_AVAILABLE | NOT_AVAILABLE | Optional source outside current implementation |
| Private server context/reasoning | NOT_AVAILABLE | NOT_AVAILABLE | NOT_AVAILABLE | Dashboard scopes evidence to the client |
