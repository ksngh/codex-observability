"""SQLite projection store. Source traces are read-only and remain on disk."""
import hashlib
import json
import threading
from pathlib import Path

from sqlalchemy import JSON, Column, ForeignKey, MetaData, String, Table, create_engine, delete, event, insert, select
from sqlalchemy.dialects.sqlite import insert as upsert
from sqlalchemy.engine import URL

from .privacy import mask

metadata = MetaData()
captures = Table("captures", metadata,
                 Column("id", String, primary_key=True), Column("revision", String, nullable=False),
                 Column("source_path", String, nullable=False), Column("summary", JSON, nullable=False))
entities = Table("entities", metadata,
                 Column("capture_id", ForeignKey("captures.id", ondelete="CASCADE"), primary_key=True),
                 Column("id", String, primary_key=True), Column("kind", String, primary_key=True),
                 Column("body", JSON, nullable=False))
forgotten = Table("forgotten_captures", metadata, Column("id", String, primary_key=True))
watches = Table("watched_files", metadata, Column("id", String, primary_key=True),
                Column("path", String, nullable=False, unique=True), Column("source_type", String))
GROUPS = ("agents", "turns", "inferences", "tools", "compactions", "events", "trace_events", "edges")
RANK = {"rollout_trace": 3, "session_jsonl": 2, "cli_events": 1, "demo": 0,
        "claude_transcript": 2, "claude_stream": 1}


def source_family(row):
    return "claude" if row["source_type"].startswith("claude_") else "codex"


def sqlite_engine(path):
    if str(path) != ":memory:":
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        target.touch(mode=0o600, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)), connect_args={"timeout": 15})

    @event.listens_for(engine, "connect")
    def set_pragmas(db, _):
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA secure_delete=ON")

    return engine


class Store:
    def __init__(self, engine):
        self.engine = engine
        self.lock = threading.RLock()
        metadata.create_all(engine)

    def save(self, document, path, *, allow_restore=False):
        document = mask(document)
        summary = document["session"]
        key = summary["id"]
        serialized = json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        revision = hashlib.sha256(serialized.encode()).hexdigest()
        with self.lock, self.engine.begin() as connection:
            omitted = connection.scalar(select(forgotten.c.id).where(forgotten.c.id == key))
            if omitted and not allow_restore:
                return False
            if omitted:
                connection.execute(delete(forgotten).where(forgotten.c.id == key))
            existing = connection.execute(select(captures.c.revision, captures.c.source_path)
                                          .where(captures.c.id == key)).first()
            if existing == (revision, str(path)):
                return False
            values = {"id": key, "revision": revision, "source_path": str(path), "summary": summary}
            statement = upsert(captures).values(**values)
            connection.execute(statement.on_conflict_do_update(
                index_elements=[captures.c.id], set_={field: value for field, value in values.items() if field != "id"}
            ))
            connection.execute(delete(entities).where(entities.c.capture_id == key))
            rows = [{"capture_id": key, "id": str(row.get("id") or index), "kind": kind, "body": row}
                    for kind in GROUPS for index, row in enumerate(document.get(kind, []))]
            if rows:
                connection.execute(insert(entities), rows)
            return True

    def forget(self, session_id):
        with self.lock, self.engine.begin() as connection:
            path = connection.scalar(select(captures.c.source_path).where(captures.c.id == session_id))
            result = connection.execute(delete(captures).where(captures.c.id == session_id))
            if result.rowcount:
                connection.execute(upsert(forgotten).values(id=session_id).on_conflict_do_nothing())
                connection.execute(delete(watches).where(watches.c.path == path))
            return bool(result.rowcount)

    def watch_file(self, path, source_type):
        key = hashlib.sha256(str(path).encode()).hexdigest()[:24]
        row = {"id": key, "path": str(path), "source_type": source_type}
        with self.lock, self.engine.begin() as connection:
            connection.execute(upsert(watches).values(**row).on_conflict_do_update(
                index_elements=[watches.c.id], set_={"source_type": source_type}
            ))
        return row

    def watches(self):
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(select(watches)).mappings()]

    def unwatch(self, key):
        with self.lock, self.engine.begin() as connection:
            return bool(connection.execute(delete(watches).where(watches.c.id == key)).rowcount)

    def list_sessions(self, filters):
        with self.engine.connect() as connection:
            metadata_rows = connection.execute(select(captures.c.summary)).scalars().all()
        ranks = {}
        for row in metadata_rows:
            if row.get("native_id") and row["source_type"] != "demo":
                key = (source_family(row), row["native_id"])
                ranks[key] = max(ranks.get(key, 0), RANK[row["source_type"]])

        def selected(row):
            if (row["source_type"] == "demo") != bool(filters.get("demo")):
                return False
            if row.get("native_id") and RANK[row["source_type"]] < ranks.get(
                (source_family(row), row["native_id"]), 0
            ):
                if filters.get("session_id") not in (row["id"], row["native_id"]):
                    return False
            if filters.get("session_id") and filters["session_id"] not in (row["id"], row.get("native_id")):
                return False
            for field in ("project", "model"):
                if filters.get(field) and filters[field].casefold() not in str(row.get(field) or "").casefold():
                    return False
            started = row.get("started_at")
            if filters.get("start") is not None and (started is None or started < filters["start"]):
                return False
            if filters.get("end") is not None and (started is None or started > filters["end"]):
                return False
            return True

        return sorted((row for row in metadata_rows if selected(row)),
                      key=lambda row: (row.get("started_at") or 0, row["id"]), reverse=True)

    def documents(self, filters):
        return [document for summary in self.list_sessions(filters)
                if (document := self.document(summary["id"])) is not None]

    def document(self, session_id):
        with self.lock, self.engine.connect() as connection:
            summary = connection.scalar(select(captures.c.summary).where(captures.c.id == session_id))
            if summary is None:
                return None
            records = connection.execute(select(entities.c.kind, entities.c.body)
                                         .where(entities.c.capture_id == session_id)).all()
        projection = {"session": summary, **{kind: [] for kind in GROUPS}}
        for kind, body in records:
            projection[kind].append(body)
        return projection

    def entity(self, kind, key):
        with self.engine.connect() as connection:
            return connection.execute(select(entities.c.capture_id, entities.c.body).
                                      where(entities.c.kind == kind, entities.c.id == key)).first()

    def source(self, session_id):
        with self.engine.connect() as connection:
            return connection.scalar(select(captures.c.source_path).where(captures.c.id == session_id))
