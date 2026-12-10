# Tasks

| Phase | Status | Verified work |
| --- | --- | --- |
| 0 · Discovery | Complete | Installed CLI, tagged source, ChatGPT login, v3 trace layout, reducer, streaming summary and live flush |
| 1 · Collection and adapters | Complete | Watchdog, incremental JSONL, rotation, dedup, v3 Zstandard payloads, Session JSONL and CLI event fallback |
| 2 · Correlation and context | Complete | Reduced IDs, code cells, tool output links, continuation gaps, structural diff, parallel intervals, compaction and subagent edges |
| 3 · Storage and API | Complete | SQLite projection, local REST endpoints, filters, pagination, import validation, deletion and tombstones |
| 4 · Session and Turn UI | Complete | Session list, breadcrumb, execution graph, waterfall and resizable inspector |
| 5 · Inference UI | Complete | Masked and explicit raw retrieval, Monaco, context views, structural diff, metrics and tools |
| MVP evidence | Complete | Disposable real calculator task. Passing unittest and import/API/browser verification |
| 6 · Live streaming | Complete | Open bundle watched in a second real run. WebSocket emitted updates through complete state |
| 7 · Analytics | Complete | Overview, scoped usage, context bytes and token charts, compaction markers, tool outcomes and repeated arguments |
| 8 · Experiments | Complete | Capture comparison and persisted external evaluation |
| 9 · Verification and docs | Complete | Collector, correlation, context, fallback, API and metrics regressions. Production frontend build and local browser checks |

## Limits

- Verified CLI writer is 0.171.0 with trace schema v3. Desktop recording and
  other writer versions need separate verification.
- Actual retry lineage, stream deltas and per-inference first-token times
  were unavailable. The possible-retry link has explicit inferred provenance.
- Optional OpenTelemetry ingestion is outside the current adapters.
- The baseline and Launcher calculator runs passed. Separate real probes
  verified a compaction request/checkpoint and subagent spawn/result/close.

## Desktop and Claude Code follow-up

- [x] Identify the active Desktop chat's canonical rollout file and observe a live update.
- [x] Verify a schema v3 native request using the installed Desktop-bundled engine.
- [x] Add persistent local file watches, client labels, and a launch-scoped Desktop helper.
- [x] Add Claude Code transcript and stream collectors with provider-aware usage.
- [x] Verify adapter, API and watch behavior with isolated tests.
- [ ] Verify full Rollout from a new GUI turn after restarting the Desktop app.
