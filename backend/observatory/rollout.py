"""Normalize the Codex v3 reduced graph while preserving its identifier links."""
import json
from collections import defaultdict

import zstandard

from .context import continuation, input_rows, snapshot
from .payloads import DIRECT, PARTIAL, UNAVAILABLE, PayloadError, PayloadReader, preview
from .privacy import mask

TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")


def interval(window):
    start, end = window.get("started_at_unix_ms"), window.get("ended_at_unix_ms")
    return {"started_at": start, "completed_at": end, "status": window.get("status"),
            "sequence_number": window.get("started_seq"),
            "duration_ms": end - start if start is not None and end is not None and end >= start else None}


def result_usage(payload):
    usage = payload if isinstance(payload, dict) else {}
    return {key: usage.get("reasoning_output_tokens" if key == "reasoning_tokens" else key)
            for key in TOKEN_FIELDS}


def total_usage(rows):
    totals = {}
    for key in TOKEN_FIELDS:
        values = [row["usage"][key] for row in rows if row["usage"].get(key) is not None]
        totals[key] = sum(values) if values else None
    return totals


def overlap_groups(tools, edges):
    """Record wall-clock overlap groups of sibling dispatches."""
    incoming = {e["target"]: e["source"] for e in edges
                if e["kind"] in {"invoked", "nested_tool"}}
    siblings = defaultdict(list)
    for tool in tools:
        if tool["id"] in incoming and tool["duration_ms"] not in (None, 0):
            siblings[incoming[tool["id"]]].append(tool)
    for parent, rows in siblings.items():
        cluster = []
        stop = -1
        for row in sorted(rows, key=lambda item: item["started_at"]):
            if row["started_at"] >= stop:
                cluster = []
            cluster.append(row)
            stop = max(item["completed_at"] for item in cluster)
            if len(cluster) == 2:
                cluster[0]["parallel_group"] = f'{parent}:parallel:{cluster[0]["native_id"]}'
                cluster[0]["parallel_group_provenance"] = "overlapping sibling execution intervals"
            if len(cluster) > 1:
                row["parallel_group"] = cluster[0]["parallel_group"]
                row["parallel_group_provenance"] = "overlapping sibling execution intervals"


def normalize(state, bundle, events):
    if state.get("schema_version") != 3:
        raise ValueError("Unsupported reduced trace schema. Expected v3.")
    reader = PayloadReader(bundle)
    trace = state["trace_id"]
    root = state["root_thread_id"]
    session_id = f"rollout_trace:{trace}"
    turns, agents, inferences, tools, compactions, auxiliary, edges = ([] for _ in range(7))
    references = state["raw_payloads"]
    conversations = state["conversation_items"]
    by_turn = defaultdict(list)

    def scoped(kind, identifier):
        return f"{session_id}:{kind}:{identifier}" if identifier is not None else None

    def connect(source, target, kind, provenance="reduced_trace", confidence=1.0, **detail):
        if source and target:
            edges.append({"source": source, "target": target, "kind": kind,
                          "provenance": provenance, "confidence": confidence, **detail})

    def observed(ref):
        if not ref:
            return None, ["Payload was not captured"]
        try:
            data, _, missing = reader.decode(ref)
            return data, [f"Payload {gap['id']} {gap['status']}" for gap in missing]
        except (OSError, ValueError, zstandard.ZstdError, RecursionError, TypeError):
            return None, ["Payload could not be decoded"]

    def message(row):
        values = [part.get("text") for part in row.get("body", {}).get("parts", [])
                  if part.get("type") == "text" and part.get("text")]
        return "\n".join(values) or None

    project = None
    completed_turns = {}
    for event in events:
        data = event["payload"]
        if data["type"] == "thread_started" and data.get("thread_id") == root:
            metadata, _ = observed(data.get("metadata_payload"))
            if isinstance(metadata, dict):
                project = metadata.get("cwd")
        elif data["type"] == "protocol_event_observed" and data.get("event_type") == "turn_complete":
            completion, _ = observed(data.get("event_payload"))
            if isinstance(completion, dict):
                completed_turns[completion.get("turn_id")] = completion

    for native, agent in state["threads"].items():
        origin = agent.get("origin") or {}
        agents.append({"id": scoped("agent", native), "native_id": native,
                       "name": agent.get("agent_path"), "nickname": agent.get("nickname"),
                       "parent_agent_id": scoped("agent", origin.get("parent_thread_id")),
                       "origin": origin, "model": agent.get("default_model"),
                       **interval(agent["execution"])})
    for item in conversations.values():
        by_turn[item.get("codex_turn_id")].append(item)
    prompts = {}
    finals = {}
    for native, turn in state["codex_turns"].items():
        tid = scoped("turn", native)
        user_items = [conversations[i] for i in turn["input_item_ids"]
                      if i in conversations and conversations[i].get("role") == "user"]
        text = "\n".join(filter(None, map(message, user_items))) or None
        prompt = user_items[-1] if user_items else None
        if prompt is not None:
            prompts[native] = prompt
        final_items = [item for item in by_turn[native] if item.get("channel") == "final"
                       and item.get("role") == "assistant" and item.get("kind") == "message"]
        final = max(final_items, key=lambda i: i.get("accepted_seq") or -1) if final_items else None
        if final:
            finals[native] = final
        completion = completed_turns.get(native, {})
        turns.append({"id": tid, "native_id": native, "session_id": session_id,
                      "agent_id": scoped("agent", turn["thread_id"]), "prompt": text,
                      "prompt_provenance": "reduced_trace.input_item_ids" if prompt else None,
                      "final_response": message(final) if final else completion.get("last_agent_message"),
                      "ttft_ms": completion.get("time_to_first_token_ms"),
                      "source_type": "rollout_trace", **interval(turn["execution"])})

    turn_records = {turn["native_id"]: turn for turn in turns}
    ordered = sorted(state["inference_calls"].items(),
                     key=lambda pair: pair[1]["execution"]["started_seq"])
    chains = {}
    iterations = defaultdict(int)
    response_owners = {}
    response_item_producers = defaultdict(set)
    inference_tools = {}
    request_item_users = defaultdict(list)
    last_attempt = {}
    for native, call in ordered:
        turn = call["codex_turn_id"]
        agent_id = scoped("agent", call["thread_id"])
        iid = scoped("inference", native)
        iterations[(turn, agent_id)] += 1
        payloads = {name: references.get(call.get(field)) for name, field in {
            "prepared-prompt": "prepared_prompt_payload_id", "request": "raw_request_payload_id",
            "response": "raw_response_payload_id",
        }.items()}
        prepared, p_gaps = observed(payloads["prepared-prompt"])
        wire, w_gaps = observed(payloads["request"])
        response, r_gaps = observed(payloads["response"])
        row = {
            "id": iid, "native_id": native, "session_id": session_id,
            "turn_id": scoped("turn", turn), "agent_id": agent_id, "source_type": "rollout_trace",
            "observation_status": DIRECT, "kind": "inference", "model": call.get("model"),
            "provider": call.get("provider_name"), "iteration": iterations[(turn, agent_id)],
            "previous_response_id": wire.get("previous_response_id") if isinstance(wire, dict) else None,
            "response_id": call.get("response_id"), "usage": result_usage(call.get("usage")),
            "ttft_ms": None, "retry_of": None, "upstream_request_id": call.get("upstream_request_id"),
            **interval(call["execution"]), "_payloads": payloads,
            "_availability": {kind: value is not None for kind, value in
                              (("prepared-prompt", prepared), ("request", wire), ("response", response))},
        }
        parent = response_owners.get((agent_id, row["previous_response_id"]))
        row["parent_inference_id"] = parent
        connect(parent, iid, "previous_response", "wire.previous_response_id")
        if row["response_id"]:
            response_owners[agent_id, row["response_id"]] = iid
        user_ids = set()
        if isinstance(prepared, dict):
            for item in input_rows(prepared):
                if not isinstance(item, dict) or item.get("role") != "user":
                    continue
                metadata = item.get("internal_chat_message_metadata_passthrough")
                if isinstance(metadata, dict) and metadata.get("turn_id") == turn and any(
                    isinstance(kind, str) and kind.startswith("user.")
                    for kind in (metadata.get("content_item_kinds") or [])
                ):
                    user_ids.add(item.get("id"))
        if turn not in prompts and user_ids and turn in turn_records:
            prompt_items = [item for item in by_turn[turn] if item.get("responses_item_id") in user_ids]
            if prompt_items:
                prompt_items.sort(key=lambda item: item.get("accepted_seq") or -1)
                prompts[turn] = prompt_items[-1]
                turn_records[turn]["prompt"] = "\n".join(filter(None, map(message, prompt_items))) or None
                turn_records[turn]["prompt_provenance"] = "prepared_prompt.user_content_metadata"
        if turn in prompts and prompts[turn].get("responses_item_id"):
            user_ids.add(prompts[turn]["responses_item_id"])
        if isinstance(wire, dict):
            reconstructed, gaps = continuation(chains, row, response if isinstance(response, dict) else {}, wire)
            gaps = w_gaps + gaps
            if row["response_id"] and (w_gaps or r_gaps):
                chains[agent_id, row["response_id"]][2].extend(w_gaps + r_gaps)
        else:
            reconstructed, gaps = None, w_gaps
        row["_context"] = {"prepared": snapshot(prepared, "prepared", user_ids, p_gaps),
                           "wire": snapshot(wire, "wire", user_ids, w_gaps),
                           "reconstructed": snapshot(reconstructed, "reconstructed", user_ids, gaps)}
        attempt_key = (turn, agent_id, row["model"], row["provider"])
        previous = last_attempt.get(attempt_key)
        context_items = row["_context"]["prepared"]["items"]
        signature = tuple(item["fingerprint"] for item in context_items) if not p_gaps else ()
        if (previous and previous["status"] == "failed" and not previous["response_id"]
                and signature and signature == previous["_attempt_signature"]
                and row["previous_response_id"] == previous["previous_response_id"]):
            row["retry_of"] = previous["id"]
            row["retry_provenance"] = "failed attempt with identical prepared context and continuation reference"
            connect(previous["id"], iid, "possible_retry", "matching_failed_attempt", 0.7)
        last_attempt[attempt_key] = {**row, "_attempt_signature": signature}
        inferences.append(row)
        request_items = set(call["request_item_ids"])
        for item in request_items:
            request_item_users[item].append(iid)
        if prompts.get(turn, {}).get("item_id") in request_items:
            connect(scoped("prompt", turn), iid, "prompt_in_context")
        if finals.get(turn, {}).get("item_id") in call["response_item_ids"]:
            connect(iid, scoped("final", turn), "final_response")
        for item in call["response_item_ids"]:
            response_item_producers[item].add(iid)
        for tool in call["tool_call_ids_started_by_response"]:
            inference_tools[tool] = iid
            connect(iid, scoped("tool", tool), "invoked")

    # An inference's explicit tool list identifies model calls; cell membership
    # identifies runtime children even when they have no model-visible call ID.
    for native, tool in state["tool_calls"].items():
        if native in inference_tools:
            continue
        producers = {iid for item in tool["model_visible_call_item_ids"]
                     for iid in response_item_producers[item]}
        if len(producers) == 1:
            inference_tools[native] = next(iter(producers))
            connect(inference_tools[native], scoped("tool", native), "invoked", "model_visible_call_item_ids")
    cell_owners = {tool.get("started_code_cell_id"): native
                   for native, tool in state["tool_calls"].items() if tool.get("started_code_cell_id")}
    cell_outputs = {}
    for cell_id, cell in state["code_cells"].items():
        outer = cell_owners.get(cell_id)
        for tool in cell["nested_tool_call_ids"]:
            cell_outputs[tool] = cell.get("output_item_ids", [])
            if outer:
                parent_inference = inference_tools.get(outer)
                if parent_inference:
                    inference_tools[tool] = parent_inference
                connect(scoped("tool", outer), scoped("tool", tool), "nested_tool")

    for native, tool in state["tool_calls"].items():
        tid = scoped("tool", native)
        terminal = state["terminal_operations"].get(tool.get("terminal_operation_id"), {})
        kind = tool["kind"].get("type")
        name = tool["kind"].get("name") or tool["kind"].get("tool_name") or kind
        summary = tool.get("summary", {})
        recorded_result = terminal.get("result") or {}
        invocation, _ = observed(references.get(tool.get("raw_invocation_payload_id")))
        result, _ = observed(references.get(tool.get("raw_result_payload_id")))
        arguments = invocation if invocation is not None else terminal.get("request", summary.get("input_preview"))
        output = result if result is not None else recorded_result or summary.get("output_preview")
        shown, truncated = preview(mask(output), 16 * 1024)
        output_items = tool.get("model_visible_output_item_ids", [])
        result_users = dict.fromkeys(iid for item in output_items for iid in request_item_users[item])
        cell_users = dict.fromkeys(iid for item in cell_outputs.get(native, []) for iid in request_item_users[item])
        exit_code = recorded_result.get("exit_code")
        tools.append({"id": tid, "native_id": native, "name": name, "kind": kind,
                      "turn_id": scoped("turn", tool.get("started_by_codex_turn_id")),
                      "agent_id": scoped("agent", tool["thread_id"]), "inference_id": inference_tools.get(native),
                      "call_id": tool.get("model_visible_call_id"), "mcp_call_id": tool.get("mcp_call_id"),
                      "arguments": preview(mask(arguments), 16 * 1024)[0], "result": shown,
                      "exit_code": exit_code, "parallel_group": None, "provenance": "reduced_trace",
                      "output_bytes": len(json.dumps(output, ensure_ascii=False).encode()) if output is not None else None,
                      "output_size_scope": "serialized_observation", "result_preview_truncated": truncated,
                      "context_inference_ids": list(result_users),
                      "cell_context_inference_ids": list(cell_users),
                      "requester": tool["requester"].get("type"), **interval(tool["execution"])})
        if tool["execution"].get("ended_at_unix_ms") is not None:
            rid = scoped("tool_result", native)
            connect(tid, rid, "tool_result")
            for iid in result_users:
                connect(rid, iid, "result_in_context")
    overlap_groups(tools, edges)

    for native, checkpoint in state["compactions"].items():
        cid = scoped("compaction", native)
        compactions.append({"id": cid, "kind": "compaction", "label": "Context checkpoint",
                            "turn_id": scoped("turn", checkpoint["codex_turn_id"]),
                            "agent_id": scoped("agent", checkpoint["thread_id"]),
                            "started_at": checkpoint["installed_at_unix_ms"], "duration_ms": None,
                            "sequence_number": checkpoint.get("installed_seq"),
                            "details": {label: [{"id": key, "item": conversations.get(key)}
                                               for key in checkpoint[field]]
                                        for label, field in (("before", "input_item_ids"),
                                                             ("after", "replacement_item_ids"))}})
        for request in checkpoint["request_ids"]:
            connect(scoped("compaction_request", request), cid, "checkpoint_installed")

    for native, call in state["compaction_requests"].items():
        cid = scoped("compaction_request", native)
        auxiliary.append({"id": cid, "kind": "compaction_request", "label": "Compaction request",
                          "turn_id": scoped("turn", call["codex_turn_id"]),
                          "agent_id": scoped("agent", call["thread_id"]), **interval(call["execution"]),
                          "source_type": "rollout_trace", "_payloads": {
                              name: references.get(call.get(f"raw_{name}_payload_id"))
                              for name in ("request", "response")},
                          "details": {"model": call["model"], "provider": call["provider_name"],
                                      "request_observed": bool(call.get("raw_request_payload_id")),
                                      "response_observed": bool(call.get("raw_response_payload_id"))}})

    def interaction_node(anchor):
        kind = anchor.get("type")
        if kind == "tool_call":
            return scoped("tool", anchor.get("tool_call_id"))
        if kind == "thread":
            return scoped("agent", anchor.get("thread_id"))
        if kind == "conversation_item":
            return scoped("agent", conversations.get(anchor.get("item_id"), {}).get("thread_id"))
        return None

    for link in state["interaction_edges"].values():
        source, target = link["source"], link["target"]
        connect(interaction_node(source), interaction_node(target), link["kind"],
                "reduced_trace.interaction_edges", source_anchor=source, target_anchor=target)
    for agent in agents:
        if agent["parent_agent_id"]:
            connect(agent["parent_agent_id"], agent["id"], "parent_agent")

    raw_events = [{"seq": event["seq"], "kind": event["payload"]["type"], "timestamp": event["wall_time_unix_ms"],
                   "agent_id": scoped("agent", event.get("thread_id")),
                   "turn_id": scoped("turn", event.get("codex_turn_id"))} for event in events]
    return {
        "session": {"id": session_id, "native_id": root, "trace_id": trace,
                    "rollout_id": state["rollout_id"], "project": project,
                    "model": state["threads"].get(root, {}).get("default_model"),
                    "source_type": "rollout_trace", **interval({
                        "started_at_unix_ms": state["started_at_unix_ms"],
                        "ended_at_unix_ms": state.get("ended_at_unix_ms"), "status": state["status"],
                    }), "recording_status": state["recording_status"],
                    "turn_count": len(turns), "inference_count": len(inferences),
                    "inference_count_scope": "observed_attempts", "usage_scope": "per_call",
                    "compaction_request_count": len(auxiliary), "tool_count": len(tools),
                    "usage": total_usage(inferences)},
        "agents": agents, "turns": turns, "inferences": inferences, "tools": tools,
        "compactions": compactions, "events": auxiliary, "trace_events": raw_events, "edges": edges,
    }
