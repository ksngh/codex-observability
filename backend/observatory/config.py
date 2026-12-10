import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT / ".env")
CLAUDE_SOURCES = {"claude_transcript", "claude_stream"}
JSONL_SOURCES = {"session_jsonl", "cli_events", *CLAUDE_SOURCES}


def paths(value):
    return tuple(Path(part).expanduser().resolve() for part in value.split(os.pathsep) if part)


@dataclass(frozen=True)
class Settings:
    trace_root: Path = field(default_factory=lambda: Path(
        os.getenv("OBS_TRACE_ROOT", str(PROJECT / ".local/traces"))).expanduser().resolve())
    database: Path = field(default_factory=lambda: Path(
        os.getenv("OBS_DATABASE", str(PROJECT / ".local/dashboard.sqlite3"))).expanduser().resolve())
    fallback_roots: tuple = field(default_factory=lambda: paths(os.getenv("OBS_WATCH_FALLBACK", "")))
    import_roots: tuple = field(default_factory=lambda: paths(os.getenv("OBS_IMPORT_ROOTS", "")))
    reducer: str = field(default_factory=lambda: os.getenv("OBS_CODEX", "codex"))
    desktop_app: Path = field(default_factory=lambda: Path(
        os.getenv("OBS_DESKTOP_APP", "/Applications/ChatGPT.app")).expanduser())
    origins: tuple = ("http://localhost:3000", "http://127.0.0.1:3000",
                      "http://localhost:8765", "http://127.0.0.1:8765")

    @property
    def desktop_binary(self):
        return self.desktop_app / "Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"

    @property
    def claude_stream_root(self):
        return self.trace_root / "claude-streams"

    @property
    def allowed_roots(self):
        codex_home = Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
        claude_home = Path(os.getenv("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))).expanduser()
        return (self.trace_root, PROJECT / ".local", *(codex_home / name for name in
                ("sessions", "archived_sessions")), claude_home / "projects",
                *self.fallback_roots, *self.import_roots)
