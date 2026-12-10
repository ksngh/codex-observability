import struct

import zstandard

from observatory.collector import JsonlCursor, Log
from observatory.context import structural_diff
from observatory.payloads import PayloadReader


def test_incremental_partial_duplicate_and_rotation(tmp_path):
    file = tmp_path / "trace.jsonl"
    file.write_bytes(b'{"seq":2}\n{"seq":1')
    cursor = JsonlCursor()
    assert cursor.read(file) == [{"seq": 2}]
    with file.open("ab") as stream:
        stream.write(b'}\n{"seq":2}\n')
    assert cursor.read(file) == [{"seq": 1}, {"seq": 2}]
    assert cursor.read(file) == []
    file.rename(tmp_path / "old")
    file.write_bytes(b'{"seq":3}\n')
    assert cursor.read(file) == [{"seq": 3}]


def test_rollout_log_orders_by_sequence_and_retains_metadata(tmp_path):
    import json

    path = tmp_path / "trace.jsonl"
    def event(seq, kind):
        return {"schema_version": 3, "seq": seq, "wall_time_unix_ms": 100,
                "payload": {"type": kind, "data": "payload metadata"}}

    rows = [event(3, "inference_started"), event(1, "thread_started"), event(1, "thread_started")]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    enriched, reduced = Log(JsonlCursor(), {}).update(path, raw=True)
    assert enriched["seq"] == 1 and enriched["payload"]["data"] == "payload metadata"
    assert reduced["seq"] == 3 and reduced["payload"] == {"type": "inference_started"}


def test_shard_fragment_assembly(tmp_path):
    directory = tmp_path / "payloads"
    directory.mkdir()
    records = {"1": b'["{\\\"input\\\":","}"]', "2": b'[{"role":"user"}]'}
    stream = b"".join(struct.pack("<HQ", len(key), len(value)) + key.encode() + value
                      for key, value in records.items())
    (directory / "000001.zst").write_bytes(zstandard.ZstdCompressor().compress(stream))
    child = {"raw_payload_id": "2", "shard": 1}
    root = {"raw_payload_id": "1", "shard": 1, "parts": [child]}
    assert PayloadReader(tmp_path).read(root) == {"input": [{"role": "user"}]}


def test_diff_handles_insert_remove_and_edit():
    def item(id_, value):
        return {"id": id_, "category": "Other Context", "value": value}

    before = [item("a", 1), item("b", 2), item("d", 4)]
    after = [item("c", 3), item("a", 1), item("b", 8)]
    assert {part["id"]: part["change"] for part in structural_diff(before, after)} == {
        "a": "unchanged", "b": "modified", "c": "added", "d": "removed",
    }
