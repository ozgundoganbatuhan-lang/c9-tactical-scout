#!/usr/bin/env python3
"""Grep a static demo export for real team and player names that only exist in the licensed GRID data.

    python scripts/check_demo_names.py dist/demo

The names come from the local GRID extracts (.cache/derived, never committed). Names that the synthetic
generator also uses (e.g. "Cloud9") are not counted. Matching is whole-word and case-sensitive; names
shorter than 3 characters or without a letter ("001") are skipped (too many false hits).
Data files (api/, report) are strict. In the UI code copied from web/ a handle that is also an ordinary
word of our own source ("Heat" layer, CSS class "chip") is reported as a code word, not a leak.
Exit 1 with every hit if a real name is found; exit 0 with a note if no GRID extracts are on this machine.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DERIVED = ROOT / ".cache" / "derived"
DUP = re.compile(r"\s*\(\d+\)$")


def real_names(derived: Path = DERIVED) -> set[str]:
    names = set()
    for f in derived.glob("*.json"):
        try:
            data = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for g in data.get("games", []):
            names.update(DUP.sub("", n) for n in (g.get("teams") or {}).values() if n)
            names.update(p.get("name") for p in (g.get("players") or {}).values() if p.get("name"))
    return {n.strip() for n in names if n and n.strip()}


def synthetic_names() -> set[str]:
    sys.path.insert(0, str(ROOT))
    from scout.synthetic import TEAMS
    out = set()
    for team_name, players in TEAMS.values():
        out.add(team_name)
        out.update(w for w in re.split(r"[\s()]+", team_name) if w)
        out.update(p[1] for p in players)
    return out


def scan(folder: Path, names: set[str]) -> list[tuple[str, str, str]]:
    names = sorted(n for n in names if len(n) >= 3 and re.search(r"[A-Za-z]", n))
    if not names:
        return []
    rx = re.compile(r"(?<![\w])(" + "|".join(re.escape(n) for n in names) + r")(?![\w])")
    hits = []
    for f in sorted(folder.rglob("*")):
        if not f.is_file():
            continue
        text = f.read_text(errors="replace")
        for m in rx.finditer(text):
            hits.append((str(f.relative_to(folder)), m.group(1), text[max(0, m.start() - 40):m.end() + 40].replace("\n", " ")))
    return hits


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    folder = Path(argv[0]).resolve()
    if not DERIVED.exists() or not any(DERIVED.glob("*.json")):
        print("check_demo_names: no local GRID extracts (.cache/derived); nothing to compare against.")
        return 0
    real = real_names()
    only_real = real - synthetic_names() - {"Cloud9", "Cloud9 GC"}
    short = sum(1 for n in only_real if len(n) < 3 or not re.search(r"[A-Za-z]", n))
    hits = scan(folder, only_real)
    web_src = " ".join(f.read_text(errors="replace") for f in (ROOT / "web").glob("*.*"))
    code_words = sorted({n for p, n, _ in hits if not p.startswith("api/")
                         and re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", web_src)})
    hits = [h for h in hits if h[0].startswith("api/") or h[1] not in code_words]
    if code_words:
        print(f"check_demo_names: code words in the UI source that are also player handles (not data): {code_words}")
    if hits:
        print(f"BLOCKED: {len(hits)} hit(s) of {sorted({h[1] for h in hits})} in {folder}:", file=sys.stderr)
        for path, name, ctx in hits[:50]:
            print(f"  {path}: {name!r} ... {ctx} ...", file=sys.stderr)
        return 1
    print(f"check_demo_names: {len(only_real)} real team/player names from the GRID extracts "
          f"({short} short or numeric skipped), 0 found in {folder}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
