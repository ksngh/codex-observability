"""Tail stable JSONL records and reduce bundle snapshots outside the Codex loop."""
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from .config import JSONL_SOURCES, PROJECT, Settings
from .payloads import PayloadError, regular_child
from .rollout import normalize

LOGGER = logging.getLogger(__name__)
MAX_LINE = 64 * 1024 * 1024
MAX_STATE = 256 * 1024 * 1024
POLL_SECONDS = 2


class JsonlCursor:
    def __init__(self):
        self.identity = None
        self.offset = 0
        self.tail = b""
        self.discarding = False
        self.rotated = False
        self.invalid = 0

    def read(self, path: Path):
        rows = []
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            identity = (stat.st_dev, stat.st_ino)
            stream.seek(max(0, self.offset - len(self.tail)))
            self.rotated = (self.identity != identity or stat.st_size < self.offset
                            or stream.read(len(self.tail)) != self.tail)
            if self.rotated:
                self.identity = identity
                self.offset = self.invalid = 0
                self.discarding = False
            stream.seek(self.offset)
            while chunk := stream.readline(MAX_LINE + 1):
                if len(chunk) <= MAX_LINE and not chunk.endswith(b"\n") and not self.discarding:
                    break
                if len(chunk) > MAX_LINE:
                    self.invalid += not self.discarding
                    self.discarding = not chunk.endswith(b"\n")
                elif self.discarding:
                    self.discarding = not chunk.endswith(b"\n")
                elif chunk.strip():
                    try:
                        row = json.loads(chunk)
                        if isinstance(row, dict):
                            rows.append(row)
                        else:
                            self.invalid += 1
                    except (ValueError, RecursionError):
                        self.invalid += 1
                self.offset += len(chunk)
            stream.seek(max(0, self.offset - 128))
            self.tail = stream.read(min(128, self.offset))
        return rows


@dataclass
class Log:
    cursor: JsonlCursor
    rows: dict

    def update(self, path, raw):
        batch = self.cursor.read(path)
        if self.cursor.rotated:
            self.rows.clear()
        for row in batch:
            if raw:
                if (row.get("schema_version") != 3 or type(row.get("seq")) is not int
                        or not isinstance(row.get("payload"), dict) or not isinstance(row["payload"].get("type"), str)):
                    raise ValueError("Unsupported rollout trace event schema. Expected v3.")
                # The reducer consumes full rows directly. Retain just event
                # identity/timing, plus the one reference needed for project metadata.
                if row["payload"]["type"] not in {"thread_started", "protocol_event_observed"}:
                    row["payload"] = {"type": row["payload"]["type"]}
                key = row["seq"]
            else:
                key = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest()
            self.rows.setdefault(key, row)
        return sorted(self.rows.values(), key=lambda row: row["seq"]) if raw else list(self.rows.values())


def validate_candidate(path, settings):
    if path.is_symlink():
        raise ValueError("Symbolic links are excluded from imports.")
    resolved = path.expanduser().resolve(strict=True)
    if not any(resolved.is_relative_to(root.resolve()) for root in settings.allowed_roots):
        raise ValueError("Path is outside the configured import roots.")
    return resolved


def reducer_binary(executable):
    found = shutil.which(executable)
    if not found:
        raise ValueError("Codex CLI is unavailable.")
    path = Path(found).resolve()
    if path.suffix == ".js":  # npm installation on Apple Silicon
        base = path.parent.parent
        vendor = Path("vendor/aarch64-apple-darwin/bin/codex")
        candidates = [base / "node_modules/@openai/codex-darwin-arm64" / vendor, base / vendor]
        path = next((candidate for candidate in candidates if candidate.is_file()), path)
    return path


def reducer_fingerprint(executable):
    binary = reducer_binary(executable)
    with binary.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_file(path, maximum):
    if path.stat().st_size > maximum:
        raise ValueError("Source JSON exceeds the dashboard import limit.")
    return json.loads(path.read_bytes())


def reduce_bundle(bundle, executable, fingerprint):
    manifest = regular_child(bundle, "manifest.json")
    data = json_file(manifest, 64 * 1024)
    if data.get("schema_version") != 3:
        raise ValueError("Unsupported rollout bundle schema. Expected v3.")
    if data.get("raw_event_log") != "trace.jsonl" or data.get("payloads_dir") != "payloads":
        raise ValueError("Unexpected rollout bundle layout.")
    regular_child(bundle, "trace.jsonl")
    payloads = bundle / "payloads"
    if payloads.is_symlink() or (payloads.exists() and not payloads.is_dir()):
        raise ValueError("Invalid payload directory.")
    if payloads.exists() and any(path.is_symlink() for path in payloads.iterdir()):
        raise ValueError("Symbolic links are excluded from bundles.")
    marker = bundle.parent.name.removeprefix("writer-") if bundle.parent.name.startswith("writer-") else None
    reduced = bundle / "state.json"
    if marker and marker != fingerprint:
        if not reduced.is_file():
            raise ValueError("Recording executable differs. Supply state.json from the original writer.")
    if reduced.exists() or reduced.is_symlink():
        state = json_file(regular_child(bundle, "state.json"), MAX_STATE)
    else:
        # This temp file keeps the input bundle read-only even when reducing a live capture.
        with tempfile.TemporaryDirectory(prefix="codex-observe-") as temp:
            output = Path(temp) / "state.json"
            result = subprocess.run([executable, "debug", "trace-reduce", str(bundle), "-o", str(output)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    stdin=subprocess.DEVNULL, timeout=45, check=False)
            if result.returncode:
                raise ValueError("Codex could not reduce the bundle. Check writer version and capture integrity.")
            state = json_file(output, MAX_STATE)
    if any(state.get(key) != data.get(key) for key in ("trace_id", "root_thread_id", "rollout_id")):
        raise ValueError("Reduced state identity does not match its manifest.")
    return state


class Signal(FileSystemEventHandler):
    def __init__(self, wake):
        self.wake = wake

    def on_any_event(self, event):
        if event.event_type in {"created", "modified", "moved", "deleted"}:
            self.wake.set()


class Collector:
    def __init__(self, settings: Settings, store, publish):
        self.settings = settings
        self.store = store
        self.publish = publish
        self.logs = {}
        self.versions = {}
        self.errors = {}
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.observer = Observer()
        self.worker = None
        self.fingerprints = {}

    def start(self):
        self.settings.trace_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.settings.claude_stream_root.mkdir(mode=0o700, exist_ok=True)
        for root in (self.settings.trace_root, *self.settings.fallback_roots):
            watch = root if root.is_dir() else root.parent
            if watch.is_dir():
                self.observer.schedule(Signal(self.wake), str(watch), recursive=True)
        self.observer.start()
        self.worker = threading.Thread(target=self.run, name="trace-collector", daemon=True)
        self.worker.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.observer.stop()
        self.observer.join(2)
        if self.worker:
            self.worker.join(5)

    def run(self):
        while not self.stop.is_set():
            try:
                self.import_path(self.settings.trace_root, manual=False)
                self.import_path(self.settings.claude_stream_root, source_type="claude_stream", manual=False)
                for root in self.settings.fallback_roots:
                    if root.exists():
                        self.import_path(root, manual=False)
                for watch in self.store.watches():
                    if Path(watch["path"]).is_file():
                        self.import_path(watch["path"], watch["source_type"], manual=False)
            except (OSError, ValueError):
                LOGGER.warning("Collector scan failed for a configured root.")
            self.wake.wait(POLL_SECONDS)
            self.wake.clear()
            # Debounce multiple changes from the same trace write.
            if self.stop.wait(0.35):
                break

    def watch_file(self, path, source_type):
        path = validate_candidate(Path(path).expanduser(), self.settings)
        if not path.is_file() or path.suffix != ".jsonl" or (source_type and source_type not in JSONL_SOURCES):
            raise ValueError("Live watch requires a supported JSONL file.")
        result = self.import_path(path, source_type)
        if result["errors"]:
            return {**result, "watch": None}
        watch = self.store.watch_file(path, source_type)
        self.wake.set()
        return {**result, "watch": watch}

    def bundle_reducer(self, bundle):
        executable = self.settings.reducer
        marker = bundle.parent.name
        if (bundle / "state.json").is_file() or not marker.startswith("writer-"):
            return executable, None
        for candidate in (executable, str(self.settings.desktop_binary)):
            try:
                binary = reducer_binary(candidate)
                stat = binary.stat()
                identity = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
                cached = self.fingerprints.get(binary)
                if cached is None or cached[0] != identity:
                    cached = (identity, reducer_fingerprint(str(binary)))
                    self.fingerprints[binary] = cached
                if marker == f"writer-{cached[1]}":
                    return candidate, cached[1]
            except (OSError, ValueError):
                continue
        return executable, None

    def import_path(self, path, source_type=None, manual=True):
        path = validate_candidate(Path(path), self.settings) if source_type != "demo" else PROJECT / "fixtures/demo.json"
        if path.is_dir() and not (path / "manifest.json").exists():
            candidates = [] if source_type in JSONL_SOURCES else [
                manifest.parent for manifest in path.rglob("manifest.json")
                if manifest.parent.is_dir() and not manifest.parent.is_symlink()
            ]
            if (path != self.settings.trace_root and source_type != "rollout_trace"
                    or source_type in JSONL_SOURCES):
                candidates.extend(p for p in path.rglob("*.jsonl") if p.name != "trace.jsonl" and not p.is_symlink())
        else:
            candidates = [path]
        result = {"imported": 0, "unchanged": 0, "errors": []}
        for candidate in sorted(set(candidates)):
            try:
                if source_type != "demo":
                    candidate = validate_candidate(candidate, self.settings)
                with self.lock:
                    updated = self.ingest(candidate, source_type, manual)
                result["imported" if updated else "unchanged"] += 1
                self.errors.pop(candidate, None)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError,
                    subprocess.SubprocessError) as error:
                allowed = (ValueError, PayloadError)
                message = str(error) if type(error) in allowed else "Source could not be processed."
                self.errors[candidate] = message
                result["errors"].append({"source": candidate.name, "error": message})
        return result

    def ingest(self, path, source_type, manual):
        if source_type == "demo":
            document = json_file(path, MAX_STATE)
        else:
            bundle = path.is_dir()
            if bundle and source_type not in (None, "rollout_trace"):
                raise ValueError("Selected source type does not match a rollout bundle.")
            if not bundle and path.suffix != ".jsonl":
                raise ValueError("Expected a rollout bundle directory or JSONL file.")
            file = regular_child(path, "trace.jsonl") if bundle else path
            stat = file.stat()
            version = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if bundle:
                state_file = path / "state.json"
                if state_file.exists():
                    reduced_stat = state_file.stat()
                    version += (reduced_stat.st_size, reduced_stat.st_mtime_ns)
            cache_key = (path, source_type)
            if not manual and self.versions.get(cache_key) == version:
                return False
            log = self.logs.setdefault(file, Log(JsonlCursor(), {}))
            records = log.update(file, bundle)
            if not records:
                return False
            if bundle:
                executable, fingerprint = self.bundle_reducer(path)
                state = reduce_bundle(path, executable, fingerprint)
                document = normalize(state, path, records)
            else:
                from .fallback import fallback

                inferred = infer_jsonl_source(records)
                target = source_type or inferred
                if target in {"claude_transcript", "claude_stream"}:
                    from .claude import normalize_claude
                    document = normalize_claude(path, records, target)
                elif target in {"session_jsonl", "cli_events"}:
                    document = fallback(path, records, target)
                else:
                    raise ValueError("Expected a supported session JSONL or CLI event stream.")
            document["session"]["invalid_lines"] = log.cursor.invalid
            self.versions[cache_key] = version
        if not self.store.save(document, path, allow_restore=manual):
            return False
        session = document["session"]
        self.publish({"type": "updated", "session_id": session["id"], "source_type": session["source_type"]})
        return True


def infer_jsonl_source(records):
    types = {row.get("type") for row in records if isinstance(row.get("type"), str)}
    if "session_meta" in types:
        return "session_jsonl"
    if "thread.started" in types:
        return "cli_events"
    if any("session_id" in row and row.get("type") in {"system", "assistant", "user", "result", "stream_event"}
           for row in records):
        return "claude_stream"
    if any("sessionId" in row and row.get("type") in {"assistant", "user", "system"} for row in records):
        return "claude_transcript"
    return None
