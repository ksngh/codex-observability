from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from observatory.analytics import context_entries, context_growth, context_point
from observatory.analytics import overview, router, session_usage, tool_groups


def document(id_="session", source="rollout_trace"):
    return {
        "session": {"id": id_, "model": "test-model", "source_type": source,
                    "status": "completed", "duration_ms": 100},
        "turns": [{"id": "turn", "duration_ms": 100}],
        "inferences": [],
        "tools": [],
        "compactions": [],
    }


def test_observed_calls_and_cumulative_totals_are_not_added_twice():
    captured = document()
    captured["inferences"] = [
        {"id": "one", "turn_id": "turn", "duration_ms": 45,
         "usage": {"input_tokens": 100, "cached_input_tokens": 80, "output_tokens": 20}},
        {"id": "two", "turn_id": "turn",
         "usage": {"input_tokens": 150, "cached_input_tokens": 100, "output_tokens": 30}},
    ]
    captured["session"]["usage"] = {"input_tokens": 250}
    fallback = document("fallback", "session_jsonl")
    fallback["session"].update(usage_scope="cumulative", usage={"input_tokens": 900})
    fallback["inferences"] = [
        {"id": "seen", "turn_id": "turn", "usage": {"input_tokens": 800}}
    ]
    fallback["turns"][0]["usage"] = {"input_tokens": 850}
    assert session_usage(captured)["usage"]["input_tokens"] == 250
    assert session_usage(fallback)["usage"]["input_tokens"] == 900
    summary = overview([captured, fallback])
    assert summary["usage"] == {"input_tokens": 1150, "cached_input_tokens": 180,
                                "output_tokens": 50, "reasoning_tokens": None}
    assert summary["usage_observation_status"] == "PARTIALLY_OBSERVABLE"
    assert summary["avg_inferences_per_turn"] is None
    assert summary["avg_inference_latency_ms"] == 45
    assert summary["tool_failure_rate"] is None


def test_tool_groups_exclude_unknown_outcomes_and_use_per_execution_durations():
    doc = document()
    doc["tools"] = [
        {"name": "shell", "kind": "shell", "status": "completed", "arguments": ["sleep  1"],
         "duration_ms": 10, "context_inference_ids": ["next", "next"],
         "started_at": 0, "completed_at": 10},
        {"name": "shell", "kind": "shell", "status": "completed", "arguments": ["sleep 2"],
         "duration_ms": 20, "exit_code": 1, "started_at": 0, "completed_at": 20},
        {"name": "shell", "kind": "shell", "status": "running", "output_bytes": 40},
    ]
    row = tool_groups([doc])[0]
    assert row["failure_rate"] == 0.5
    assert row["observed_outcome_count"] == 2
    assert row["avg_duration_ms"] == 15
    assert row["avg_output_bytes"] == 40
    assert row["context_inclusion_count"] == 1
    assert row["repeated_argument_groups"] == [
        {"arguments": ["sleep <number>"], "count": 2, "match": "normalized"}
    ]


def test_context_category_bytes_stay_separate_from_usage_and_compaction_request():
    doc = document()
    doc["session"]["compaction_request_count"] = 1
    doc["compactions"] = [
        {"id": "request", "kind": "compaction_request", "completed_at": 99, "agent_id": "main"},
        {"id": "checkpoint", "kind": "compaction", "started_at": 102, "agent_id": "main",
         "sequence_number": 1},
    ]
    for i, ms in enumerate((100, 102)):
        doc["inferences"].append({
            "id": str(i), "agent_id": "main", "started_at": ms, "turn_id": "turn",
            "sequence_number": i + 1,
            "usage": {"input_tokens": 100},
            "_context": {"prepared": {
                "status": "DIRECTLY_OBSERVABLE", "view": "prepared",
                "items": [{"category": "AGENTS.md", "bytes": 400},
                          {"category": "Skills", "bytes": 10 + i}],
            }},
        })
    points = [context_point(*entry) for entry in context_entries([doc])]
    assert points[0]["compaction_count"] == 0
    assert points[1]["compaction_ids"] == ["checkpoint"]
    assert points[1]["category_bytes"]["Instructions"] == 400
    assert points[1]["usage"]["input_tokens"] == 100
    assert context_growth([doc]) == 1
    summary = overview([doc])
    assert summary["compaction_count"] == 1
    assert summary["total_inferences"] == 2 and summary["total_model_requests"] == 3
    assert summary["avg_model_requests_per_turn"] == 3


def test_experiment_definition_survives_router_recreation_and_reports_missing_session(tmp_path):
    class Store:
        engine = create_engine(f"sqlite:///{tmp_path / 'experiments.db'}")
        captures = {"session": document()}

        def document(self, id_):
            return self.captures.get(id_)

        def documents(self, filters):
            return list(self.captures.values())

    def client(store):
        app = FastAPI()
        app.include_router(router(store), prefix="/api")
        return TestClient(app)

    store = Store()
    initial = client(store)
    assert initial.post("/api/experiments", json={"name": "Missing",
                                                  "session_ids": ["bad"]}).status_code == 404
    result = initial.post("/api/experiments", json={
        "name": "Baseline", "session_ids": ["session"],
        "evaluation": {"status": "failed", "notes": "Calculator test failed"},
    })
    assert result.status_code == 201
    experiment = result.json()
    assert experiment["evaluation"]["status"] == "failed"
    assert experiment["metrics"]["total_sessions"] == 1
    store.captures.clear()
    refreshed = client(store)
    path = f"/api/experiments/{experiment['id']}"
    assert refreshed.get(path).json()["missing_session_ids"] == ["session"]
    assert refreshed.delete(path).status_code == 204
    assert refreshed.get(path).status_code == 404
