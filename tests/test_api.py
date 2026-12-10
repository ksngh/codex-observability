import json

import zstandard
from fastapi.testclient import TestClient

from observatory.api import create_app
from observatory.config import Settings
from observatory.payloads import HEADER
from observatory.storage import Store, sqlite_engine


def test_demo_isolation_deletion_origin_and_events(tmp_path):
    settings = Settings(trace_root=tmp_path / "captures", database=tmp_path / "state.sqlite")
    app = create_app(settings, watch=False)
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/api/health", headers={"Origin": "https://example.org"}).status_code == 403
        assert client.get("/api/health", headers={"Host": "example.org"}).status_code == 400
        with client.websocket_connect("ws://localhost/api/events") as socket:
            response = client.post("/api/import", json={"path": "", "source_type": "demo"})
            assert response.json() == {"imported": 1, "unchanged": 0, "errors": []}
            update = socket.receive_json()
            assert update["type"] == "updated" and update["source_type"] == "demo"
        assert client.get("/api/sessions").json()["total"] == 0
        session, = client.get("/api/sessions?demo=true").json()["items"]
        assert client.delete("/api/sessions/" + session["id"]).status_code == 204
        assert client.get("/api/sessions?demo=true").json()["total"] == 0


def test_import_rejects_escaped_source_and_unsupported_schema(tmp_path):
    root = tmp_path / "captures"
    root.mkdir()
    outside = tmp_path / "outside.jsonl"
    outside.touch()
    link = root / "invalid.jsonl"
    link.symlink_to(outside)
    settings = Settings(trace_root=root, database=tmp_path / "state.sqlite")
    with TestClient(create_app(settings, watch=False), base_url="http://localhost") as client:
        assert client.post("/api/import", json={"path": str(link)}).status_code == 400
        bundle = root / "unsupported"
        bundle.mkdir()
        (bundle / "manifest.json").write_text(json.dumps({"schema_version": 42}))
        (bundle / "trace.jsonl").write_text('{"schema_version":42,"seq":1,"payload":{"type":"started"}}\n')
        response = client.post("/api/import", json={"path": str(bundle)})
        assert "Unsupported rollout trace event schema" in response.json()["errors"][0]["error"]


def test_ingestion_dedup_and_forgotten_record_persistence(tmp_path):
    file = tmp_path / "state.sqlite"
    store = Store(sqlite_engine(file))
    document = {"session": {"id": "sample", "source_type": "session_jsonl", "started_at": 1},
                "turns": [{"id": "turn", "prompt": "password=hunter2"}]}
    assert store.save(document, tmp_path)
    assert not store.save(document, tmp_path)
    assert store.document("sample")["turns"][0]["prompt"] == "password=[REDACTED]"
    assert store.forget("sample")
    after_restart = Store(sqlite_engine(file))
    assert not after_restart.save(document, tmp_path)
    assert after_restart.save(document, tmp_path, allow_restore=True)


def test_original_request_requires_a_separate_raw_view_or_export(tmp_path):
    source = tmp_path / "capture"
    payloads = source / "payloads"
    payloads.mkdir(parents=True)
    body = b'{"password":"example-secret"}'
    (payloads / "000001.zst").write_bytes(zstandard.ZstdCompressor().compress(
        HEADER.pack(1, len(body)) + b"p" + body
    ))
    settings = Settings(trace_root=tmp_path, database=tmp_path / "state.sqlite")
    store = Store(sqlite_engine(settings.database))
    store.save({"session": {"id": "sample", "source_type": "rollout_trace"},
                "inferences": [{"id": "sample-inference", "source_type": "rollout_trace",
                                "_payloads": {"request": {"raw_payload_id": "p", "shard": 1}}}]}, source)
    url = "/api/inferences/sample-inference/request"
    with TestClient(create_app(settings, store=store, watch=False), base_url="http://localhost") as client:
        assert client.get(url).json()["data"] == {"password": "[REDACTED]"}
        assert client.get(url + "?download=true").status_code == 400
        assert client.get(url + "?raw=true").json()["data"] == {"password": "example-secret"}
        exported = client.get(url + "?raw=true&download=true")
        assert exported.headers["content-disposition"].startswith("attachment")
        assert exported.headers["cache-control"] == "no-store" and exported.content == body
