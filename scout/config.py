"""Paths and settings. Licensed GRID data always stays OUTSIDE this repository."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Official data repo cloned next to this project (never inside it).
DATA_DIR = Path(os.environ.get("STL_DATA_DIR", ROOT.parent / "stl-hackathon-2026-grid-starter"))

# Derived per-series extracts. Ignored by git: they contain licensed data.
CACHE_DIR = Path(os.environ.get("SCOUT_CACHE_DIR", ROOT / ".cache"))

ANTHROPIC_MODEL = os.environ.get("SCOUT_MODEL", "claude-haiku-5-5")
ANTHROPIC_KEY_FILE = Path(os.environ.get("ANTHROPIC_KEY_FILE", Path.home() / ".config" / "anthropic" / "key"))

HOST = os.environ.get("SCOUT_HOST", "127.0.0.1")
PORT = int(os.environ.get("SCOUT_PORT", "8765"))


def anthropic_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key.strip()
    try:
        return ANTHROPIC_KEY_FILE.read_text().strip() or None
    except OSError:
        return None
