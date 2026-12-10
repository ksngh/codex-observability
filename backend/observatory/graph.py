"""Build the per-turn view from normalized evidence."""
def time_key(row):
    observed = row.get("started_at")
    if observed is None:
        observed = row.get("completed_at")
    return (observed is None, observed or 0,
            row.get("sequence_number") or 0, row["id"])


def public(row):
    return {key: value for key, value in row.items() if not key.startswith("_")}


def timeline(document, turn):
    sid, native = turn["session_id"], turn["native_id"]
    items = []

    def marker(kind, label, text, timestamp):
        items.append({"id": f"{sid}:{kind}:{native}", "kind": kind, "label": label,
                      "started_at": timestamp, "completed_at": timestamp, "duration_ms": None,
                      "details": {"text": text}})

    if turn.get("prompt"):
        marker("prompt", "User prompt", turn["prompt"], turn.get("started_at"))
    for row in document["inferences"]:
        if row["turn_id"] != turn["id"]:
            continue
        if row.get("kind") == "observed_response":
            label = f'Observed response #{row.get("iteration") or "?"}'
        else:
            label = f'LLM call #{row.get("iteration") or "?"}'
        items.append({**public(row), "kind": "inference", "label": label, "details": public(row)})
    for row in document["tools"]:
        if row.get("turn_id") != turn["id"]:
            continue
        details = public(row)
        items.append({key: value for key, value in row.items() if key not in {"arguments", "result"}} |
                     {"kind": "tool", "label": row.get("name") or "Tool", "details": details})
        result_id = row["id"].replace(":tool:", ":tool_result:", 1)
        if result_id != row["id"] and (row.get("completed_at") is not None or row.get("result") is not None):
            result_time = row.get("completed_at") or row.get("result_observed_at")
            items.append({"id": result_id, "kind": "tool_result",
                          "label": f'{row.get("name") or "Tool"} result', "tool_id": row["id"],
                          "started_at": result_time, "completed_at": result_time,
                          "duration_ms": None, "details": details, "status": row.get("status")})
    if turn.get("final_response"):
        marker("final", "Final response", turn["final_response"], turn.get("completed_at"))
    items.extend(public(row) for key in ("compactions", "events") for row in document[key]
                 if row.get("turn_id") == turn["id"])
    node_ids = {item["id"] for item in items}
    agents = {agent["id"]: agent for agent in document["agents"]}
    adjacent = {edge[endpoint] for edge in document["edges"] for endpoint, opposite in
                [("source", "target"), ("target", "source")] if edge[opposite] in node_ids}
    own_agent = agents.get(turn.get("agent_id"), {})
    if own_agent.get("parent_agent_id"):
        adjacent.update((own_agent["id"], own_agent["parent_agent_id"]))
    elif adjacent.intersection(agents):
        adjacent.add(turn.get("agent_id"))
    for agent_id in sorted(adjacent.intersection(agents)):
        agent = agents[agent_id]
        linked_turns = [{"id": row["id"], "native_id": row["native_id"]}
                        for row in document["turns"] if row.get("agent_id") == agent_id]
        items.append({**agent, "kind": "agent", "label": agent.get("name") or "Agent",
                      "details": {**agent, "turns": linked_turns}})
    return sorted(items, key=time_key)


def graph(document, turn):
    items = timeline(document, turn)
    ids = {item["id"] for item in items}
    links = [edge for edge in document["edges"] if edge["source"] in ids and edge["target"] in ids]
    return {"nodes": items, "edges": links}
