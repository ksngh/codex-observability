"""Decode the versioned request references observed in Claude Code 2.1.337."""
import json
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256

from .context import snapshot
from .fallback import _id, _nonnegative, _obj


class ClaudeRequestIndex:
    def __init__(self, records):
        self.blobs = {row["hash"]: row["message"] for row in records
                      if row.get("type") == "api-request-blob" and _id(row.get("hash"))
                      and isinstance(row.get("message"), dict)}
        self.shapes = {row["shapeHash"]: row["shape"] for row in records
                       if row.get("type") == "api-request-shape" and _id(row.get("shapeHash"))
                       and isinstance(row.get("shape"), dict)}
        self.requests = {row["id"]: row for row in records
                         if row.get("type") == "api-request" and _id(row.get("id"))}
        required = {reference for row in self.requests.values() for reference in
                    (row["tail"] if isinstance(row.get("tail"), list) else [])
                    if _id(reference)} - self.blobs.keys()
        if required:
            self.index_assistant_messages(records, required)
        self.resolved = {}
        for key, request in self.requests.items():
            if isinstance(request.get("tail"), list) and _nonnegative(request.get("keep")) is not None:
                self.resolved[key] = self.references(request)

    def index_assistant_messages(self, records, required):
        groups = defaultdict(dict)
        for row in records:
            message = _obj(row.get("message"))
            if row.get("type") != "assistant" or message.get("role") != "assistant":
                continue
            blocks = message.get("content")
            key = _id(message.get("id"))
            index = _nonnegative(row.get("apiBlockIndex"))
            if key and isinstance(blocks, list):
                body = {"role": "assistant", "content": blocks}
                self.add_if_hash_matches(body, required)
                if index is not None:
                    groups[key][index] = blocks
        for group in groups.values():
            combined = [item for index in sorted(group) for item in group[index]]
            self.add_if_hash_matches({"role": "assistant", "content": combined}, required)

    def add_if_hash_matches(self, body, required):
        encoded = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        digest = sha256(encoded).hexdigest()
        if digest in required:
            self.blobs.setdefault(digest, body)

    def references(self, request):
        keep = request["keep"]
        base = self.resolved.get(_id(request.get("base")))
        if keep and (not base or keep > len(base[0])):
            return request["tail"], ["Selected request refers to an unavailable base segment"]
        return [*(base[0][:keep] if base else []), *request["tail"]], list(base[1]) if keep and base else []

    def get(self, key):
        request = self.requests.get(key)
        if key not in self.resolved or not request:
            return None
        references, gaps = self.resolved[key]
        gaps = list(gaps)
        shape = self.shapes.get(_id(request.get("shapeHash")))
        if shape is None:
            gaps.append("Referenced instruction and tool schema record was absent")
        body = deepcopy({**(shape or {}), "messages": []})
        for index, reference in enumerate(references):
            message = self.blobs.get(_id(reference))
            if message is None:
                gaps.append(f"Referenced message {index + 1} was absent")
                body["messages"].append({"type": "trace_unavailable"})
            else:
                body["messages"].append(deepcopy(message))
        for patch in request.get("cacheControl") or []:
            path = _obj(patch).get("path")
            if (not isinstance(path, list) or not path or len(path) > 16
                    or path[0] not in ("system", "tools", "messages")
                    or not all(isinstance(part, str) or type(part) is int and part >= 0 for part in path)):
                gaps.append("An unrecognized cache-control path was skipped")
                continue
            node = body
            try:
                for part in path:
                    node = node[part]
                if not isinstance(node, dict) or not isinstance(patch.get("value"), dict):
                    raise TypeError
                node["cache_control"] = patch["value"]
            except (KeyError, IndexError, TypeError):
                gaps.append("A recorded cache-control path was unavailable")
        messages = []
        tool_results = set()
        for message, reference in zip(body["messages"], references):
            content = message.get("content")
            blocks = [item for item in content if isinstance(item, dict)] if isinstance(content, list) else []
            tool_result = isinstance(content, list) and bool(content) and all(
                isinstance(block, dict) and block.get("type") == "tool_result" for block in content)
            tool_results.update(item["tool_use_id"] for item in blocks
                                if item.get("type") == "tool_result" and _id(item.get("tool_use_id")))
            messages.append({**message, "type": "tool_result_output" if tool_result else
                             message.get("type", "message"), "id": _id(reference)})
        projected = {"input": messages}
        if "system" in body:
            projected["instructions"] = body["system"]
        if "tools" in body:
            projected["tools"] = body["tools"]
        return snapshot(projected, "reconstructed", set(), gaps), tool_results
