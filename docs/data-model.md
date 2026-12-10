# Data model

SQLite stores captures, entities, forgotten_captures, and experiments. A
capture is a diagnostic artifact scoped to a root Codex thread. The summary
stores identity, source, project, model, interval, counts, aggregate usage
and capture status. One thread can have multiple capture artifacts. A fallback
observation for the same native session ID is suppressed in the default listing
when stronger rollout evidence exists. Explicit session selection can still
address fallback records.

Rows in entities use a capture ID, entity ID, kind and JSON projection.

| Entity | Contents |
| --- | --- |
| Turn | Native activation, agent, prompt evidence, final message, interval, optional turn first-token time |
| Agent | Native thread, origin, parent ID and lifecycle |
| Inference | Attempt ID, model, provider, iteration, interval, response reference, nullable usage and payload references |
| Tool call and execution | Dispatch ID, call ID, requester, arguments, output preview, exit code, interval and links to later inputs |
| Context snapshot | Ordered items with stable IDs, category, byte length, content fingerprint, masked preview and provenance |
| Context diff | Computed on demand from successive same-agent snapshots |
| Compaction | Checkpoint marker, upstream request links and before/replacement items |
| Trace event | Source sequence, type, timestamp, agent and turn when recorded |
| Experiment | Name, configuration notes, selected capture IDs and external evaluation values |

Usage scope records whether token totals come from per-call evidence,
cumulative session snapshots or summed turn usage. Cached input is a subset
of input. Null timing indicates missing evidence. Runtime terminal results
and model-visible inputs have their own IDs. Nested tool output can appear
through an enclosing code-cell result. Its provenance is distinct from
direct input inclusion.

SQLite stores bounded masked semantic projections and payload pointers.
Complete request and response data is decoded from the source when opened.
Wire capture status, stream summary status, prepared context availability and
logical reconstruction completeness are independent.
