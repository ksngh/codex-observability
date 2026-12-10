"""Lazy, bounded reader for rollout trace v3 payload shards."""
import json
import struct
from collections import OrderedDict
from pathlib import Path

import zstandard

DIRECT = "DIRECTLY_OBSERVABLE"
PARTIAL = "PARTIALLY_OBSERVABLE"
RECONSTRUCTED = "RECONSTRUCTABLE"
UNAVAILABLE = "NOT_AVAILABLE"

MAX_PAYLOAD = 64 * 1024 * 1024
MAX_SHARD = MAX_PAYLOAD + 1024 * 1024
PREVIEW_BYTES = 256 * 1024
HEADER = struct.Struct("<HQ")


class PayloadError(ValueError):
    pass


def regular_child(base: Path, name: str) -> Path:
    child = base / name
    if child.is_symlink() or not child.is_file():
        raise PayloadError("Expected a regular source file.")
    return child


class PayloadReader:
    def __init__(self, bundle: Path):
        self.directory = bundle / "payloads"
        self.shards = OrderedDict()

    def shard(self, number: int):
        if type(number) is not int or not 0 < number < 10**9:
            raise PayloadError("Payload shard is unavailable.")
        if number in self.shards:
            self.shards.move_to_end(number)
            return self.shards[number]
        if self.directory.is_symlink():
            raise PayloadError("Symbolic links are excluded from bundles.")
        path = regular_child(self.directory, f"{number:06}.zst")
        with path.open("rb") as source, zstandard.ZstdDecompressor(
            max_window_size=2**23
        ).stream_reader(source) as stream:
            data = stream.read(MAX_SHARD + 1)
        if len(data) > MAX_SHARD:
            raise PayloadError("Shard exceeds the dashboard decode limit.")
        records = {}
        cursor = 0
        while len(data) - cursor >= HEADER.size:
            id_length, length = HEADER.unpack_from(data, cursor)
            start = cursor + HEADER.size
            body = start + id_length
            cursor = body + length
            if cursor > len(data):
                break  # the active shard can end in an incomplete record
            key = data[start:body].decode()
            if key in records:
                raise PayloadError("Duplicate payload identifier in shard.")
            records[key] = (body, cursor)
        self.shards[number] = (data, records)
        if len(self.shards) > 2:
            self.shards.popitem(last=False)
        return self.shards[number]

    def _assemble(self, ref, output, gaps, depth=0):
        if depth > 64:
            raise PayloadError("Payload nesting exceeds the decode limit.")
        key = ref.get("raw_payload_id")
        capture = ref.get("capture", {}).get("status", "complete")
        if capture != "complete":
            gaps.append({"id": key, **ref["capture"]})
            output.extend(json.dumps({"$trace_unavailable": key}).encode())
            return
        data, records = self.shard(ref.get("shard"))
        if key not in records:
            raise PayloadError("Referenced payload bytes are unavailable.")
        start, end = records[key]
        parts = ref.get("parts", [])
        if parts:
            fragments = json.loads(data[start:end])
            if (not isinstance(fragments, list) or len(fragments) != len(parts) + 1
                    or not all(isinstance(part, str) for part in fragments)):
                raise PayloadError("Malformed payload fragment layout.")
            for fragment, part in zip(fragments, parts):
                output.extend(fragment.encode())
                self._assemble(part, output, gaps, depth + 1)
            output.extend(fragments[-1].encode())
        else:
            if end - start + len(output) > MAX_PAYLOAD:
                raise PayloadError("Payload exceeds the dashboard decode limit.")
            output.extend(data[start:end])
        if len(output) > MAX_PAYLOAD:
            raise PayloadError("Payload exceeds the dashboard decode limit.")

    def decode(self, ref):
        output = bytearray()
        gaps = []
        self._assemble(ref, output, gaps)
        return json.loads(output), bytes(output), gaps

    def read(self, ref):
        return self.decode(ref)[0]


def preview(value, maximum=PREVIEW_BYTES):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) <= maximum:
        return value, False
    return {"preview": encoded[:maximum].decode(errors="ignore"),
            "original_json_bytes": len(encoded)}, True
