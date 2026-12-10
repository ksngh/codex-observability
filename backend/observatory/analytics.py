from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from statistics import mean
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import JSON, Boolean, Column, MetaData, String, Table, delete, func, insert, select

from .context import context_snapshot
from .privacy import mask

TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")
CONTEXT_CATEGORIES = (
    "Instructions",
    "Conversation History",
    "Tool Schemas",
    "Tool Results",
    "Skills",
    "Other Context",
)
CATEGORY_ALIASES = {
    "system instructions": "Instructions",
    "developer instructions": "Instructions",
    "agents.md": "Instructions",
    "instructions": "Instructions",
    "user prompt": "Conversation History",
    "conversation history": "Conversation History",
    "compacted context": "Conversation History",
    "tool definitions": "Tool Schemas",
    "tool schemas": "Tool Schemas",
    "tool results": "Tool Results",
    "skills": "Skills",
}
DIRECT = "DIRECTLY_OBSERVABLE"
PARTIAL = "PARTIALLY_OBSERVABLE"
UNAVAILABLE = "NOT_AVAILABLE"

experiment_schema = MetaData()
experiment_table = Table(
    "experiments",
    experiment_schema,
    Column("id", String, primary_key=True),
    Column("created_at", String, nullable=False),
    Column("demo", Boolean, nullable=False),
    Column("definition", JSON, nullable=False),
)


class Evaluation(BaseModel):
    status: Literal["passed", "failed", "pending"] = "pending"
    notes: str = Field(default="", max_length=10_000)


class Experiment(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=5000)
    session_ids: list[str] = Field(min_length=1, max_length=100)
    evaluation: Evaluation = Field(default_factory=Evaluation)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, name: str):
        if not name.strip():
            raise ValueError("name must have at least one non-whitespace character")
        return name.strip()

    @field_validator("session_ids")
    @classmethod
    def unique_sessions(cls, ids: list[str]):
        if len(set(ids)) != len(ids) or any(not id_ or len(id_) > 500 for id_ in ids):
            raise ValueError("session IDs must be distinct, nonempty and at most 500 characters")
        return ids


def filters(
    project: str | None = None,
    model: str | None = None,
    session_id: str | None = None,
    start: int | None = None,
    end: int | None = None,
    demo: bool = False,
) -> dict:
    if start is not None and end is not None and start > end:
        raise HTTPException(422, detail="start must be less than or equal to end")
    return {"project": project, "model": model, "session_id": session_id,
            "start": start, "end": end, "demo": demo}


def page(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> tuple[int, int]:
    return offset, offset + limit


def paginate(items: list, bounds: tuple[int, int]) -> dict:
    return {"items": items[bounds[0]:bounds[1]], "total": len(items)}


def number(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def known_sum(values) -> int | None:
    observed = [value for value in values if value is not None]
    return sum(observed) if observed else None


def known_average(values) -> float | None:
    observed = [value for value in values if value is not None]
    return mean(observed) if observed else None


def usage(value: dict | None) -> dict:
    value = value or {}
    return {key: number(value.get(key)) for key in TOKEN_FIELDS}


def session_usage(document: dict) -> dict:
    session = document["session"]
    scope = session.get("usage_scope")
    direct = [usage(call.get("usage")) for call in document["inferences"]]
    has_direct = any(any(value is not None for value in row.values()) for row in direct)
    if scope in {"cumulative", "run_reported"}:
        # Cumulative snapshots refer to the same session budget. Appending a
        # turn does not make its latest snapshot an independent contribution.
        total = usage(session.get("usage"))
        if scope == "cumulative" and not any(value is not None for value in total.values()):
            snapshots = [turn for turn in document["turns"]
                         if turn.get("usage_scope") == "cumulative"]
            if snapshots:
                latest = max(snapshots, key=lambda t: (
                    t.get("completed_at") or t.get("started_at") or 0,
                    t.get("sequence_number") or 0,
                ))
                total = usage(latest.get("usage"))
    elif has_direct:
        total = {key: known_sum(row[key] for row in direct) for key in TOKEN_FIELDS}
        scope = "per_call"
    else:
        total = usage(session.get("usage"))
    observed = any(value is not None for value in total.values())
    complete_fields = all(total[key] is not None for key in TOKEN_FIELDS[:3])
    token_calls = sum(row["input_tokens"] is not None for row in direct)
    if not observed:
        status = UNAVAILABLE
    elif scope != "per_call" or session.get("compaction_request_count") or not complete_fields or any(
        any(row[key] is None for key in TOKEN_FIELDS[:3]) for row in direct
    ):
        status = PARTIAL
    else:
        status = DIRECT
    return {"session_id": session["id"], "model": session.get("model"),
            "started_at": session.get("started_at"), "usage": total,
            "observation_status": status, "usage_scope": scope,
            "inferences_with_input_tokens": token_calls}


def tool_failed(tool: dict) -> bool | None:
    exit_code = tool.get("exit_code")
    if type(exit_code) is int:
        return exit_code != 0
    status = tool.get("status")
    if status in ("failed", "error"):
        return True
    if status in ("completed", "success", "succeeded"):
        return False
    return None


def tool_outcomes(tools: list[dict]) -> tuple[int | None, float | None, int]:
    outcomes = [outcome for tool in tools if (outcome := tool_failed(tool)) is not None]
    if not outcomes:
        return None, None, 0
    failures = sum(outcomes)
    return failures, failures / len(outcomes), len(outcomes)


def is_checkpoint(item: dict) -> bool:
    return item.get("kind") != "compaction_request"


def overview(documents: list[dict]) -> dict:
    sessions = [doc["session"] for doc in documents]
    turns = [item for doc in documents for item in doc["turns"]]
    inferences = [item for doc in documents for item in doc["inferences"]]
    tools = [item for doc in documents for item in doc["tools"]]
    token_rows = [session_usage(doc) for doc in documents]
    failure_count, failure_rate, outcomes = tool_outcomes(tools)
    measured_durations = [number(row.get("duration_ms")) for row in sessions]
    turn_ids_with_call = {call.get("turn_id") for call in inferences}
    turns_with_observed_calls = sum(turn["id"] in turn_ids_with_call for turn in turns)
    complete_inference_captures = all(
        session.get("source_type") in ("rollout_trace", "demo")
        and session.get("status") not in ("running", None)
        for session in sessions
    )
    checkpoint_count = sum(
        is_checkpoint(row) for doc in documents for row in doc.get("compactions", [])
    )
    compaction_requests = known_sum(number(session.get("compaction_request_count"))
                                    for session in sessions)
    observed_requests = len(inferences) + (compaction_requests or 0)
    # Fallback transcripts can see response and tool items without recording
    # request boundaries. Count the evidence and expose its coverage.
    return {
        "total_sessions": len(sessions),
        "total_turns": len(turns),
        "total_inferences": len(inferences) if inferences or complete_inference_captures else None,
        "total_model_requests": observed_requests if observed_requests or complete_inference_captures else None,
        "inference_count_status": DIRECT if sessions and complete_inference_captures else (
            PARTIAL if inferences else UNAVAILABLE
        ),
        "avg_inferences_per_turn": len(inferences) / len(turns) if
            turns and complete_inference_captures else None,
        "avg_model_requests_per_turn": observed_requests / len(turns) if
            turns and complete_inference_captures else None,
        "turns_with_observed_inferences": turns_with_observed_calls,
        "total_tool_calls": len(tools),
        "usage": {key: known_sum(row["usage"][key] for row in token_rows)
                  for key in TOKEN_FIELDS},
        "usage_observation_status": (
            DIRECT if sessions and all(row["observation_status"] == DIRECT for row in token_rows)
            else PARTIAL if any(row["observation_status"] != UNAVAILABLE for row in token_rows)
            else UNAVAILABLE
        ),
        "sessions_with_observed_usage": sum(row["observation_status"] != UNAVAILABLE
                                           for row in token_rows),
        "avg_turn_duration_ms": known_average(number(row.get("duration_ms")) for row in turns),
        "avg_inference_latency_ms": known_average(number(row.get("duration_ms")) for row in inferences),
        "total_duration_ms": known_sum(measured_durations),
        "tool_failure_rate": failure_rate,
        "tool_failure_count": failure_count,
        "tool_outcomes_observed": outcomes,
        "compaction_count": checkpoint_count if checkpoint_count or complete_inference_captures else None,
        "compaction_request_count": compaction_requests,
    }


def normalized_argument(value):
    """Group commands that differ only in whitespace or numeric argument values."""
    if type(value) in (int, float):
        return "<number>"
    if isinstance(value, str):
        compact = " ".join(value.split())
        return re.sub(r"(?<![\w./-])\d+(?:\.\d+)?(?![\w./-])", "<number>", compact)
    if isinstance(value, dict):
        return {key: normalized_argument(part) for key, part in value.items()}
    if isinstance(value, list):
        return [normalized_argument(part) for part in value]
    return value


def signature(value) -> str:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode()).hexdigest()


def tool_category(name: str, kind: str) -> str:
    if kind in {"exec_command", "write_stdin", "shell", "command_execution"}:
        return "Shell"
    if kind in {"apply_patch", "file", "file_change", "read_file", "write_file"}:
        return "File operation"
    if "agent" in kind or name in {"spawn_agent", "send_input", "wait_agent", "close_agent"}:
        return "Subagent"
    if "mcp" in kind or name.startswith("mcp__"):
        return "MCP"
    return "Other"


def tool_groups(documents: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for doc in documents:
        for tool in doc["tools"]:
            groups[(tool.get("name") or "Unknown", tool.get("kind") or "unknown")].append(tool)
    result = []
    for (name, kind), tools in groups.items():
        repeats = defaultdict(lambda: {"count": 0, "forms": set(), "arguments": None})
        for tool in tools:
            arguments = tool.get("arguments")
            if arguments is None:
                continue
            normalized = normalized_argument(arguments)
            group = repeats[signature(normalized)]
            group["count"] += 1
            group["forms"].add(signature(arguments))
            group["arguments"] = normalized
        candidates = sorted(repeats.values(), key=lambda row: -row["count"])
        failures, rate, outcomes = tool_outcomes(tools)
        inclusion_counts = [len(set(ids)) for t in tools
                            if isinstance(ids := t.get("context_inference_ids"), list)]
        cell_inclusion_counts = [len(set(ids)) for t in tools
                                 if isinstance(ids := t.get("cell_context_inference_ids"), list)]
        result.append({
            "name": name,
            "kind": kind,
            "category": tool_category(name, kind),
            "count": len(tools),
            "avg_duration_ms": known_average(number(t.get("duration_ms")) for t in tools),
            "failure_rate": rate,
            "failure_count": failures,
            "observed_outcome_count": outcomes,
            "avg_output_bytes": known_average(number(t.get("output_bytes")) for t in tools),
            "context_inclusion_count": known_sum(inclusion_counts),
            "cell_context_inclusion_count": known_sum(cell_inclusion_counts),
            "repeated_argument_groups": [
                {"arguments": group["arguments"], "count": group["count"],
                 "match": "exact" if len(group["forms"]) == 1 else "normalized"}
                for group in candidates[:20] if group["count"] > 1
            ],
        })
    return sorted(result, key=lambda row: (-row["count"], row["name"], row["kind"]))


def context_category(category: str) -> str:
    return CATEGORY_ALIASES.get(category.casefold(), "Other Context")


def context_point(document: dict, call: dict, preceding_compactions: list[dict]) -> dict:
    snapshot = context_snapshot(document, call["id"], view="prepared")
    if not snapshot.get("items") and snapshot.get("status") == UNAVAILABLE:
        snapshot = context_snapshot(document, call["id"], view="reconstructed")
    context_items = snapshot.get("items", [])
    observed = snapshot.get("status") != UNAVAILABLE
    measured = defaultdict(int)
    for item in context_items:
        byte_count = number(item.get("bytes"))
        if byte_count is not None:
            measured[context_category(item.get("category", ""))] += byte_count
    return {
        "session_id": document["session"]["id"],
        "turn_id": call.get("turn_id"),
        "inference_id": call["id"],
        "sequence_number": call.get("sequence_number"),
        "started_at": call.get("started_at"),
        "usage": usage(call.get("usage")),
        "category_bytes": {key: measured[key] if observed else None for key in CONTEXT_CATEGORIES},
        "compaction_count": len(preceding_compactions),
        "compaction_ids": [item["id"] for item in preceding_compactions],
        "observation_status": snapshot.get("status", UNAVAILABLE),
        "context_view": snapshot.get("view") or "prepared",
    }


def context_entries(documents: list[dict]):
    for doc in documents:
        calls_by_agent = defaultdict(list)
        for call in doc["inferences"]:
            calls_by_agent[call.get("agent_id")].append(call)
        compactions_by_agent = defaultdict(list)
        for compaction in doc.get("compactions", []):
            timestamp = compaction.get("completed_at")
            if timestamp is None:
                timestamp = compaction.get("started_at")
            if is_checkpoint(compaction) and timestamp is not None:
                sequence = compaction.get("sequence_number")
                sort_key = (timestamp, sequence if sequence is not None else float("inf"))
                compactions_by_agent[compaction.get("agent_id")].append((sort_key, compaction))
        for agent_id, calls in calls_by_agent.items():
            calls.sort(key=lambda row: (row.get("started_at") or 0, row.get("sequence_number") or 0))
            compactions = sorted(compactions_by_agent[agent_id], key=lambda row: row[0])
            cursor = 0
            for call in calls:
                start = call.get("started_at")
                sort_key = (start, call.get("sequence_number") or 0)
                preceding = []
                while (start is not None and cursor < len(compactions)
                       and compactions[cursor][0] < sort_key):
                    preceding.append(compactions[cursor][1])
                    cursor += 1
                yield doc, call, preceding


def context_growth(documents: list[dict]) -> int | None:
    by_agent = defaultdict(list)
    for doc, call, preceding in context_entries(documents):
        point = context_point(doc, call, preceding)
        counted = known_sum(point["category_bytes"].values())
        # Growth compares like-for-like snapshots belonging to the same agent.
        if counted is not None and point["observation_status"] == DIRECT:
            by_agent[(doc["session"]["id"], call.get("agent_id"), point["context_view"])].append(counted)
    return known_sum(values[-1] - values[0] for values in by_agent.values() if len(values) > 1)


def experiment_record(store, index: dict) -> dict:
    definition = index["definition"]
    missing = []
    documents = []
    for session_id in definition["session_ids"]:
        doc = store.document(session_id)
        if doc is None:
            missing.append(session_id)
        else:
            documents.append(doc)
    metrics = overview(documents)
    metrics["context_growth_bytes"] = context_growth(documents)
    return {"id": index["id"], "created_at": index["created_at"], **definition,
            "metrics": metrics, "missing_session_ids": missing}


def router(store) -> APIRouter:
    experiment_schema.create_all(store.engine)
    api = APIRouter()

    @api.get("/analytics/overview")
    def get_overview(query: Annotated[dict, Depends(filters)]):
        return overview(store.documents(query))

    @api.get("/analytics/tokens")
    def get_tokens(query: Annotated[dict, Depends(filters)], bounds: Annotated[tuple, Depends(page)]):
        return paginate([session_usage(doc) for doc in store.documents(query)], bounds)

    @api.get("/analytics/tools")
    def get_tools(query: Annotated[dict, Depends(filters)], bounds: Annotated[tuple, Depends(page)]):
        return paginate(tool_groups(store.documents(query)), bounds)

    @api.get("/analytics/context")
    def get_context(query: Annotated[dict, Depends(filters)], bounds: Annotated[tuple, Depends(page)]):
        entries = sorted(context_entries(store.documents(query)), key=lambda record: (
            record[1].get("started_at") or 0, record[1].get("sequence_number") or 0
        ))
        selected = entries[bounds[0]:bounds[1]]
        return {"items": [context_point(*entry) for entry in selected], "total": len(entries),
                "unit": "bytes", "token_unit": "observed tokens"}

    @api.post("/experiments", status_code=201)
    def add_experiment(experiment: Experiment):
        documents = {id_: store.document(id_) for id_ in experiment.session_ids}
        missing = [id_ for id_, doc in documents.items() if doc is None]
        if missing:
            raise HTTPException(404, detail={"message": "Unknown sessions", "session_ids": missing})
        sources = {doc["session"].get("source_type") == "demo" for doc in documents.values()}
        if len(sources) > 1:
            raise HTTPException(422, detail="An experiment must use either demo or real sessions")
        definition = mask(experiment.model_dump(exclude={"session_ids"}))
        definition["session_ids"] = experiment.session_ids
        index = {"id": str(uuid4()), "created_at": datetime.now(UTC).isoformat(),
                 "demo": sources.pop(), "definition": definition}
        with store.engine.begin() as connection:
            connection.execute(insert(experiment_table).values(**index))
        return experiment_record(store, index)

    @api.get("/experiments")
    def list_experiments(bounds: Annotated[tuple, Depends(page)], demo: bool = False):
        matching = experiment_table.c.demo.is_(demo)
        with store.engine.connect() as connection:
            total = connection.scalar(select(func.count()).select_from(experiment_table).where(matching))
            records = connection.execute(select(experiment_table).where(matching).order_by(
                experiment_table.c.created_at.desc(), experiment_table.c.id
            ).offset(bounds[0]).limit(bounds[1] - bounds[0])).mappings().all()
        return {"items": [experiment_record(store, record) for record in records], "total": total}

    @api.get("/experiments/{experiment_id}")
    def get_experiment(experiment_id: str):
        with store.engine.connect() as connection:
            record = connection.execute(select(experiment_table).where(
                experiment_table.c.id == experiment_id
            )).mappings().one_or_none()
        if record is None:
            raise HTTPException(404, detail="Experiment not found")
        return experiment_record(store, record)

    @api.delete("/experiments/{experiment_id}", status_code=204)
    def delete_experiment(experiment_id: str):
        with store.engine.begin() as connection:
            result = connection.execute(delete(experiment_table).where(
                experiment_table.c.id == experiment_id
            ))
            if result.rowcount == 0:
                raise HTTPException(404, detail="Experiment not found")

    return api
