"""Normalize persisted history and exec JSON without inventing network telemetry."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote

from .payloads import preview
from .privacy import mask


EVIDENCE_PREVIEW_BYTES = 16 * 1024
TOKEN_FIELDS = {
    "input_tokens": "input_tokens",
    "cached_input_tokens": "cached_input_tokens",
    "cache_write_input_tokens": "cache_write_input_tokens",
    "output_tokens": "output_tokens",
    "reasoning_tokens": "reasoning_output_tokens",
    "total_tokens": "total_tokens",
}

CALL_TYPES = {
    "function_call", "custom_tool_call", "local_shell_call", "web_search_call",
}
OUTPUT_TYPES = {
    "function_call_output", "custom_tool_call_output", "local_shell_call_output",
}
EXEC_TOOLS = {
    "command_execution": ("exec_command", "shell"),
    "file_change": ("apply_patch", "file"),
    "mcp_tool_call": ("mcp", "mcp"),
    "collab_tool_call": ("collab", "subagent"),
    "web_search": ("web_search", "web_search"),
}
LEGACY_TOOLS = {
    "exec_command": "command_execution",
    "patch_apply": "file_change",
    "mcp_tool_call": "mcp_tool_call",
    "web_search": "web_search",
    "collab_agent_spawn": "collab_tool_call",
    "collab_agent_interaction": "collab_tool_call",
    "collab_waiting": "collab_tool_call",
    "collab_close": "collab_tool_call",
}


def _obj(value):
    return value if isinstance(value, dict) else {}


def _id(value):
    return value if isinstance(value, str) and value else None


def _int(value):
    return value if type(value) is int else None


def _nonnegative(value):
    return value if type(value) is int and value >= 0 else None


def _positive(value):
    return value if type(value) is int and value > 0 else None


def _instant(value):
    if not isinstance(value, str):
        return None
    try:
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is not None:
            return round(instant.timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _seconds(value):
    native = _positive(value)
    return 1000 * native if native is not None else None


def _elapsed(start, end):
    if start is not None and end is not None and end >= start:
        return end - start
    return None


def _rust_duration(value):
    value = _obj(value)
    seconds, nanos = _nonnegative(value.get("secs")), _nonnegative(value.get("nanos"))
    if seconds is None or nanos is None or nanos >= 1_000_000_000:
        return None
    return seconds * 1000 + nanos // 1_000_000


def _usage(value):
    value = _obj(value)
    if not value:
        return None
    observed = {key: _nonnegative(value.get(native)) for key, native in TOKEN_FIELDS.items()}
    return observed if any(v is not None for v in observed.values()) else None


def _sum_usage(turns):
    usages = [turn["usage"] for turn in turns if turn["usage"] is not None]
    if not any(usages):
        return None
    result = {}
    for key in TOKEN_FIELDS:
        values = [usage.get(key) if usage else None for usage in usages]
        result[key] = sum(values) if all(v is not None for v in values) else None
    return result if any(value is not None for value in result.values()) else None


def _text(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return None
    pieces = [part["text"] for part in value
              if isinstance(part, dict) and isinstance(part.get("text"), str)]
    return "\n".join(pieces) if pieces else None


def _result_size(value):
    if value is None:
        return None
    if isinstance(value, str):
        return len(value.encode("utf-8", errors="replace"))
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"))
               .encode("utf-8", errors="replace"))


def _classify(name):
    if name in {"exec_command", "write_stdin", "shell", "shell_command", "local_shell_call"}:
        return "shell"
    if name in {"read_file", "write_file", "apply_patch", "list_dir"}:
        return "file"
    if name.startswith("mcp__"):
        return "mcp"
    if name in {"spawn_agent", "close_agent", "send_input", "wait_agent", "resume_agent"}:
        return "subagent"
    return "other"


def _bounded_text(value):
    if value is None:
        return None, False
    encoded = mask(value).encode("utf-8", errors="replace")
    clipped = len(encoded) > EVIDENCE_PREVIEW_BYTES
    return encoded[:EVIDENCE_PREVIEW_BYTES].decode(errors="ignore"), clipped


def _set_observed(target, **fields):
    target.update({key: value for key, value in fields.items() if value is not None})


def _interval(sequence, *, start=None, end=None, duration=None, status=None):
    return {
        "sequence_number": sequence, "started_at": start, "completed_at": end,
        "duration_ms": duration, "status": status,
    }


class _History:
    def __init__(self, source, identity, *, native_id, meta):
        self.source = source
        capture = quote(identity, safe="")
        self.session_id = f"{source}:{capture}"
        self.agent_id = self.key("agent", native_id or capture)
        spawn = _obj(_obj(_obj(meta.get("source")).get("subagent")).get("thread_spawn"))
        parent = _id(spawn.get("parent_thread_id"))
        self.agent = {
            "id": self.agent_id, "native_id": native_id,
            "name": _id(spawn.get("agent_path")),
            "nickname": _id(spawn.get("agent_nickname")),
            "agent_path": _id(spawn.get("agent_path")),
            "parent_agent_id": f"{source}:{quote(parent, safe='')}:agent:{quote(parent, safe='')}"
            if parent else None,
            "parent_thread_id": parent,
            "origin": "spawned" if parent else None,
            "provenance": "session_meta.source.subagent.thread_spawn" if parent else None,
        }
        self.session = {
            "id": self.session_id, "native_id": native_id, "source_type": source,
            "project": _id(meta.get("cwd")), "model": _id(meta.get("model")),
            "provider": _id(meta.get("model_provider")), "cli_version": _id(meta.get("cli_version")),
            "surface": _id(meta.get("originator")),
            **_interval(None, start=_instant(meta.get("timestamp")), status="unknown"),
            "usage": None, "usage_scope": "unavailable",
            "inference_count_scope": "unavailable", "observation_status": "PARTIALLY_OBSERVABLE",
        }
        self.active_turn = None
        self.turns = {}
        self.responses = {}
        self.usage_order = {}
        self.tools = {}
        self.compactions = []
        self.compaction_markers = []
        self.events = []

    def key(self, kind, native):
        return f"{self.session_id}:{kind}:{quote(native, safe='')}"

    def turn(self, native, sequence, *, boundary=False):
        if native:
            key = self.key("turn", native)
        elif boundary:
            key = self.key("turn-ordinal", str(sequence))
        else:
            return self.active_turn
        if key not in self.turns:
            self.turns[key] = {
                "id": key, "native_id": native, "session_id": self.session_id,
                "agent_id": self.agent_id, "source_type": self.source,
                **_interval(sequence, status="unknown"),
                "prompt": None, "final_response": None, "model": None, "usage": None,
                "usage_scope": "unavailable", "inference_count": None,
                "provenance": "turn_id" if native else "recorded_turn_boundary",
            }
        return self.turns[key]

    def scope(self, payload, sequence):
        return self.turn(_id(payload.get("turn_id")), sequence)

    def cumulative_usage(self, target, usage, field, sequence, timestamp, *, preferred=False):
        if usage is None:
            return
        order = (preferred, timestamp is not None, timestamp or 0, sequence)
        previous = self.usage_order.get(target["id"])
        if previous is None or order >= previous:
            target.update(usage=usage, usage_scope="cumulative", usage_provenance=field)
            self.usage_order[target["id"]] = order

    def notice(self, kind, label, turn, sequence, timestamp, details):
        self.events.append({
            "id": self.key("event", str(sequence)), "kind": kind, "label": label,
            "turn_id": turn["id"] if turn else None, "agent_id": self.agent_id,
            **_interval(sequence, start=timestamp, end=timestamp),
            "details": _bounded_text(details)[0], "source_type": self.source,
        })

    def start_turn(self, payload, sequence, timestamp):
        turn = self.turn(_id(payload.get("turn_id")), sequence, boundary=True)
        _set_observed(turn, started_at=_seconds(payload.get("started_at")) or timestamp,
                      root_turn_id=_id(payload.get("root_turn_id")))
        if turn["status"] == "unknown":
            turn["status"] = "running"
        if turn["completed_at"] is None and self.active_turn is not turn:
            self.active_turn = turn
        return turn

    def finish_turn(self, payload, sequence, timestamp, status):
        turn = self.scope(payload, sequence)
        if turn is None:
            return
        _set_observed(
            turn, started_at=turn["started_at"] or _seconds(payload.get("started_at")),
            completed_at=_seconds(payload.get("completed_at")) or timestamp,
            duration_ms=_nonnegative(payload.get("duration_ms")),
            final_response=_text(payload.get("last_agent_message")),
            ttft_ms=_nonnegative(payload.get("time_to_first_token_ms")),
            root_turn_id=_id(payload.get("root_turn_id")),
        )
        turn["status"] = status
        if turn["duration_ms"] is None:
            turn["duration_ms"] = _elapsed(turn["started_at"], turn["completed_at"])
        if turn is self.active_turn:
            self.active_turn = None

    def tool(self, native, turn, sequence, *, direct_turn=False):
        if native and self.source == "cli_events" and turn:
            key = f"{turn['id']}:tool:{quote(native, safe='')}"
        else:
            key = self.key("tool", native) if native else self.key("tool-ordinal", str(sequence))
        if key not in self.tools:
            self.tools[key] = {
                "id": key, "native_id": native,
                "call_id": None, "session_id": self.session_id, "agent_id": self.agent_id,
                "turn_id": None, "inference_id": None,
                "name": None, "kind": "other", "arguments": None, "result": None,
                "exit_code": None, "parallel_group": None, "output_bytes": None,
                "context_inference_ids": None, "provenance": "native_id" if native else "record",
                "source_type": self.source, **_interval(sequence),
            }
        tool = self.tools[key]
        if turn and (tool["turn_id"] is None or direct_turn):
            tool.update(turn_id=turn["id"],
                        turn_provenance="turn_id" if direct_turn else "recorded_turn_boundary",
                        turn_confidence="direct" if direct_turn else "inferred")
        return tool

    def runtime_tool(self, kind, item, turn, seq, *, event, start=None, end=None, direct_turn=False):
        name, category = EXEC_TOOLS[kind]
        invocation = _obj(item.get("invocation"))
        if kind == "mcp_tool_call":
            server = _id(item.get("server")) or _id(invocation.get("server"))
            mcp_name = _id(item.get("tool")) or _id(invocation.get("tool"))
            if mcp_name:
                name = f"mcp__{server}__{mcp_name}" if server else mcp_name
        elif kind == "collab_tool_call":
            name = _id(item.get("tool")) or name

        native = _id(item.get("call_id")) or _id(item.get("id"))
        if native is None and event == "updated":
            return
        row = self.tool(native, turn, seq, direct_turn=direct_turn)
        _set_observed(row, name=name, kind=category, started_at=start, completed_at=end,
                      call_id=_id(item.get("call_id")), execution_observed=True)
        args = {
            "command_execution": item.get("command"),
            "file_change": item.get("changes"),
            "mcp_tool_call": item.get("arguments", invocation.get("arguments")),
            "collab_tool_call": item.get("prompt"),
            "web_search": item.get("query"),
        }[kind]
        _set_observed(row, arguments=args)
        if event == "started":
            if row["status"] is None:
                row["status"] = "running"
            if row.get("execution_completed") and row["duration_ms"] is None:
                row["duration_ms"] = _elapsed(row["started_at"], row["completed_at"])
            return
        if event == "updated" and row.get("execution_completed"):
            return

        result = item.get("result")
        if kind == "command_execution":
            result = item.get("aggregated_output")
        elif kind == "file_change":
            streams = {key: item[key] for key in ("stdout", "stderr") if key in item}
            result = streams or (item.get("changes") if event == "completed" else None)
        elif kind == "collab_tool_call":
            result = {key: item[key] for key in (
                "receiver_thread_ids", "new_thread_id", "agents_states", "status"
            ) if key in item}
        elif kind == "web_search":
            result = item.get("results")

        status = _id(item.get("status"))
        exit_code = _int(item.get("exit_code"))
        if (
            isinstance(item.get("error"), (str, dict))
            or item.get("success") is False
            or exit_code not in (None, 0)
            or status in {"failed", "error", "rejected"}
            or "Err" in _obj(result)
        ):
            status = "failed"
        elif status in {"declined", "cancelled"}:
            status = "cancelled"
        elif event != "completed":
            status = "running"
        elif status is None and kind != "collab_tool_call":
            status = "completed"
        _set_observed(
            row, status=status, exit_code=exit_code, result=result,
            execution_completed=event == "completed",
            duration_ms=_rust_duration(item.get("duration")),
        )
        if row.get("execution_completed") and row["duration_ms"] is None:
            row["duration_ms"] = _elapsed(row["started_at"], row["completed_at"])

    def compaction(self, payload, turn, sequence, timestamp, *, marker=False):
        row = {
            "id": self.key("compaction", str(sequence)), "turn_id": turn["id"] if turn else None,
            "session_id": self.session_id, "agent_id": self.agent_id, "source_type": self.source,
            **_interval(sequence, start=timestamp, status="completed"),
            "observation_status": "PARTIALLY_OBSERVABLE",
            "provenance": "context_compacted" if marker else "compacted",
            "label": "Context compaction",
        }
        if isinstance(payload.get("replacement_history"), list):
            row["replacement_item_count"] = len(payload["replacement_history"])
        collection = self.compaction_markers if marker else self.compactions
        collection.append(row)

    def output(self):
        # The less detailed protocol marker can accompany the installed checkpoint.
        # Keep marker-only turns, where there is no checkpoint evidence to count instead.
        checkpoint_turns = {row["turn_id"] for row in self.compactions}
        self.compactions.extend(row for row in self.compaction_markers
                                if row["turn_id"] not in checkpoint_turns)
        turns = list(self.turns.values())
        by_turn = defaultdict(list)
        for response in self.responses.values():
            by_turn[response["turn_id"]].append(response)
        for turn in turns:
            responses = by_turn[turn["id"]]
            for number, row in enumerate(responses, 1):
                row["iteration"] = number
            if responses:
                turn.update(inference_count=len(responses), inference_count_scope="observed_responses")
            for field in ("prompt", "final_response"):
                value, truncated = _bounded_text(turn[field])
                turn[field] = value
                if truncated:
                    turn[f"{field}_truncated"] = True
        for row in self.tools.values():
            row["output_bytes"] = _result_size(row["result"])
            if row.get("model_visible_result") == row["result"]:
                row.pop("model_visible_result", None)
            for field in ("arguments", "result", "model_visible_result"):
                if row.get(field) is not None:
                    row[field], truncated = preview(mask(row[field]), EVIDENCE_PREVIEW_BYTES)
                    if truncated:
                        row[f"{field}_truncated"] = True
        if self.source == "cli_events" and (usage := _sum_usage(turns)):
            self.session.update(usage=usage, usage_scope="turn_sum")
        if self.active_turn and self.active_turn["status"] == "running":
            self.session["status"] = "running"
        elif turns and self.source == "cli_events":
            self.session["status"] = turns[-1]["status"]
        elif turns:
            self.session["status"] = "idle"
        self.session.update(
            turn_count=len(turns),
            inference_count=len(self.responses) if self.responses else None,
            tool_count=len(self.tools),
        )
        if self.responses:
            self.session["inference_count_scope"] = "observed_responses"
        edges = [{"source": tool["id"], "target": tool["id"].replace(":tool:", ":tool_result:", 1),
                  "kind": "tool_result", "provenance": "recorded_tool_identifier", "confidence": 1.0}
                 for tool in self.tools.values() if tool["native_id"] and tool["result"] is not None]
        return {
            "session": self.session, "agents": [self.agent], "turns": turns,
            "inferences": list(self.responses.values()), "tools": list(self.tools.values()),
            "compactions": self.compactions, "edges": edges, "events": self.events,
        }


def _model_item(history, payload, turn, sequence, timestamp):
    item_type = payload.get("type")
    if not isinstance(item_type, str):
        return
    if item_type == "message":
        if turn and payload.get("role") == "assistant" and payload.get("phase") == "final_answer":
            _set_observed(turn, final_response=_text(payload.get("content")))
        # A history role of user also covers injected environment context.
        return
    if item_type not in CALL_TYPES and item_type not in OUTPUT_TYPES:
        return
    native = _id(payload.get("call_id"))
    row = history.tool(native or _id(payload.get("id")), turn, sequence,
                       direct_turn=bool(_id(payload.get("turn_id"))))
    _set_observed(row, call_id=native)
    if item_type in CALL_TYPES:
        name = _id(payload.get("name")) or item_type
        if not row.get("execution_observed"):
            _set_observed(row, name=name, kind=_classify(name))
        _set_observed(row, arguments=payload.get("arguments", payload.get("input", payload.get("action"))))
    else:
        value = payload.get("output")
        _set_observed(row, result=value, model_visible_result=value)
        _set_observed(row, result_observed_at=timestamp)
        success = _obj(value).get("success")
        if type(success) is bool and not row.get("execution_completed"):
            row["status"] = "completed" if success else "failed"


def _response_usage(history, payload, turn, sequence, timestamp, row_type):
    response_id = _id(payload.get("response_id"))
    usage = _usage(payload.get("usage", payload.get("token_usage")))
    if row_type == "token_usage_record":
        history.cumulative_usage(
            history.session, _usage(payload.get("thread_token_usage")),
            "token_usage_record.thread_token_usage", sequence, timestamp, preferred=True,
        )
        if turn:
            history.cumulative_usage(
                turn, _usage(payload.get("turn_token_usage")),
                "token_usage_record.turn_token_usage", sequence, timestamp, preferred=True,
            )
    if not response_id:
        return
    key = history.key("response", response_id)
    row = history.responses.setdefault(key, {
        "id": key, "native_id": response_id, "response_id": response_id,
        "session_id": history.session_id, "turn_id": None,
        "agent_id": history.agent_id, "source_type": history.source,
        "observation_status": "PARTIALLY_OBSERVABLE",
        "kind": "observed_response", "label": "Observed response",
        "model": None, "provider": None, "usage": None, "previous_response_id": None,
        "retry_of": None, "ttft_ms": None,
        "provenance": row_type, "source_event_id": f"line:{sequence}",
        "completion_timestamp_source": "persisted_event_timestamp" if timestamp is not None else None,
        **_interval(sequence, end=timestamp, status="completed"),
    })
    _set_observed(row, usage=usage, turn_id=turn["id"] if turn else None)


def _observed_item(history, payload, turn, sequence, event):
    item = _obj(payload.get("item"))
    native = _id(item.get("type"))
    if not native:
        return
    if event == "completed" and turn:
        if native == "UserMessage":
            _set_observed(turn, prompt=_text(item.get("content")))
        elif native == "AgentMessage" and item.get("phase") == "final_answer":
            _set_observed(turn, final_response=_text(item.get("content")))
    kind = {
        "CommandExecution": "command_execution", "FileChange": "file_change",
        "McpToolCall": "mcp_tool_call", "CollabToolCall": "collab_tool_call",
        "WebSearch": "web_search",
    }.get(native, native)
    if kind in EXEC_TOOLS:
        history.runtime_tool(kind, item, turn, sequence, event=event,
                             start=_positive(payload.get("started_at_ms")),
                             end=_positive(payload.get("completed_at_ms")),
                             direct_turn=bool(_id(payload.get("turn_id"))))


def _legacy_tool(history, event_type, payload, turn, sequence):
    stem, sep, edge = event_type.rpartition("_")
    kind = LEGACY_TOOLS.get(stem)
    if not sep or edge not in {"begin", "end"} or kind is None:
        return
    if stem == "collab_agent_spawn":
        payload = {**payload, "tool": "spawn_agent"}
    history.runtime_tool(kind, payload, turn, sequence,
                         event="started" if edge == "begin" else "completed",
                         start=_positive(payload.get("started_at_ms")),
                         end=_positive(payload.get("completed_at_ms")),
                         direct_turn=bool(_id(payload.get("turn_id"))))


def _session_message(history, payload, turn, sequence, timestamp):
    kind = _id(payload.get("type"))
    if kind in {"task_started", "turn_started"}:
        history.start_turn(payload, sequence, timestamp)
    elif kind in {"task_complete", "turn_completed", "turn_aborted"}:
        status = "aborted" if kind == "turn_aborted" else (
            "failed" if payload.get("error") is not None else "completed"
        )
        history.finish_turn(payload, sequence, timestamp, status)
    elif kind in {"item_started", "item_completed"}:
        _observed_item(history, payload, turn, sequence, kind.removeprefix("item_"))
    elif kind == "context_compacted":
        history.compaction(payload, turn, sequence, timestamp, marker=True)
    elif kind == "token_count":
        usage = _usage(_obj(payload.get("info")).get("total_token_usage"))
        history.cumulative_usage(
            history.session, usage, "token_count.total_token_usage", sequence, timestamp,
        )
    elif kind == "raw_response_completed":
        _response_usage(history, payload, turn, sequence, timestamp, kind)
    elif kind == "user_message" and turn:
        _set_observed(turn, prompt=_text(payload.get("message")))
    elif kind == "agent_message" and turn and payload.get("phase") == "final_answer":
        _set_observed(turn, final_response=_text(payload.get("message")))
    elif kind == "error":
        history.notice("error", "Codex error", turn, sequence, timestamp, _text(payload.get("message")))
    elif kind:
        _legacy_tool(history, kind, payload, turn, sequence)


def _session_jsonl(records):
    meta_line = next((row for row in records if row.get("type") == "session_meta"), None)
    meta = _obj(meta_line and meta_line.get("payload"))
    native = _id(meta.get("id"))
    if not native:
        raise ValueError("Session JSONL requires session_meta.payload.id")
    if meta.get("timestamp") is None:
        meta = {**meta, "timestamp": meta_line.get("timestamp")}
    history = _History("session_jsonl", native, native_id=native, meta=meta)
    for sequence, row in enumerate(records, 1):
        payload = _obj(row.get("payload"))
        kind = _id(row.get("type"))
        timestamp = _instant(row.get("timestamp"))
        if kind not in {"turn_context", "token_usage_record", "compacted", "response_item", "event_msg"}:
            continue
        turn = None if (kind == "event_msg" and _id(payload.get("type")) in {"task_started", "turn_started"}) \
            else history.scope(payload, sequence)
        if kind == "turn_context":
            _set_observed(history.session, model=_id(payload.get("model")), project=_id(payload.get("cwd")))
            if turn:
                _set_observed(turn, model=_id(payload.get("model")), root_turn_id=_id(payload.get("root_turn_id")))
        elif kind == "token_usage_record":
            _response_usage(history, payload, turn, sequence, timestamp, kind)
        elif kind == "compacted":
            history.compaction(payload, turn, sequence, timestamp)
        elif kind == "response_item":
            _model_item(history, payload, turn, sequence, timestamp)
        elif kind == "event_msg":
            _session_message(history, payload, turn, sequence, timestamp)
    return history.output()


def _cli_events(path, records):
    identities = {_id(row.get("thread_id")) for row in records if row.get("type") == "thread.started"}
    identities.discard(None)
    if len(identities) != 1:
        raise ValueError("CLI event stream requires thread.started with one distinct thread_id")
    native, = identities
    # Each exec capture has its own sequence and item IDs, even when it resumes a thread.
    capture = sha256(str(path.resolve()).encode()).hexdigest()[:16]
    history = _History("cli_events", f"{native}:{capture}", native_id=native, meta={})
    last_agent_message = None
    for sequence, row in enumerate(records, 1):
        kind = _id(row.get("type"))
        if kind == "turn.started":
            history.start_turn(row, sequence, None)
            last_agent_message = None
        elif kind in {"turn.completed", "turn.failed"}:
            turn = history.active_turn
            if turn is None:
                continue
            if kind == "turn.completed":
                usage = _usage(row.get("usage"))
                turn.update(usage=usage, usage_scope="turn" if usage else "unavailable")
                if last_agent_message is not None:
                    turn.update(final_response=last_agent_message, response_provenance="last_agent_message_before_turn_completed")
            else:
                error = _text(_obj(row.get("error")).get("message"))
                history.notice("error", "Turn failed", turn, sequence, None, error)
            history.finish_turn(row, sequence, None, "completed" if kind == "turn.completed" else "failed")
        elif kind in {"item.started", "item.updated", "item.completed"}:
            item = _obj(row.get("item"))
            item_type = _id(item.get("type"))
            turn = history.active_turn
            if item_type in EXEC_TOOLS:
                history.runtime_tool(item_type, item, turn, sequence, event=kind.split(".")[1])
            elif item_type == "agent_message" and kind == "item.completed":
                last_agent_message = _text(item.get("text"))
            elif item_type == "error" and kind == "item.completed":
                history.notice("error", "Codex error", turn, sequence, None, _text(item.get("message")))
        elif kind == "error":
            history.notice("error", "Stream error", history.active_turn, sequence, None, _text(row.get("message")))
    return history.output()


def fallback(path: Path, records: list[dict], source_type: str) -> dict:
    """Read one Codex history or one exec event stream; unsupported inputs fail closed."""
    records = [row for row in records if isinstance(row, dict)]
    if source_type == "session_jsonl":
        return _session_jsonl(records)
    if source_type == "cli_events":
        return _cli_events(path, records)
    raise ValueError(f"Unsupported fallback source: {source_type}")
