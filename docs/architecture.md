# Architecture

~~~mermaid
flowchart LR
    CLI["Codex CLI"] --> B["Trace bundle"]
    CLI --> J["Session / exec JSONL"]
    B --> W["Watchdog + incremental reader"]
    J --> W
    W --> R["Same-binary Codex reducer"]
    R --> A["Rollout v3 adapter"]
    W --> F["JSONL fallback adapter"]
    A --> C["Correlation and context snapshots"]
    F --> C
    C --> S["SQLite projections"]
    S --> API["FastAPI REST + WebSocket"]
    API --> UI["React observability dashboard"]
    B -. "On-demand payload reads" .-> API
~~~

The observer coalesces filesystem changes. A short periodic scan recovers
from missed filesystem notifications. A device/inode check, offset and
tail signature handle rotations and truncation. A partial final line stays
pending until its newline arrives. Each raw sequence is retained once.
Fallback dedupes equivalent records after JSON parsing. The default watcher
observes only the project trace root.

The collector uses Codex for semantic reduction. Recording takes place in a
separate native CLI process. The collector reduces changed bundle snapshots
off the Codex hot path and checks manifest and state versions. The launcher's
writer fingerprint detects cross-binary replay after a CLI update. A
pre-reduced state can be imported with the original manifest and payloads.

Correlation follows reduced IDs. Code-cell membership and model-visible item
IDs account for nested runtime tools. Continuation edges use same-thread
response IDs. A possible retry requires a failed attempt with no response ID
and matching prepared context, model and continuation. Overlap groups use timed
sibling intervals and carry reconstruction provenance.

SQLite writes each capture's summary and entities together in one transaction.
Event snapshots are idempotent. Dashboard deletion tombstones the capture.
WebSocket messages identify changed captures and prompt the client to refetch.
Historical mode pauses subscription-driven refresh in the browser.

The browser reads masked JSON with local Monaco workers. React Flow renders
execution relations, a waterfall uses recorded intervals, and Recharts
renders analytics. Context charts use serialized item bytes alongside
separately measured native token usage. Fixtures have their own Demo view.

Shared UI controls use local React primitives styled with Tailwind and CSS.
The project does not require a separate shadcn CLI or component registry.
