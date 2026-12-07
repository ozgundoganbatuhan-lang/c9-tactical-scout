#!/usr/bin/env python3
"""Refuse to commit licensed GRID data.

The Sky's The Limit data license forbids committing the GRID feeds, the ability
supplement, or anything derived from them (the `.cache/` extracts) to a project repo.

Usage:
    python scripts/check_no_grid_data.py            # check staged files (pre-commit mode)
    python scripts/check_no_grid_data.py --all      # check everything git would track
    python scripts/check_no_grid_data.py --install  # install as .git/hooks/pre-commit
    python scripts/check_no_grid_data.py --dir dist/demo  # check every file in a folder (the static demo export)

Exit code 1 and a list of offending paths if anything looks like GRID data.
Standard library only, so it runs before the venv exists.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_SUFFIXES = {".zst", ".jsonl", ".parquet", ".sqlite", ".duckdb", ".ndjson"}
DATA_DIRS = {".cache", "stl-hackathon-2026-grid-starter", "val", "val-ability-supplements", "lol", "synthetic-data"}
DATA_NAME = re.compile(r"(events_\d+_grid|series\.csv$|games\.csv$|patches\.json$)")
MAX_BYTES = 5 * 1024 * 1024       # nothing in this repo should be this large
# Content sniff: a GRID envelope or one of our per-series extracts saved under another name.
SNIFF = (b'"seriesStateDelta"', b'"sequenceNumber"', b'"grid_event_id"', b'"op_shots"')
TEXT_SUFFIXES = {".json", ".csv", ".txt", ".ndjson", ""}


def violation(rel: str, root: Path = ROOT) -> str | None:
    """Return the reason `rel` (a repo-relative path) must not be committed, or None."""
    p = Path(rel)
    parts = set(p.parts[:-1])
    if p.suffix.lower() in DATA_SUFFIXES:
        return f"data file type {p.suffix}"
    if parts & DATA_DIRS:
        return f"inside data directory {sorted(parts & DATA_DIRS)[0]}/"
    if DATA_NAME.search(p.name):
        return "GRID data file name"
    f = root / p
    try:
        if f.is_file():
            if f.stat().st_size > MAX_BYTES:
                return f"larger than {MAX_BYTES // 1024 // 1024} MB"
            if p.suffix.lower() in TEXT_SUFFIXES:
                head = f.open("rb").read(65536)
                if any(s in head for s in SNIFF):
                    return "content looks like a GRID feed or extract"
    except OSError:
        pass
    return None


def violations(paths, root: Path = ROOT) -> list[tuple[str, str]]:
    return [(p, why) for p in paths if p and (why := violation(p, root))]


def _git(*args: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout
    return [line for line in out.split("\0") if line]


def main(argv: list[str]) -> int:
    if "--install" in argv:
        hook = ROOT / ".git" / "hooks" / "pre-commit"
        if not hook.parent.exists():
            print("No .git directory here: run `git init` first.", file=sys.stderr)
            return 2
        hook.write_text("#!/bin/sh\nexec python3 \"$(git rev-parse --show-toplevel)/scripts/check_no_grid_data.py\"\n")
        hook.chmod(0o755)
        print(f"Installed {hook}")
        return 0
    if "--dir" in argv:
        i = argv.index("--dir")
        if i + 1 >= len(argv):
            print("--dir needs a folder", file=sys.stderr)
            return 2
        folder = Path(argv[i + 1]).resolve()
        if not folder.is_dir():
            print(f"check_no_grid_data: {folder} is not a folder", file=sys.stderr)
            return 2
        paths = sorted(str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file())
        bad = violations(paths, root=folder)
        if bad:
            print(f"BLOCKED: these files in {folder} look like licensed GRID data:", file=sys.stderr)
            for p, why in bad:
                print(f"  {p}  ({why})", file=sys.stderr)
            return 1
        print(f"check_no_grid_data: {len(paths)} file(s) in {folder} checked, no GRID data.")
        return 0
    try:
        if "--all" in argv:
            paths = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        else:
            paths = _git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"check_no_grid_data: git not available here ({exc})", file=sys.stderr)
        return 2
    bad = violations(paths)
    if bad:
        print("BLOCKED: these files look like licensed GRID data and must not be committed:", file=sys.stderr)
        for p, why in bad:
            print(f"  {p}  ({why})", file=sys.stderr)
        print("Move them outside the repo or add them to .gitignore, then `git rm --cached <file>`.", file=sys.stderr)
        return 1
    print(f"check_no_grid_data: {len(paths)} file(s) checked, no GRID data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
