# Security and privacy

- Vite binds to loopback port 3000 and FastAPI to loopback port 8765. Host and
  origin checks restrict browser access. WebSocket notices carry capture IDs.
- The dashboard uses local workers, assets, storage and transport. The launcher
  uses the existing Codex CLI session. Codex itself continues to use its
  configured provider and normal authentication.
- SQLite stores masked metadata and bounded previews. Original request/response
  payloads are read from their original locations. The inspector requires an
  explicit action to reveal or export unmasked content. Exact exports require
  complete recorded bytes. HTTP responses disable caching.
- Pattern masking covers common credential names, keys, bearer strings, URL
  credentials and private keys. Company-specific secrets, source, prompts or
  other sensitive output may still be visible.
- Imports are limited to configured source roots and canonical Codex session
  directories. The collector rejects symlink escapes, unsupported versions
  and nonstandard bundle layouts. Payload decoding has record and shard limits.
- Session removal deletes its SQLite projection and inserts a tombstone. The
  original Codex files, exported copies and experiment definitions remain on
  disk independently. Local backups and SQLite page handling govern remnants.
- Dashboard access assumes a trusted local OS account and approved source
  roots. Protect local directories and exports with filesystem permissions.

The disposable probe used generated source and tests. Its trace and database
live under ignored .local paths. The project does not read authentication
files, copy OAuth tokens or modify the user's Codex config.

Live-file registration is limited to explicitly selected JSONL files inside
allowlisted roots. A watch persists until removed in the UI, removed through
the API, or deleted with its dashboard capture. The Claude launcher writes
stdout only under its private trace root. The Desktop launch helper sets a
one-launch environment variable through macOS LaunchServices. It leaves the
running app and its settings alone. Keep traces, dependency installs, databases,
local verification scripts and real session IDs out of Git.
