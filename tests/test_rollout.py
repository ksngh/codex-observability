import json
import zstandard

from observatory.context import continuation, snapshot
from observatory.graph import graph
from observatory.payloads import HEADER, PayloadReader
from observatory.rollout import normalize, overlap_groups


def window(sequence, status="completed"):
    return {"started_at_unix_ms": sequence * 100, "ended_at_unix_ms": sequence * 100 + 20,
            "started_seq": sequence, "status": status}


def shard(directory, data):
    payloads = directory / "payloads"
    payloads.mkdir()
    records = bytearray()
    refs = {}
    for key, value in data.items():
        key_bytes, body = key.encode(), json.dumps(value).encode()
        records.extend(HEADER.pack(len(key_bytes), len(body)))
        records.extend(key_bytes + body)
        refs[key] = {"raw_payload_id": key, "shard": 1}
    (payloads / "000001.zst").write_bytes(zstandard.ZstdCompressor().compress(records))
    return refs


def test_compaction_subagent_retry_and_missing_identifier(tmp_path):
    refs = shard(tmp_path, {"p": {"input": [{"type": "message", "role": "user", "id": "user",
                                           "content": [{"text": "please test"}]}]},
                            "w": {"input": [], "previous_response_id": "unseen"}})
    threads = {"root": {"agent_path": "/root", "origin": {"type": "root"}, "execution": window(1)},
               "child": {"agent_path": "/root/child", "origin": {"type": "spawned", "parent_thread_id": "root"},
                         "execution": window(5)}}
    start = {"codex_turn_id": "turn", "thread_id": "root", "execution": window(2, "aborted"),
             "input_item_ids": []}
    call = {"codex_turn_id": "turn", "thread_id": "root", "model": "model", "provider_name": "provider",
            "prepared_prompt_payload_id": "p", "raw_request_payload_id": "w", "usage": None,
            "request_item_ids": [], "response_item_ids": [], "tool_call_ids_started_by_response": []}
    state = {"schema_version": 3, "trace_id": "trace", "rollout_id": "rollout", "root_thread_id": "root",
             "status": "aborted", "recording_status": "unclosed", "started_at_unix_ms": 100,
             "raw_payloads": refs, "threads": threads, "codex_turns": {"turn": start},
             "conversation_items": {"child_input": {"thread_id": "child"}},
             "interaction_edges": {"edge": {"kind": "spawn_agent",
                                             "source": {"type": "tool_call", "tool_call_id": "unlinked"},
                                             "target": {"type": "conversation_item", "item_id": "child_input"}}},
             "inference_calls": {"first": {**call, "execution": window(3, "failed")},
                                 "second": {**call, "execution": window(4)}},
             "tool_calls": {"unlinked": {"thread_id": "root", "started_by_codex_turn_id": "turn",
                                         "execution": window(4), "kind": {"type": "other"},
                                         "requester": {"type": "model"}, "model_visible_call_item_ids": []}},
             "code_cells": {}, "terminal_operations": {},
             "compactions": {"cp": {"thread_id": "root", "codex_turn_id": "turn", "request_ids": ["cr"],
                                     "installed_at_unix_ms": 500, "input_item_ids": ["gone"],
                                     "replacement_item_ids": ["new"]}},
             "compaction_requests": {"cr": {**call, "execution": window(5)}}}
    document = normalize(state, tmp_path, [])
    first, second = document["inferences"]
    assert second["retry_of"] == first["id"]
    assert first["_context"]["reconstructed"]["gaps"]
    assert document["turns"][0]["status"] == "aborted"
    assert document["tools"][0]["inference_id"] is None
    assert document["agents"][1]["parent_agent_id"] == document["agents"][0]["id"]
    selected = graph(document, document["turns"][0])
    assert {"possible_retry", "checkpoint_installed", "spawn_agent"} <= {
        edge["kind"] for edge in selected["edges"]
    }
    assert document["compactions"][0]["details"]["before"] == [{"id": "gone", "item": None}]


def test_continuation_uses_response_id_and_thread():
    history = {}
    first = {"agent_id": "A", "response_id": "r", "previous_response_id": None}
    continuation(history, first, {"output_items": [{"id": "answer"}]}, {"input": [{"id": "prompt"}]})
    same = {"agent_id": "A", "response_id": None, "previous_response_id": "r"}
    combined, gaps = continuation(history, same, {}, {"input": [{"id": "result"}]})
    assert not gaps and [row["id"] for row in combined["input"]] == ["prompt", "answer", "result"]
    different = {**same, "agent_id": "B"}
    assert continuation(history, different, {}, {"input": []})[1]


def test_parallel_overlap_and_non_overlap():
    rows = [{"id": key, "native_id": key, "started_at": start, "completed_at": end,
             "duration_ms": end - start, "parallel_group": None}
            for key, start, end in [("a", 0, 7), ("b", 4, 12), ("c", 12, 15)]]
    overlap_groups(rows, [{"source": "p", "target": row["id"], "kind": "invoked"} for row in rows])
    assert rows[0]["parallel_group"] == rows[1]["parallel_group"] is not None
    assert rows[2]["parallel_group"] is None


def test_prepared_mixed_message_uses_part_metadata_before_heuristics():
    value = {"input": [{"type": "message", "id": "mixed", "role": "developer",
                        "content": [{"text": "AGENTS.md instructions for sample"},
                                    {"text": "tool definitions"}],
                        "internal_chat_message_metadata_passthrough": {
                            "content_item_kinds": ["host_skills.instructions", "tools.deferred_namespaces"]}}]}
    parts = snapshot(value, "prepared", set())["items"]
    assert [(row["id"], row["category"], row["provenance"]) for row in parts] == [
        ("mixed:part:0", "Skills", "metadata"), ("mixed:part:1", "Tool Definitions", "metadata")
    ]


def test_omitted_payload_child_remains_explicit(tmp_path):
    refs = shard(tmp_path, {"parent": ['{"input":', '}']})
    ref = {**refs["parent"], "parts": [{"raw_payload_id": "child",
                                       "capture": {"status": "omitted", "original_bytes": 123}}]}
    value, _, gaps = PayloadReader(tmp_path).decode(ref)
    assert value["input"] == {"$trace_unavailable": "child"}
    assert gaps == [{"id": "child", "status": "omitted", "original_bytes": 123}]
