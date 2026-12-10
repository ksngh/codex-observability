from pathlib import Path

import pytest

from observatory.fallback import fallback


PATH = Path("test.jsonl")
STAMP = "2026-12-10T11:00:00.345Z"


def history_row(record_type, payload):
    return {"type": record_type, "timestamp": STAMP, "payload": payload}


def event(type_, **fields):
    return history_row("event_msg", {"type": type_, **fields})


def usage(input_tokens=3):
    return {"input_tokens": input_tokens, "cached_input_tokens": 1,
            "output_tokens": 2, "reasoning_output_tokens": 1, "total_tokens": input_tokens + 2}


def session_meta(**fields):
    return history_row("session_meta", {"id": "thread", "cwd": "/demo", **fields})


def test_session_jsonl_links_native_tool_ids_and_uses_observed_usage():
    tool_call = {"type": "function_call", "name": "exec_command", "call_id": "call_1",
                 "id": "call_item", "arguments": '{"cmd":"true"}'}
    tool_result = {"type": "function_call_output", "call_id": "call_1",
                   "id": "result_item", "output": "done"}
    token_usage = {
        "turn_id": "turn", "response_id": "response_1", "usage": usage(),
        "turn_token_usage": usage(8), "thread_token_usage": usage(100),
    }
    rows = [
        session_meta(model_provider="openai"),
        event("task_started", turn_id="turn", started_at=1_796_900_400),
        history_row("turn_context", {"turn_id": "turn", "model": "test-model"}),
        history_row("response_item", {
            "type": "message", "role": "user", "content": [{"text": "Injected environment context"}],
        }),
        event("item_completed", turn_id="turn",
              item={"type": "UserMessage", "content": [{"type": "text", "text": "Please run tests"}]}),
        history_row("response_item", tool_call),
        history_row("token_usage_record", token_usage),
        history_row("token_usage_record", token_usage),
        event("item_completed", turn_id="turn", started_at_ms=20, completed_at_ms=28,
              item={"type": "CommandExecution", "id": "call_1", "command": "true",
                    "status": "completed", "aggregated_output": "done", "exit_code": 0}),
        history_row("response_item", tool_result),
        event("token_count", info={"total_token_usage": usage(90), "last_token_usage": usage(20)}),
        event("task_complete", turn_id="turn", last_agent_message="Complete", duration_ms=210),
    ]
    doc = fallback(PATH, rows, "session_jsonl")
    assert doc["session"]["usage"]["input_tokens"] == 100
    assert doc["session"]["usage_scope"] == "cumulative"
    assert doc["session"]["inference_count"] == 1
    assert doc["session"]["inference_count_scope"] == "observed_responses"
    turn, = doc["turns"]
    assert turn["prompt"] == "Please run tests"
    assert turn["final_response"] == "Complete"
    assert turn["model"] == "test-model"
    assert turn["usage"]["input_tokens"] == 8
    assert turn["duration_ms"] == 210
    response, = doc["inferences"]
    assert response["usage"]["reasoning_tokens"] == 1
    assert response["turn_id"] == turn["id"]
    assert response["started_at"] is None
    assert response["duration_ms"] is None
    assert response["observation_status"] == "PARTIALLY_OBSERVABLE"
    assert "_payloads" not in response
    tool, = doc["tools"]
    assert tool["call_id"] == "call_1"
    assert tool["result"] == "done"
    assert tool["duration_ms"] == 8
    assert tool["inference_id"] is None


def test_legacy_totals_never_sum_snapshots_or_claim_completion():
    rows = [
        session_meta(),
        event("task_started", turn_id="first"),
        event("token_count", info={"total_token_usage": usage(4)}),
        event("task_complete", turn_id="first"),
        event("task_started", turn_id="second"),
        event("token_count", info={"total_token_usage": usage(7)}),
        event("token_count", info={"total_token_usage": usage(7)}),
        event("turn_aborted", turn_id="second", reason="interrupted"),
        event("task_started", turn_id="third"),
    ]
    doc = fallback(PATH, rows, "session_jsonl")
    assert doc["session"]["usage"]["input_tokens"] == 7
    assert doc["session"]["inference_count"] is None
    assert doc["inferences"] == []
    assert [turn["status"] for turn in doc["turns"]] == ["completed", "aborted", "running"]
    assert all(turn["usage"] is None for turn in doc["turns"])


def test_compaction_and_agent_use_explicit_checkpoints_and_parent_id():
    rows = [
        session_meta(source={"subagent": {"thread_spawn": {
            "parent_thread_id": "parent", "agent_path": "/root/worker",
        }}}),
        event("task_started", turn_id="first"),
        history_row("compacted", {"message": "", "replacement_history": [{"type": "message"}]}),
        event("context_compacted"),
        event("task_complete", turn_id="first"),
        event("task_started", turn_id="second"),
        event("context_compacted"),
    ]
    doc = fallback(PATH, rows, "session_jsonl")
    assert [r["provenance"] for r in doc["compactions"]] == ["compacted", "context_compacted"]
    assert doc["compactions"][0]["replacement_item_count"] == 1
    agent, = doc["agents"]
    assert agent["parent_thread_id"] == "parent"
    assert agent["agent_path"] == "/root/worker"


def test_cli_events_pair_concurrent_tools_without_assigning_timing():
    def item(event_type, item_id, status, **details):
        return {"type": "item." + event_type, "item": {
            "id": item_id, "type": "command_execution", "status": status, **details,
        }}

    rows = [
        {"type": "thread.started", "thread_id": "thread"},
        {"type": "turn.started"},
        item("started", "a", "in_progress", command="true"),
        item("started", "b", "in_progress", command="false"),
        item("completed", "b", "failed", exit_code=2, aggregated_output="failure"),
        item("completed", "a", "completed", exit_code=0, aggregated_output="ok"),
        {"type": "item.completed", "item": {"id": "msg", "type": "agent_message", "text": "Done"}},
        {"type": "turn.completed", "usage": usage(13)},
        {"type": "turn.completed", "usage": usage(13)},
    ]
    doc = fallback(PATH, rows, "cli_events")
    assert doc["session"]["usage"]["input_tokens"] == 13
    assert doc["session"]["inference_count"] is None
    assert doc["inferences"] == []
    turn, = doc["turns"]
    assert turn["prompt"] is None
    assert turn["native_id"] is None
    assert turn["final_response"] == "Done"
    assert turn["duration_ms"] is None
    assert [(row["native_id"], row["exit_code"]) for row in doc["tools"]] == [("a", 0), ("b", 2)]
    assert all(row["duration_ms"] is None and row["parallel_group"] is None for row in doc["tools"])


def test_out_of_order_runtime_events_preserve_terminal_evidence():
    rows = [
        session_meta(),
        event("task_started", turn_id="turn"),
        event("exec_command_end", turn_id="turn", call_id="same", completed_at_ms=30,
              exit_code=0, aggregated_output="done"),
        event("exec_command_begin", turn_id="turn", call_id="same", started_at_ms=10, command=["true"]),
    ]
    tool, = fallback(PATH, rows, "session_jsonl")["tools"]
    assert tool["status"] == "completed"
    assert tool["duration_ms"] == 20
    assert tool["result"] == "done"


def test_unknown_data_does_not_become_a_real_session():
    with pytest.raises(ValueError, match="session_meta"):
        fallback(PATH, [{"some": "event"}], "session_jsonl")
    with pytest.raises(ValueError, match="thread.started"):
        fallback(PATH, [{"type": "turn.started"}], "cli_events")


def test_large_fallback_tool_output_preserves_size_and_bounds_masked_storage():
    secret = "sk-example-secret-0123456789012345"
    output = secret + "\n" + ("X" * 100_000)
    records = [
        {"type": "thread.started", "thread_id": "thread"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {
            "type": "command_execution", "id": "execution", "exit_code": 0,
            "status": "completed", "aggregated_output": output,
        }},
    ]
    tool, = fallback(PATH, records, "cli_events")["tools"]
    assert tool["output_bytes"] == len(output)
    assert tool["result_truncated"]
    assert secret not in tool["result"]["preview"]
    assert tool["context_inference_ids"] is None


def test_fallback_masks_secrets_before_truncating_evidence():
    message = (
        'Authorization: Bearer token-with-valid-chars.example\n'
        '{"db_password":"quoted secret value"}\n'
        '-----BEGIN PRIVATE KEY-----\nprivate material\n-----END PRIVATE KEY-----\n'
        'unrelated log text'
    )
    doc = fallback(PATH, [
        session_meta(),
        event("task_started", turn_id="turn"),
        event("user_message", message=message),
    ], "session_jsonl")
    prompt = doc["turns"][0]["prompt"]
    assert "token-with-valid-chars.example" not in prompt
    assert "quoted secret value" not in prompt
    assert "private material" not in prompt
    assert "unrelated log text" in prompt
    assert prompt.count("[REDACTED]") == 3


def test_late_replayed_cumulative_record_does_not_regress_observed_totals():
    def record(response_id, timestamp, total):
        row = history_row("token_usage_record", {
            "turn_id": "turn", "response_id": response_id,
            "usage": usage(), "thread_token_usage": usage(total), "turn_token_usage": usage(total),
        })
        row["timestamp"] = timestamp
        return row

    first = record("response_1", "2026-12-10T11:00:01Z", 3)
    second = record("response_2", "2026-12-10T11:00:02Z", 6)
    doc = fallback(PATH, [session_meta(), event("task_started", turn_id="turn"), first, second, first],
                   "session_jsonl")
    assert doc["session"]["usage"]["input_tokens"] == 6
    assert doc["turns"][0]["usage"]["input_tokens"] == 6
    assert doc["session"]["inference_count"] == 2
