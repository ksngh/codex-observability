"""Project Claude Code's local transcript and documented SDK stream."""
from collections import defaultdict
from hashlib import sha256
from urllib.parse import quote

from .claude_context import ClaudeRequestIndex
from .fallback import _bounded_text, _id, _instant, _interval, _nonnegative, _obj, _result_size, _text
from .payloads import PARTIAL, preview
from .privacy import mask

USAGE_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")


def usage(value):
    uncached, read, written, output = (_nonnegative(_obj(value).get(key)) for key in USAGE_KEYS)
    total = sum((uncached, read, written)) if None not in (uncached, read, written) else None
    return {"input_tokens": total, "cached_input_tokens": read, "cache_write_input_tokens": written,
            "output_tokens": output, "uncached_input_tokens": uncached, "reasoning_tokens": None}


def sum_usage(responses):
    fields = usage({}).keys()
    return {key: sum(known) if (known := [row["usage"][key] for row in responses
                                         if row["usage"][key] is not None]) else None for key in fields}


def tool_kind(name):
    if name.startswith("mcp__"):
        return "mcp"
    if name == "Bash":
        return "shell"
    if name in {"Agent", "Task"}:
        return "subagent"
    if name in {"Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "NotebookEdit"}:
        return "file"
    return "other"


def response_block(block):
    # The dashboard keeps a bounded client-side observation, excluding signatures
    # and opaque media or redacted-thinking bytes.
    return {key: block[key] for key in ("type", "id", "name", "input", "text", "thinking")
            if key in block}


class ClaudeCapture:
    def __init__(self, path, native, source_type, meta):
        self.native = native
        self.source_type = source_type
        self.stream = source_type == "claude_stream"
        suffix = ""
        if self.stream or meta.get("isSidechain") or "subagents" in path.parts:
            suffix = ":" + sha256(str(path).encode()).hexdigest()[:16]
        self.session_id = f"{source_type}:{quote(native, safe='')}{suffix}"
        self.provenance = "claude_sdk_stream" if self.stream else "claude_local_transcript"
        self.session = {"id": self.session_id, "native_id": self.native, "source_type": self.source_type,
                        "surface": "Claude Code", "provider": "anthropic",
                        "project": _id(meta.get("cwd")), "model": _id(meta.get("model")),
                        "cli_version": _id(meta.get("claude_code_version") or meta.get("version")),
                        **_interval(None, start=_instant(meta.get("timestamp")), status="unknown")}
        self.root_agent = self.key("agent", "root")
        self.agents = {self.root_agent: {"id": self.root_agent, "native_id": self.native,
                                        "name": "/root", "parent_agent_id": None}}
        self.turns = {}
        self.active = None
        self.row_turns = {}
        self.responses = {}
        self.block_sets = defaultdict(dict)
        self.stream_response = {}
        self.tools = {}
        self.compactions = []
        self.events = []
        self.edges = []
        self.reported_usage = None
        self.request_refs = {}

    def key(self, kind, key):
        return f"{self.session_id}:{kind}:{quote(str(key), safe='')}"

    def link(self, source, target, kind, provenance):
        self.edges.append({"source": source, "target": target, "kind": kind,
                           "provenance": provenance, "confidence": 1.0})

    def create_turn(self, row, seq, timestamp, prompt):
        native = _id(row.get("uuid")) or f"observed-boundary-{seq}"
        turn = {"id": self.key("turn", native), "native_id": native, "agent_id": self.root_agent,
                "session_id": self.session_id, "source_type": self.source_type,
                "prompt": prompt, "final_response": None, "provenance": self.provenance,
                **_interval(seq, start=timestamp, status="running")}
        self.turns[turn["id"]] = turn
        self.active = turn
        return turn

    def finish(self, turn, timestamp, status, duration=None, result=None):
        if turn is None:
            return
        if result:
            turn["final_response"] = result
        turn["status"] = status
        turn["completed_at"] = timestamp
        if duration is None and timestamp is not None and turn["started_at"] is not None:
            duration = _nonnegative(timestamp - turn["started_at"])
        turn["duration_ms"] = duration

    def agent(self, parent_call):
        if not parent_call:
            return self.root_agent
        aid = self.key("agent", parent_call)
        if aid not in self.agents:
            tool = self.tools.get(self.key("tool", parent_call), {})
            self.agents[aid] = {"id": aid, "native_id": parent_call,
                                "name": "Subagent from " + (tool.get("name") or "tool call"),
                                "parent_agent_id": tool.get("agent_id"), "provenance": "parent_tool_use_id"}
        return aid

    def tool(self, native, agent, turn, seq):
        key = self.key("tool", native)
        return self.tools.setdefault(key, {
            "id": key, "native_id": native, "call_id": native, "name": None, "kind": "other",
            "agent_id": agent, "turn_id": turn["id"] if turn else None, "inference_id": None,
            "arguments": None, "result": None, "exit_code": None, "context_inference_ids": None,
            "parallel_group": None, "provenance": "tool_use_id", "source_type": self.source_type,
            **_interval(seq, status="unknown"),
        })

    def observed_assistant(self, message, agent, turn, seq, timestamp, *, streaming=False):
        native = _id(message.get("id"))
        model = _id(message.get("model"))
        if not native or model == "<synthetic>":
            return None
        key = self.key("response", native)
        observation = self.responses.setdefault(key, {
            "id": key, "native_id": native, "response_id": native, "agent_id": agent,
            "session_id": self.session_id, "turn_id": turn["id"] if turn else None,
            "source_type": self.source_type, "kind": "observed_response",
            "observation_status": PARTIAL, "provider": "anthropic", "model": model,
            "usage": usage({}), "ttft_ms": None, "provenance": self.provenance, **_interval(seq),
        })
        if model:
            observation["model"] = model
            if agent == self.root_agent:
                self.session["model"] = model
        if streaming and observation["status"] is None:
            observation.update(status="running", started_at=timestamp)
        elif not streaming:
            observation.update(status="completed", completed_at=timestamp)
        self.apply_usage(observation, message.get("usage"))

        content = message.get("content")
        blocks = [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []
        duplicate_counts = defaultdict(int)
        for block in blocks:
            projected = response_block(block)
            serialized = repr(projected)
            duplicate_counts[serialized] += 1
            block_key = block.get("id") or (serialized, duplicate_counts[serialized])
            self.block_sets[key][block_key] = projected
            if block.get("type") not in {"tool_use", "server_tool_use"} or not _id(block.get("id")):
                continue
            tool = self.tool(block["id"], agent, turn, seq)
            name = _id(block.get("name")) or "Tool"
            if not tool["inference_id"]:
                self.link(key, tool["id"], "invoked", "message.id and content.tool_use.id")
            tool.update(name=name, kind=tool_kind(name), arguments=block.get("input"),
                        agent_id=agent, inference_id=key)
        if turn and agent == self.root_agent and message.get("stop_reason") in {"end_turn", "stop_sequence"}:
            text = _text([block for block in self.block_sets[key].values() if block.get("type") == "text"])
            if text:
                self.finish(turn, timestamp, "completed", result=text)
        return observation

    def apply_usage(self, observed, native_usage):
        current = observed.get("_native_usage", {})
        for key in USAGE_KEYS:
            value = _nonnegative(_obj(native_usage).get(key))
            if value is not None:
                current[key] = max(current.get(key, 0), value)
        observed["_native_usage"] = current
        observed["usage"] = usage(current)

    def on_user(self, row, message, agent, turn, seq, timestamp):
        body = message.get("content")
        blocks = body if isinstance(body, list) else []
        results = [part for part in blocks if isinstance(part, dict) and part.get("type") == "tool_result"]
        text = _text(body)
        if agent == self.root_agent and text and not results and not any(
            row.get(key) for key in ("isMeta", "isSynthetic", "isReplay", "isCompactSummary")
        ):
            turn = self.create_turn(row, seq, timestamp, text)
        for part in results:
            native = _id(part.get("tool_use_id"))
            if native:
                tool = self.tool(native, agent, turn, seq)
                if tool["result"] is None:
                    self.link(tool["id"], self.key("tool_result", native), "tool_result", "tool_result.tool_use_id")
                tool["result"] = part.get("content")
                tool["completed_at"] = timestamp
                if part.get("is_error") is True:
                    tool["status"] = "failed"
                elif part.get("is_error") is False:
                    tool["status"] = "completed"
        return turn

    def observe(self, row, seq):
        timestamp = _instant(row.get("timestamp"))
        kind, subtype = row.get("type"), row.get("subtype")
        parent = _id(row.get("parent_tool_use_id"))
        agent = self.agent(parent)
        parent_row = _id(row.get("parentUuid"))
        turn = self.row_turns.get(parent_row) or self.active
        msg = _obj(row.get("message"))
        if kind == "user":
            turn = self.on_user(row, msg, agent, turn, seq, timestamp)
        if self.stream and turn is None and kind in {"assistant", "stream_event", "result"}:
            # Headless standard output does not necessarily echo the user prompt.
            turn = self.create_turn(row, seq, timestamp, None)
        if kind == "assistant" and not row.get("isApiErrorMessage"):
            response = self.observed_assistant(msg, agent, turn, seq, timestamp)
            if response and (reference := _id(row.get("requestRef"))):
                self.request_refs[response["id"]] = reference
        elif kind == "stream_event":
            event = _obj(row.get("event"))
            if event.get("type") == "message_start":
                self.stream_response[agent] = self.observed_assistant(
                    _obj(event.get("message")), agent, turn, seq, timestamp, streaming=True)
            elif (response := self.stream_response.get(agent)):
                if event.get("type") == "message_delta":
                    self.apply_usage(response, event.get("usage"))
                elif event.get("type") == "message_stop":
                    response.update(status="completed", completed_at=timestamp)
                    self.stream_response.pop(agent, None)
        elif kind == "system" and subtype in {"compact_boundary", "api_retry"}:
            target = self.compactions if subtype == "compact_boundary" else self.events
            target.append({"id": self.key(subtype, _id(row.get("uuid")) or seq),
                           "kind": "compaction" if subtype == "compact_boundary" else "retry",
                           "label": "Context compaction" if subtype == "compact_boundary" else "API retry",
                           "turn_id": turn["id"] if turn else None, "agent_id": agent,
                           **_interval(seq, start=timestamp, status="observed"),
                           "details": {key: row[key] for key in
                                       ("compactMetadata", "compact_metadata", "attempt", "max_retries",
                                        "retry_delay_ms", "error_status", "error") if key in row}})
        elif self.stream and kind == "result":
            result = _text(row.get("result"))
            status = "failed" if row.get("is_error") or subtype not in {None, "success"} else "completed"
            elapsed = _nonnegative(row.get("duration_ms"))
            self.finish(turn, timestamp, status, duration=elapsed, result=result)
            self.session.update(status=status, duration_ms=elapsed, completed_at=timestamp)
            if isinstance(row.get("usage"), dict):
                self.reported_usage = usage(row["usage"])
        if turn and (row_id := _id(row.get("uuid"))):
            self.row_turns[row_id] = turn

    def document(self, requests):
        numbered = defaultdict(int)
        for row in self.responses.values():
            del row["_native_usage"]
            numbered[row["turn_id"]] += 1
            row["iteration"] = numbered[row["turn_id"]]
            if reference := self.request_refs.get(row["id"]):
                row["recorded_request_id"] = reference
                rebuilt = requests.get(reference) if requests else None
                if rebuilt:
                    view, tool_results = rebuilt
                    row["_context"] = {"reconstructed": view}
                    for native in sorted(tool_results):
                        if (tool := self.tools.get(self.key("tool", native))) and tool["result"] is not None:
                            users = tool["context_inference_ids"] or []
                            tool["context_inference_ids"] = [*users, row["id"]]
                            self.link(self.key("tool_result", native), row["id"], "result_in_context",
                                      "claude_request_blob.tool_use_id")
            blocks = list(self.block_sets[row["id"]].values())
            if blocks:
                data = {"id": row["native_id"], "model": row["model"], "content": blocks, "usage": row["usage"]}
                shown, bounded = preview(mask(data))
                row["_recorded_response"] = {"data": shown, "truncated_preview": bounded}
        for tool in self.tools.values():
            tool["output_bytes"] = _result_size(tool["result"])
            for field in ("arguments", "result"):
                tool[field] = preview(mask(tool[field]), 16 * 1024)[0]
        for turn in self.turns.values():
            for field in ("prompt", "final_response"):
                turn[field] = _bounded_text(turn[field])[0]
        for agent in self.agents.values():
            parent = self.tools.get(self.key("tool", agent["native_id"]))
            if agent["id"] != self.root_agent and parent:
                agent["parent_agent_id"] = parent["agent_id"]
                self.link(parent["id"], agent["id"], "spawn_agent", "parent_tool_use_id")
        if self.session["status"] == "unknown" and self.active:
            self.session["status"] = self.active["status"]
        observed = list(self.responses.values())
        self.session.update(turn_count=len(self.turns), tool_count=len(self.tools),
                            inference_count=len(observed) or None, inference_count_scope="observed_responses",
                            usage=self.reported_usage or sum_usage(observed),
                            usage_scope="run_reported" if self.reported_usage else "per_call")
        return {"session": self.session, "agents": list(self.agents.values()),
                "turns": list(self.turns.values()), "inferences": observed,
                "tools": list(self.tools.values()), "compactions": self.compactions,
                "events": self.events, "edges": self.edges}


def normalize_claude(path, records, source_type):
    identity_field = "session_id" if source_type == "claude_stream" else "sessionId"
    ids = {_id(row.get(identity_field)) for row in records} - {None}
    if len(ids) != 1:
        raise ValueError("Claude capture requires exactly one observed session ID.")
    native = ids.pop()
    meta = next((row for row in records if row.get("type") == "system" and row.get("subtype") == "init"), None)
    if meta is None:
        meta = next(row for row in records if row.get(identity_field) == native)
    capture = ClaudeCapture(path, native, source_type, meta)
    for seq, row in enumerate(records, 1):
        capture.observe(row, seq)
    return capture.document(ClaudeRequestIndex(records) if source_type == "claude_transcript" else None)
