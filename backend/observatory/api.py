"""Local HTTP and WebSocket API for the dashboard."""
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import zstandard
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import analytics
from .capabilities import capability_list
from .collector import Collector, validate_candidate
from .config import Settings
from .context import context_snapshot, structural_diff
from .graph import graph, public, time_key, timeline
from .payloads import DIRECT, PARTIAL, UNAVAILABLE, PayloadReader, preview
from .privacy import mask
from .storage import Store, sqlite_engine

View = Literal["prepared", "wire", "reconstructed"]
Source = Literal["rollout_trace", "session_jsonl", "cli_events", "claude_transcript", "claude_stream", "demo"]


class ImportRequest(BaseModel):
    path: str = Field(max_length=4096)
    source_type: Source | None = None


class Bus:
    def __init__(self):
        self.loop = None
        self.listeners = set()

    def publish(self, notice):
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.deliver, notice)

    def deliver(self, notice):
        for queue in self.listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(notice)


def filters(project: str | None = None, model: str | None = None, session_id: str | None = None,
            start: int | None = None, end: int | None = None, demo: bool = False):
    return {"project": project, "model": model, "session_id": session_id,
            "start": start, "end": end, "demo": demo}


def pages(limit: Annotated[int, Query(ge=1, le=500)] = 100,
          offset: Annotated[int, Query(ge=0)] = 0):
    return limit, offset


def page(items, pagination):
    limit, offset = pagination
    return {"items": items[offset:offset + limit], "total": len(items), "limit": limit, "offset": offset}


def create_app(settings=None, store=None, *, watch=True):
    settings = settings or Settings()
    store = store or Store(sqlite_engine(settings.database))
    bus = Bus()
    collector = Collector(settings, store, bus.publish)

    @asynccontextmanager
    async def lifespan(_):
        bus.loop = asyncio.get_running_loop()
        if watch:
            collector.start()
        try:
            yield
        finally:
            if watch:
                await asyncio.to_thread(collector.close)
            bus.loop = None

    app = FastAPI(title="Codex Observability", lifespan=lifespan)
    app.state.store = store
    app.state.collector = collector
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.origins),
                       allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        origin = request.headers.get("origin")
        if (origin is not None and origin not in settings.origins
                or request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse({"detail": "Cross-origin access is unavailable."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def document(key):
        result = store.document(key)
        if not result:
            raise HTTPException(404, "Session not found.")
        return result

    def entity(table, key):
        value = store.entity(table, key)
        if value is None:
            raise HTTPException(404, "Trace item not found.")
        return value

    @app.get("/api/health")
    def health():
        return {"status": "ok", "watching": watch, "collector_issue_count": len(collector.errors)}

    @app.get("/api/capabilities")
    def capabilities():
        return capability_list()

    @app.get("/api/sessions")
    def sessions(criteria: Annotated[dict, Depends(filters)], pagination: Annotated[tuple, Depends(pages)]):
        return page(store.list_sessions(criteria), pagination)

    @app.get("/api/sessions/{session_id}")
    def session(session_id: str):
        doc = document(session_id)
        return {**doc["session"], "agents": doc["agents"]}

    @app.delete("/api/sessions/{session_id}", status_code=204)
    def remove_session(session_id: str):
        if not store.forget(session_id):
            raise HTTPException(404, "Session not found.")
        bus.publish({"type": "updated", "session_id": session_id})
        return Response(status_code=204)

    @app.get("/api/sessions/{session_id}/turns")
    def session_turns(session_id: str, pagination: Annotated[tuple, Depends(pages)]):
        return page(sorted(document(session_id)["turns"], key=time_key), pagination)

    @app.get("/api/sessions/{session_id}/events")
    def session_events(session_id: str, pagination: Annotated[tuple, Depends(pages)]):
        return page(sorted(document(session_id)["trace_events"], key=lambda row: row["seq"]), pagination)

    @app.get("/api/turns/{turn_id}")
    def turn(turn_id: str):
        return public(entity("turns", turn_id).body)

    @app.get("/api/turns/{turn_id}/inferences")
    def turn_inferences(turn_id: str, pagination: Annotated[tuple, Depends(pages)]):
        session_id, _ = entity("turns", turn_id)
        rows = document(session_id)["inferences"]
        return page([public(row) for row in sorted(rows, key=time_key) if row["turn_id"] == turn_id], pagination)

    @app.get("/api/turns/{turn_id}/timeline")
    def turn_timeline(turn_id: str):
        session_id, row = entity("turns", turn_id)
        items = timeline(document(session_id), row)
        return {"items": items, "total": len(items)}

    @app.get("/api/turns/{turn_id}/graph")
    def turn_graph(turn_id: str):
        session_id, row = entity("turns", turn_id)
        return graph(document(session_id), row)

    @app.get("/api/inferences/{inference_id}")
    def inference(inference_id: str):
        return public(entity("inferences", inference_id).body)

    @app.get("/api/inferences/{inference_id}/context")
    def context(inference_id: str, view: View = "prepared"):
        session_id, _ = entity("inferences", inference_id)
        return context_snapshot(document(session_id), inference_id, view)

    @app.get("/api/inferences/{inference_id}/context-diff")
    def diff(inference_id: str, view: View = "prepared"):
        session_id, row = entity("inferences", inference_id)
        doc = document(session_id)
        current = context_snapshot(doc, inference_id, view)
        calls = sorted((entry for entry in doc["inferences"] if entry["agent_id"] == row["agent_id"]), key=time_key)
        index = next(index for index, entry in enumerate(calls) if entry["id"] == inference_id)
        previous_id = calls[index - 1]["id"] if index else None
        previous = context_snapshot(doc, previous_id, view) if previous_id else None
        result = {"previous_inference_id": previous_id, "status": current["status"],
                  "items": [], "gaps": list(current["gaps"])}
        if previous is None:
            result["gaps"].append("No earlier observed inference for this agent")
            result["status"] = UNAVAILABLE
        elif UNAVAILABLE in (previous["status"], current["status"]):
            result["gaps"].extend(previous["gaps"])
            result["status"] = UNAVAILABLE
        else:
            result["gaps"].extend(previous["gaps"])
            result["items"] = structural_diff(previous["items"], current["items"])
            if result["gaps"]:
                result["status"] = PARTIAL
        return result

    @app.get("/api/inferences/{inference_id}/tools")
    def inference_tools(inference_id: str, pagination: Annotated[tuple, Depends(pages)]):
        session_id, _ = entity("inferences", inference_id)
        return page([public(row) for row in sorted(document(session_id)["tools"], key=time_key)
                     if row.get("inference_id") == inference_id], pagination)

    def payload_result(session_id, row, kind, raw, download):
        source_type = row["source_type"]
        reference = row.get("_payloads", {}).get(kind)
        projection = {"status": UNAVAILABLE, "source_type": source_type, "data": None,
                      "reason": "Payload was not captured by this source.", "bytes": None,
                      "truncated_preview": False, "original_available": False}
        if download and not raw:
            raise HTTPException(400, "Explicit raw access is required to export a payload.")
        if kind == "response" and (recorded := row.get("_recorded_response")):
            if raw:
                raise HTTPException(409, "This source provides a masked client response observation.")
            return {**projection, **recorded, "status": PARTIAL, "capture_kind": "client_response",
                    "reason": "Recorded Claude Code client response. HTTP response bytes are unavailable."}
        if not reference:
            if download:
                raise HTTPException(404, projection["reason"])
            return projection
        try:
            bundle = validate_candidate(Path(store.source(session_id)), settings)
            data, encoded, gaps = PayloadReader(bundle).decode(reference)
        except (OSError, ValueError, TypeError, RecursionError, zstandard.ZstdError):
            projection["reason"] = "Original payload bytes are no longer readable."
            if download:
                raise HTTPException(404, projection["reason"]) from None
            return projection
        if download:
            if gaps:
                raise HTTPException(409, "Capture gaps prevent an exact raw export.")
            return Response(content=encoded, media_type="application/json",
                            headers={"Content-Disposition": f'attachment; filename="{kind}.json"'})
        response_kind = ("stream_summary" if kind == "response" and row.get("kind") == "inference" and
                         isinstance(data, dict) and
                         "output_items" in data else None)
        data, truncated = preview(data if raw else mask(data))
        return {**projection, "status": PARTIAL if gaps or response_kind else DIRECT, "data": data,
                "original_available": True,
                "reason": ("Capture contains omitted or truncated parts." if gaps else
                           "Codex captured a non-delta response summary." if response_kind else None),
                "capture_kind": response_kind, "bytes": len(encoded) if not gaps else None,
                "truncated_preview": truncated, "gaps": gaps}

    @app.get("/api/inferences/{inference_id}/{kind}")
    def payload(inference_id: str, kind: Literal["prepared-prompt", "request", "response"],
                raw: bool = False, download: bool = False):
        session_id, row = entity("inferences", inference_id)
        return payload_result(session_id, row, kind, raw, download)

    @app.get("/api/compaction-requests/{event_id}/{kind}")
    def compaction_payload(event_id: str, kind: Literal["request", "response"],
                           raw: bool = False, download: bool = False):
        session_id, row = entity("events", event_id)
        if row.get("kind") != "compaction_request":
            raise HTTPException(404, "Compaction request not found.")
        return payload_result(session_id, row, kind, raw, download)

    @app.post("/api/import")
    def import_source(body: ImportRequest):
        try:
            return collector.import_path(body.path, body.source_type)
        except (OSError, ValueError):
            raise HTTPException(400, "Import requires an existing path inside a configured source root.") from None

    @app.post("/api/watches")
    def watch_source(body: ImportRequest):
        try:
            return collector.watch_file(body.path, body.source_type)
        except (OSError, ValueError):
            raise HTTPException(400, "Watch requires an existing JSONL file inside a configured source root.") from None

    @app.get("/api/watches")
    def watches():
        rows = store.watches()
        return {"items": rows, "total": len(rows)}

    @app.delete("/api/watches/{watch_id}", status_code=204)
    def unwatch(watch_id: str):
        if not store.unwatch(watch_id):
            raise HTTPException(404, "Watch not found.")
        return Response(status_code=204)

    @app.websocket("/api/events")
    async def events(socket: WebSocket):
        origin = socket.headers.get("origin")
        if origin is not None and origin not in settings.origins:
            await socket.close(code=1008)
            return
        await socket.accept()
        queue = asyncio.Queue(maxsize=16)
        bus.listeners.add(queue)
        receive = asyncio.create_task(socket.receive())
        try:
            while True:
                update = asyncio.create_task(queue.get())
                ready, _ = await asyncio.wait({receive, update}, timeout=15, return_when=asyncio.FIRST_COMPLETED)
                if update not in ready:
                    update.cancel()
                if receive in ready:
                    if receive.result()["type"] == "websocket.disconnect":
                        break
                    receive = asyncio.create_task(socket.receive())
                await socket.send_json(update.result() if update in ready else {"type": "heartbeat"})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            receive.cancel()
            bus.listeners.discard(queue)

    app.include_router(analytics.router(store), prefix="/api")
    return app
