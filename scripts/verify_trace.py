"""Use a disposable SQLite database to verify a real v3 capture via HTTP routes."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from fastapi.testclient import TestClient

from observatory.api import create_app
from observatory.config import Settings


def verify(bundle):
    with TemporaryDirectory(prefix="codex-observe-integration-") as directory:
        root = Path(directory)
        client = TestClient(create_app(Settings(trace_root=bundle.parent, database=root / "trace.sqlite3"), watch=False),
                            base_url="http://localhost")
        read = lambda path: client.get("/api" + path).raise_for_status().json()
        imported = client.post("/api/import", json={"path": str(bundle)}).raise_for_status().json()
        assert imported["imported"] == 1 and not imported["errors"], imported
        assert client.post("/api/import", json={"path": str(bundle)}).json()["unchanged"] == 1
        session, = read("/sessions")["items"]
        assert session["recording_status"] == "complete"
        assert session["source_type"] == "rollout_trace"
        turns = read(f'/sessions/{quote(session["id"], safe="")}/turns')["items"]
        turn = next(row for row in turns if row["prompt"] and row["final_response"])
        base = f'/turns/{quote(turn["id"], safe="")}'
        calls = read(base + "/inferences")["items"]
        assert len(calls) >= 2, "Use a multi-step Codex coding task for this integration check"
        paths = [f'/inferences/{quote(row["id"], safe="")}' for row in calls]
        for path in paths:
            assert read(path + "/prepared-prompt")["status"] == "DIRECTLY_OBSERVABLE"
            assert read(path + "/request")["status"] == "DIRECTLY_OBSERVABLE"
        assert any(read(path + "/response")["data"] for path in paths)
        assert any(read(path + "/tools")["total"] > 0 for path in paths)
        graph = read(base + "/graph")
        assert {"invoked", "tool_result", "result_in_context"} <= {edge["kind"] for edge in graph["edges"]}
        delta = read(paths[1] + "/context-diff")
        assert delta["previous_inference_id"] == calls[0]["id"]
        assert any(row["change"] in ("added", "modified", "removed") for row in delta["items"])
        assert read(paths[1] + "/context?view=wire")["status"] == "DIRECTLY_OBSERVABLE"
        rebuilt = read(paths[1] + "/context?view=reconstructed")
        assert rebuilt["status"] in ("RECONSTRUCTABLE", "PARTIALLY_OBSERVABLE")
        assert read("/analytics/overview")["total_inferences"] == session["inference_count"]
        assert read("/sessions?demo=true")["total"] == 0
        return {"sessions": 1, "turns": len(turns), "inferences": session["inference_count"],
                "tools": session["tool_count"], "edges": len(graph["edges"]), "usage": session["usage"],
                "first_call_context_items": len(read(paths[0] + "/context")["items"]),
                "second_call_context_items": len(read(paths[1] + "/context")["items"]),
                "second_call_reconstruction": rebuilt["status"],
                "recording_status": session["recording_status"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    print(json.dumps(verify(parser.parse_args().bundle.resolve()), indent=2))
