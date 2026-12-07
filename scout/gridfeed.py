"""Streaming readers for the official GRID hackathon data (zstd-compressed JSON Lines).

Files are never decompressed to disk: we stream line by line, exactly as the
data README recommends. Plain ``.jsonl`` files are also accepted so the test
suite can use small synthetic feeds in the same envelope schema.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Iterator

try:  # orjson is ~3x faster on 250 MB feeds; stdlib json is a safe fallback
    import orjson as _json

    def _loads(line):
        return _json.loads(line)
except ImportError:  # pragma: no cover - exercised only without orjson
    import json as _json

    def _loads(line):
        return _json.loads(line)


def _open_text(path: Path):
    path = Path(path)
    if path.suffix == ".zst":
        try:
            import zstandard
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("pip install zstandard to read .zst feeds") from exc
        return zstandard.open(path, "rt", encoding="utf-8")
    return io.open(path, "rt", encoding="utf-8")


def read_jsonl(path: Path) -> Iterator[dict]:
    """Yield one JSON object per non-empty line."""
    with _open_text(path) as fh:
        for line in fh:
            if line.strip():
                yield _loads(line)


def iter_events(path: Path) -> Iterator[tuple[dict, dict]]:
    """Yield ``(envelope, event)`` pairs from a GRID series feed."""
    for env in read_jsonl(path):
        for ev in env.get("events", ()):
            yield env, ev
