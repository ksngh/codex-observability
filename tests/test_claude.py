import json

from fastapi.testclient import TestClient

from observatory.analytics import session_usage
from observatory.api import create_app
from observatory.claude import normalize_claude
from observatory.collector import infer_jsonl_source
from observatory.config import Settings


def usage(output):
    return {"input_tokens": 15, "cache_read_input_tokens": 20,
            "cache_creation_input_tokens": 10, "output_tokens": output}


def item(kind, identity, content, **fields):
    return {"type": kind, "uuid": identity, "sessionId": "test-session",
            "timestamp": "2026-01-01T10:00:05.000Z", "cwd": "/fixture",
            "message": {"content": content, **fields}}


def records():
    return [
        item("user", "u1", "Read the sample"),
        item("assistant", "r1", [{"type": "text", "text": "Looking"}], id="message1",
             model="test-model", usage=usage(2)),
        item("assistant", "r2", [{"type": "tool_use", "name": "Read", "id": "tool1",
                                 "input": {"path": "sample.txt", "api_key": "synthetic-secret"}}],
             id="message1", model="test-model", usage=usage(8)),
        item("user", "u2", [{"type": "tool_result", "tool_use_id": "tool1", "content": "sample",
                            "is_error": False}]),
        item("assistant", "r3", [{"type": "text", "text": "Done"}], id="message2", model="test-model",
             usage=usage(5), stop_reason="end_turn"),
    ]


def test_transcript_dedup_and_response_payload(tmp_path):
    source = tmp_path / "transcript.jsonl"
    source.write_text("".join(json.dumps(row) + "\n" for row in records()))
    assert infer_jsonl_source(records()) == "claude_transcript"
    settings = Settings(trace_root=tmp_path, database=tmp_path / "state.sqlite3")
    with TestClient(create_app(settings, watch=False), base_url="http://localhost") as client:
        assert client.post("/api/import", json={"path": str(source)}).json()["imported"] == 1
        session, = client.get("/api/sessions").json()["items"]
        assert session["inference_count"] == 2 and session["usage"]["input_tokens"] == 90
        assert session["usage"]["output_tokens"] == 13 and session["usage"]["cached_input_tokens"] == 40
        turn, = client.get("/api/sessions/" + session["id"] + "/turns").json()["items"]
        assert turn["prompt"] == "Read the sample" and turn["final_response"] == "Done"
        nodes = client.get("/api/turns/" + turn["id"] + "/graph").json()
        assert {edge["kind"] for edge in nodes["edges"]} == {"invoked", "tool_result"}
        call, = [node for node in nodes["nodes"] if node["kind"] == "inference" and node["native_id"] == "message1"]
        base = "/api/inferences/" + call["id"]
        assert client.get(base + "/request").json()["status"] == "NOT_AVAILABLE"
        response = client.get(base + "/response").json()
        assert response["status"] == "PARTIALLY_OBSERVABLE" and not response["original_available"]
        assert response["data"]["content"][1]["input"]["api_key"] == "[REDACTED]"
        assert client.get(base + "/response?raw=true&download=true").status_code == 409


def test_live_stream_identity_retry_subagent_and_run_usage(tmp_path):
    def frame(kind, **fields):
        return {"type": kind, "session_id": "stream-session", **fields}

    assembled = [
        frame("system", subtype="init", cwd="/workspace", model="model"),
        frame("stream_event", event={"type": "message_start", "message": {"id": "root1", "usage": usage(1)}}),
        frame("stream_event", event={"type": "message_delta", "usage": {"output_tokens": 3}}),
        frame("assistant", message={"id": "root1", "content": [{"type": "tool_use", "id": "child",
                                                               "name": "Agent", "input": {}}], "usage": usage(3)}),
        frame("assistant", parent_tool_use_id="child",
              message={"id": "child1", "content": [{"type": "text", "text": "child answer"}], "usage": usage(3)}),
        frame("system", subtype="api_retry", attempt=2, retry_delay_ms=10),
        frame("result", subtype="success", result="Done", duration_ms=125, usage=usage(8)),
    ]
    assert infer_jsonl_source(assembled) == "claude_stream"
    path = tmp_path / "recording.jsonl"
    output = normalize_claude(path, assembled, "claude_stream")
    assert len(output["inferences"]) == 2 and len(output["agents"]) == 2
    assert output["session"]["duration_ms"] == 125
    assert output["session"]["usage_scope"] == "run_reported"
    assert session_usage(output)["usage"]["input_tokens"] == 45
    assert output["events"][0]["kind"] == "retry"
    assert any(edge["kind"] == "spawn_agent" for edge in output["edges"])
    assert len(output["turns"]) == 1 and output["turns"][0]["prompt"] is None
    assert normalize_claude(tmp_path / "another.jsonl", assembled, "claude_stream")["session"]["id"] != output["session"]["id"]


def test_watch_persists_and_stop_keeps_projection(tmp_path):
    source = tmp_path / "transcript.jsonl"
    source.write_text("".join(json.dumps(row) + "\n" for row in records()[:2]))
    settings = Settings(trace_root=tmp_path, database=tmp_path / "state.sqlite3")
    with TestClient(create_app(settings, watch=False), base_url="http://localhost") as client:
        recorded = client.post("/api/watches", json={"path": str(source)}).json()
        assert recorded["imported"] == 1 and recorded["watch"]["path"] == str(source)
        rejected = client.post("/api/watches", json={"path": str(source), "source_type": "demo"})
        assert rejected.status_code == 400
    with TestClient(create_app(settings, watch=False), base_url="http://localhost") as client:
        watch, = client.get("/api/watches").json()["items"]
        assert client.delete("/api/watches/" + watch["id"]).status_code == 204
        assert client.get("/api/sessions").json()["total"] == 1
        assert client.get("/api/watches").json()["total"] == 0


def test_request_refs_rebuild_context_and_link_model_visible_result(tmp_path):
    source = records()
    source[2]["requestRef"] = "req1"
    source[4]["requestRef"] = "req2"
    request_rows = [
        {"type": "api-request-shape", "shapeHash": "shape", "shape": {"system": [{"text": "Instruction"}], "tools": []}},
        {"type": "api-request-blob", "hash": "prompt", "message": {"role": "user", "content": "Read the sample"}},
        {"type": "api-request-blob", "hash": "result", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tool1", "content": "sample"}
        ]}},
        {"type": "api-request", "id": "req1", "shapeHash": "shape", "keep": 0, "tail": ["prompt"]},
        {"type": "api-request", "id": "req2", "shapeHash": "shape", "base": "req1", "keep": 1,
         "tail": ["result", "missing"]},
    ]
    indexed = normalize_claude(tmp_path / "transcript.jsonl", [*request_rows, *source], "claude_transcript")
    first, second = [row["_context"]["reconstructed"] for row in indexed["inferences"]]
    assert first["status"] == "RECONSTRUCTABLE"
    assert second["status"] == "PARTIALLY_OBSERVABLE"
    assert any(item["category"] == "Tool Results" for item in second["items"])
    assert any(edge["kind"] == "result_in_context" for edge in indexed["edges"])
