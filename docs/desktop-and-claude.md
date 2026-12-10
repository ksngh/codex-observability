# Desktop and Claude Code verification

## Codex Desktop

The installed ChatGPT app reported 26.1120.50957. Its bundled executable
reported 0.171.0-alpha.13.2. Process metadata identified the running Desktop
and its bundled engine. The current task's thread ID resolved to a growing
canonical Codex session JSONL whose originator was Codex Desktop. The
dashboard followed that exact file without changing the app's state. A real
tool event emitted a new capture revision through the dashboard WebSocket
while the chat was still executing.

In a separate disposable stdio app-server process using the same installed
Desktop engine, a harmless test turn used existing ChatGPT auth and produced
a sealed schema v3 bundle with one inference and a captured wire request.
The same executable reduced that bundle. The System CLI and Desktop writer
hashes are distinct, and the collector checks the writer hash before replay.

Existing Desktop turns can be followed immediately via session JSONL.
Prepared and wire bytes were unavailable through that path. The GUI process
was kept running. The launch helper passes CODEX_ROLLOUT_TRACE_ROOT using
macOS open --env after a normal quit. Capturing a new GUI turn through that
helper and inheriting the variable through any already running app-server
remain to be verified on the installed app.
[Codex trace writer and reducer](https://github.com/openai/codex/blob/rust-v0.171.0/codex-rs/rollout-trace/README.md) · [Codex local environments](https://learn.chatgpt.com/docs/environments/local-environment)

## Claude Code

Two independent adapters consume the Claude Code local interactive transcript
and the CLI's print-mode SDK stream. The CLI stream launcher preserves
Claude's output and exit code. The dashboard watches the generated file.
Explicitly selected transcript files can also be watched across dashboard
restarts. By default, the dashboard does not scan the whole Claude history
directory.

The adapters merge repeated assistant blocks by message ID, join tool use and
results by tool-use ID, preserve documented SDK parent tool-use IDs and retry
events, and expose recorded content in a bounded masked response view.
Claude's total input includes uncached input, cache reads and cache writes.
A reported run aggregate takes precedence over the sum of observed responses.
Per-request raw payloads, private reasoning, token timing and missing turn
or tool timestamps remain unavailable. [Claude Code headless format](https://code.claude.com/docs/en/headless) · [Claude Code local sessions](https://code.claude.com/docs/en/how-claude-code-works) · [Claude usage counters](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)

A project-local test install used Claude Code 2.1.337 with a localhost-only
mock provider and an isolated settings directory. The same run produced two
distinct assistant response IDs, one linked tool-use/result pair and 40
input tokens in both its actual CLI stream and canonical transcript. No
Claude subscription or external model call was used.

The 2.1.337 transcript also exposed explicit assistant requestRef links and
version-specific request shape, blob and delta records. The adapter resolves
those references to reconstruct a logical context, applies recorded
cache-control paths, and recovers omitted assistant blobs only on an exact
canonical content digest match. Missing records are shown as gaps. Request
digests and references are not treated as independent wire body capture.
Trace data, credentials and the test install remain outside version control.
