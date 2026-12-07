"""In-memory store over the per-series extracts, plus map geometry derived from the data itself."""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import config


_DUP_SUFFIX = re.compile(r"\s+\((\d+)\)$")


def clean_team_names(names: dict) -> dict:
    """Drop a feed's numeric duplicate suffix ("MIBR (1)" -> "MIBR") for display.

    The suffix is kept when removing it would give two teams the same name, so
    two different team ids never look identical in the UI.
    """
    stripped = {tid: _DUP_SUFFIX.sub("", n) for tid, n in names.items()}
    counts = Counter(stripped.values())
    return {tid: (stripped[tid] if counts[stripped[tid]] == 1 else names[tid]) for tid in names}


@dataclass
class MapGeo:
    """Geometry learned from the data: spawns, plant zones, and a density silhouette."""
    name: str
    bounds: list
    def_spawn: tuple | None = None
    atk_spawn: tuple | None = None
    plant_zones: list = field(default_factory=list)  # [{"id", "x", "y", "n"}]
    silhouette: dict = field(default_factory=dict)    # {"cell", "cells": [[ix, iy, n], ...]}
    baseline_def_progress: list = field(default_factory=list)  # sorted defender kill progress, league-wide

    def progress(self, x: float, y: float) -> float | None:
        """0 = defender spawn, 1 = attacker spawn (projection onto the spawn axis)."""
        if not (self.def_spawn and self.atk_spawn):
            return None
        dx, dy = self.atk_spawn[0] - self.def_spawn[0], self.atk_spawn[1] - self.def_spawn[1]
        L2 = dx * dx + dy * dy
        if L2 == 0:
            return None
        return ((x - self.def_spawn[0]) * dx + (y - self.def_spawn[1]) * dy) / L2

    def site_name(self, zone_id: str) -> str:
        """"Plant zone 2" -> "B site" when the map has a verified letter in callouts.SITE_LETTERS, else "Site 2"."""
        from .callouts import SITE_LETTERS
        num = zone_id.replace("Plant zone ", "")
        letter = (SITE_LETTERS.get(self.name) or {}).get(num)
        return f"{letter} site" if letter else f"Site {num}"

    def describe(self, x: float, y: float) -> str:
        """Readable location for a zone code, e.g. "Site 2, back" or "Site 1 approach".

        back = defender-spawn side of the plant-zone centre, front = attacker side.
        """
        p = self.progress(x, y)
        if not self.plant_zones:
            return "open map"
        near = min(self.plant_zones, key=lambda z: math.hypot(z["x"] - x, z["y"] - y))
        d = math.hypot(near["x"] - x, near["y"] - y)
        site = self.site_name(near["id"])
        pz = self.progress(near["x"], near["y"])
        rel = (p - pz) if p is not None and pz is not None else None
        if d < 1300:
            if rel is None or abs(rel) < 0.03:
                return site
            return f"{site}, {'front' if rel > 0 else 'back'}"
        for spawn, who in ((self.atk_spawn, "attacker"), (self.def_spawn, "defender")):
            if spawn and math.hypot(spawn[0] - x, spawn[1] - y) < 1800:
                return f"{who} spawn area"
        if rel is not None and d < 3200:
            if rel > 0.12:
                return f"{site} approach"
            if rel < -0.12:
                return f"behind {site}"
            return f"beside {site}, {d / 100:.0f} m"
        if rel is not None and rel > 0.12:
            return f"attacker half, {d / 100:.0f} m from {site}"
        return f"{d / 100:.0f} m from {site}"


def _kmeans(points, k, iters=25):
    if len(points) < k:
        return [(p[0], p[1], 1) for p in points]
    pts = sorted(points)
    cents = [pts[int((i + 0.5) * len(pts) / k)] for i in range(k)]
    for _ in range(iters):
        groups = [[] for _ in range(k)]
        for p in points:
            j = min(range(k), key=lambda i: (p[0] - cents[i][0]) ** 2 + (p[1] - cents[i][1]) ** 2)
            groups[j].append(p)
        cents = [(sum(p[0] for p in g) / len(g), sum(p[1] for p in g) / len(g)) if g else cents[i]
                 for i, g in enumerate(groups)]
    return [(c[0], c[1], len(g)) for c, g in zip(cents, groups)]


THREE_SITE_MAPS = {"haven", "lotus"}


class Store:
    def __init__(self, cache_dir: Path = config.CACHE_DIR, derived_subdir: str = "derived"):
        self.cache_dir = Path(cache_dir)
        self.series: list[dict] = []
        self.synthetic = False
        d = self.cache_dir / derived_subdir
        for f in sorted(d.glob("*.json")) if d.exists() else []:
            try:
                s = json.loads(f.read_text())
            except ValueError:
                continue
            if s.get("games"):
                self.series.append(s)
                self.synthetic = self.synthetic or bool(s.get("synthetic"))
        try:
            self.patches = json.loads((self.cache_dir / "patches.json").read_text())
        except (OSError, ValueError):
            self.patches = {}
        self.games: list[dict] = []
        for s in self.series:
            for g in s["games"]:
                g["_series"] = s
                g["_patch"] = (self.patches.get(g["game_id"]) or {}).get("patch") or g.get("patch")
                self.games.append(g)
        self.team_names = self._team_names()
        self.geo = {m: self._build_geo(m) for m in sorted({g["map"] for g in self.games})}

    # ---------- catalog ----------
    def _team_names(self) -> dict:
        latest = {}
        for g in sorted(self.games, key=lambda g: g["_series"].get("date") or ""):
            for tid, name in g["teams"].items():
                latest[tid] = name
        return clean_team_names(latest)

    def teams(self) -> list[dict]:
        maps = Counter()
        series = defaultdict(set)
        events = defaultdict(set)
        for g in self.games:
            for tid in g["teams"]:
                maps[tid] += 1
                series[tid].add(g["_series"]["series_id"])
                events[tid].add(g["_series"].get("event", ""))
        return sorted(({"id": t, "name": self.team_names.get(t, t), "maps": maps[t], "series": len(series[t]),
                        "events": sorted(events[t])} for t in maps), key=lambda r: (-r["maps"], r["name"]))

    def team_id(self, name_or_id: str | None) -> str | None:
        if not name_or_id:
            return None
        if name_or_id in self.team_names:
            return name_or_id
        for tid, n in self.team_names.items():
            if n and n.lower() == name_or_id.lower():
                return tid
        # The feed's own name ("MIBR (1)") still finds the team after clean_team_names.
        bare = _DUP_SUFFIX.sub("", name_or_id)
        if bare != name_or_id:
            return self.team_id(bare)
        return None

    def games_for(self, team: str, maps=None, event=None, opponent=None, last_n=None) -> list[dict]:
        out = [g for g in self.games if team in g["teams"]]
        if maps:
            out = [g for g in out if g["map"] in maps]
        if event:
            out = [g for g in out if event.lower() in (g["_series"].get("event") or "").lower()]
        if opponent:
            out = [g for g in out if opponent in g["teams"]]
        out.sort(key=lambda g: (g["_series"].get("date") or "", g["number"]))
        if last_n:
            out = out[-int(last_n):]
        return out

    # ---------- geometry ----------
    def _build_geo(self, name: str) -> MapGeo:
        games = [g for g in self.games if g["map"] == name]
        bounds = next((g["bounds"] for g in games if g.get("bounds")), None)
        geo = MapGeo(name=name, bounds=bounds or [0, 0, 1, 1])
        dsp, asp, plants, pts = [], [], [], []
        for g in games:
            for r in g["rounds"]:
                sides = r.get("sides") or {}
                for pid, lo in (r.get("loadout") or {}).items():
                    team = (g["players"].get(pid) or {}).get("team")
                    if lo.get("spawn") and team in sides:
                        (dsp if sides[team] == "defender" else asp).append(lo["spawn"])
            plants += [(p[3], p[4]) for p in g["plants"]]
            pts += [(a[4], a[5]) for a in g["abilities"]]
            pts += [(k[5], k[6]) for k in g["kills"] if k[5] is not None]
            pts += [(k[7], k[8]) for k in g["kills"] if k[7] is not None]
        med = lambda xs: sorted(xs)[len(xs) // 2]
        if dsp:
            geo.def_spawn = (med([p[0] for p in dsp]), med([p[1] for p in dsp]))
        if asp:
            geo.atk_spawn = (med([p[0] for p in asp]), med([p[1] for p in asp]))
        if plants:
            k = 3 if name in THREE_SITE_MAPS else 2
            zones = sorted(_kmeans(plants, k), key=lambda z: (z[0], z[1]))
            geo.plant_zones = [{"id": f"Plant zone {i + 1}", "x": round(z[0]), "y": round(z[1]), "n": z[2]}
                               for i, z in enumerate(zones)]
        cell = 200
        if bounds:  # drop rare off-map samples (e.g. players outside the playable area)
            mx, my = 0.05 * (bounds[2] - bounds[0]), 0.05 * (bounds[3] - bounds[1])
            pts = [(x, y) for x, y in pts if bounds[0] - mx <= x <= bounds[2] + mx and bounds[1] - my <= y <= bounds[3] + my]
        sil = Counter((int(x // cell), int(y // cell)) for x, y in pts)
        geo.silhouette = {"cell": cell, "cells": [[ix, iy, n] for (ix, iy), n in sil.items()]}
        prog = []
        for g in games:
            for k in g["kills"]:
                rnd = next((r for r in g["rounds"] if r["n"] == k[0]), None)
                team = (g["players"].get(k[2]) or {}).get("team")
                if rnd and k[5] is not None and (rnd.get("sides") or {}).get(team) == "defender":
                    p = geo.progress(k[5], k[6])
                    if p is not None:
                        prog.append(p)
        geo.baseline_def_progress = sorted(prog)
        return geo

    def percentile(self, map_name: str, p: float) -> float | None:
        arr = self.geo[map_name].baseline_def_progress
        if not arr:
            return None
        return arr[min(len(arr) - 1, int(p * len(arr)))]
