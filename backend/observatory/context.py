"""Context classification, continuation reconstruction, and structural diff."""
import hashlib
import json
from collections import Counter

from .payloads import DIRECT, PARTIAL, RECONSTRUCTED, UNAVAILABLE, preview
from .privacy import mask


def _category(row, user_ids, content_kind=None):
    kind, role = row.get("type"), row.get("role")
    metadata = row.get("internal_chat_message_metadata_passthrough")
    origin = (metadata or {}).get("source") if isinstance(metadata, dict) else None
    content = row.get("content")
    text = " ".join(x.get("text", "") for x in (content if isinstance(content, list) else [])
                    if isinstance(x, dict) and isinstance(x.get("text"), str))
    if origin in ("agents_md", "project_instructions") or content_kind in (
        "project_doc.instructions", "agents_md.instructions"
    ):
        return "AGENTS.md", "metadata"
    if isinstance(content_kind, str) and content_kind.startswith(("host_skills.", "skills.")):
        return "Skills", "metadata"
    if origin in ("skills", "skill_instructions"):
        return "Skills", "metadata"
    if isinstance(content_kind, str) and content_kind.startswith("tools."):
        return "Tool Definitions", "metadata"
    if content_kind == "environments.environment_context":
        return "Other Context", "metadata"
    if role in {"user", "developer"}:
        if "AGENTS.md instructions for" in text:
            return "AGENTS.md", "heuristic"
        if "<skill>" in text or "<skills_instructions>" in text:
            return "Skills", "heuristic"
    if kind in {"compaction", "compaction_summary", "context_compaction"}:
        return "Compacted Context", "metadata"
    if kind in {"tool_search_output", "additional_tools"}:
        return "Tool Definitions", "metadata"
    if isinstance(kind, str) and kind.endswith("_output"):
        return "Tool Results", "metadata"
    if role in {"system", "developer"}:
        return f"{role.title()} Instructions", "metadata"
    if role == "user" and row.get("id") in user_ids:
        return "User Prompt", "metadata"
    if role in {"user", "assistant", "tool"} or kind in {
        "reasoning", "function_call", "custom_tool_call", "tool_search_call"
    }:
        return "Conversation History", "metadata"
    return "Other Context", "unclassified"


def input_rows(payload):
    value = payload.get("input")
    if isinstance(value, str):
        return [{"type": "message", "role": "user", "content": [{"text": value}]}]
    return value if isinstance(value, list) else []


def continuation(chain, row, response, wire):
    """Accumulate the captured input/output along a same-thread response chain."""
    gaps = []
    parent = row.get("previous_response_id")
    payload = dict(wire)
    current = input_rows(wire)
    if parent:
        previous = chain.get((row["agent_id"], parent))
        if previous is None:
            gaps.append(f"Previous response {parent} was not captured in this thread")
        else:
            earlier, outputs, previous_gaps = previous
            gaps.extend(previous_gaps)
            inherited = {key: earlier[key] for key in ("instructions", "tools") if key in earlier}
            payload = {**inherited, **wire}
            current = [*input_rows(earlier), *outputs, *current]
    payload["input"] = current
    outputs = response.get("output_items", response.get("output"))
    if row.get("response_id"):
        downstream = gaps + ([] if isinstance(outputs, list) else ["Prior output items were absent"])
        chain[row["agent_id"], row["response_id"]] = (
            payload, outputs if isinstance(outputs, list) else [], downstream,
        )
    return payload, gaps


def snapshot(payload, view, user_ids, gaps=None):
    gaps = list(gaps or [])
    if not isinstance(payload, dict):
        return {"status": UNAVAILABLE, "view": view, "items": [],
                "gaps": gaps or ["Context payload was not captured"]}
    items = []
    duplicates = Counter()

    def append(identifier, category, value, provenance):
        duplicates[identifier] += 1
        if duplicates[identifier] > 1:
            identifier += f"#{duplicates[identifier]}"
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
        shown, truncated = preview(mask(value), 16 * 1024)
        items.append({"id": identifier, "category": category, "value": shown,
                      "bytes": len(encoded), "provenance": provenance,
                      "fingerprint": hashlib.sha256(encoded).hexdigest(),
                      "preview_truncated": truncated})

    for key in ("base_instructions", "instructions"):
        if payload.get(key) is not None:
            append(key, "System Instructions", payload[key], "metadata")
    for row in input_rows(payload):
        if not isinstance(row, dict):
            append("input", "Other Context", row, "unclassified")
            continue
        content = row.get("content")
        metadata = row.get("internal_chat_message_metadata_passthrough")
        kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
        categorized = isinstance(kinds, list) and isinstance(content, list) and len(kinds) == len(content)
        category, provenance = _category(row, user_ids, kinds[0] if categorized and kinds else None)
        identifier = row.get("id") or f'{row.get("type", "input")}:{row.get("call_id") or category}'
        if categorized and len(kinds) > 1:
            for index, (part, part_kind) in enumerate(zip(content, kinds)):
                part_category, part_provenance = _category({**row, "content": [part]}, user_ids, part_kind)
                append(f"{identifier}:part:{index}", part_category, {
                    "role": row.get("role"), "type": part_kind, "content": part,
                }, part_provenance)
        else:
            append(str(identifier), category, row, provenance)
    for index, tool in enumerate(payload.get("tools") or []):
        name = (tool.get("name") or (tool.get("function") or {}).get("name")) if isinstance(tool, dict) else None
        append(f"schema:{name or index}", "Tool Definitions", tool, "metadata")
    status = PARTIAL if gaps else RECONSTRUCTED if view == "reconstructed" else DIRECT
    return {"status": status, "view": view, "items": items, "gaps": gaps}


def context_snapshot(document, inference_id, view="prepared"):
    row = next((i for i in document["inferences"] if i["id"] == inference_id), {})
    return row.get("_context", {}).get(view, {"status": UNAVAILABLE, "view": view,
                                             "items": [], "gaps": ["Context unavailable for this source"]})


def structural_diff(before, after):
    old = {item["id"]: item for item in before}
    new = {item["id"]: item for item in after}
    changes = []
    for identifier in [*new, *(key for key in old if key not in new)]:
        a, b = old.get(identifier), new.get(identifier)
        if a is None:
            change = "added"
        elif b is None:
            change = "removed"
        elif a.get("fingerprint", a["value"]) == b.get("fingerprint", b["value"]) and a["category"] == b["category"]:
            change = "unchanged"
        else:
            change = "modified"
        changes.append({"id": identifier, "category": (b or a)["category"], "change": change,
                        "before": None if a is None else a["value"],
                        "after": None if b is None else b["value"]})
    return changes
