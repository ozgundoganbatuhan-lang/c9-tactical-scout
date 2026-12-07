"""Replay official GRID VALORANT series feeds into compact per-game extracts.

One extract per series is written to ``.cache/derived/{series_id}.json``. The
extract keeps only what the scouting engine needs (rounds, sides, loadouts,
ability casts with positions, kills with weapons and positions, plants), which
turns a ~250 MB feed into a few hundred KB.

Extracts contain licensed data and are git-ignored. Run:

    python -m scout.ingest                      # every VALORANT series present locally
    python -m scout.ingest --event "VCT Americas"
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from . import config
from .gridfeed import iter_events, read_jsonl

EXTRACT_VERSION = 3


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _pos(state: dict | None):
    if not state:
        return None
    p = (state.get("game") or {}).get("position") or state.get("position")
    if not p or p.get("x") is None:
        return None
    return [round(p["x"], 1), round(p["y"], 1)]


def load_supplement(path: Path) -> dict:
    """grid_event_id -> (x, y, view_x, view_y, quality) using the best frame."""
    out = {}
    if not path or not Path(path).exists():
        return out
    for rec in read_jsonl(path):
        gid = rec.get("grid_event_id")
        if not gid:
            continue
        q = rec.get("quality")
        src = rec.get("interpolated")
        if q == "gap_exceeded":
            frames = [f for f in (rec.get("frame_before"), rec.get("frame_after")) if f]
            src = min(frames, key=lambda f: abs(f.get("offset_ms") or 0)) if frames else None
        if not src or not src.get("position"):
            continue
        p, v = src["position"], src.get("view") or {}
        out[gid] = (round(p["x"], 1), round(p["y"], 1), round(v.get("x", 0.0), 3), round(v.get("y", 0.0), 3), q)
    return out


class _Game:
    def __init__(self, gid: str, number: int):
        self.id = gid
        self.number = number
        self.map = None
        self.bounds = None
        self.teams: dict[str, str] = {}
        self.players: dict[str, dict] = {}
        self.rounds: dict[int, dict] = {}
        self.abilities: list = []
        self.kills: list = []
        self.op_shots: list = []
        self.plants: list = []

    def to_json(self) -> dict:
        rounds = [self.rounds[k] for k in sorted(self.rounds) if self.rounds[k].get("live_at")]
        live = {r["n"]: r["live_at"] for r in rounds}

        def rel(rows, ti=1):  # absolute timestamps -> seconds since the barrier dropped
            out = []
            for row in rows:
                if row[0] in live:
                    row = list(row)
                    row[ti] = round(row[ti] - live[row[0]], 2)
                    out.append(row)
            return out

        for r in rounds:
            if r.get("op_pickups"):
                r["op_pickups"] = [[pid, round(t - r["live_at"], 2)] for pid, t in r["op_pickups"]]
        return {
            "game_id": self.id,
            "number": self.number,
            "map": self.map,
            "bounds": self.bounds,
            "teams": self.teams,
            "players": self.players,
            "rounds": rounds,
            "abilities": rel(self.abilities),
            "kills": rel(self.kills),
            "op_shots": rel(self.op_shots),
            "plants": rel(self.plants),
        }


def _find_game(series_state: dict, gid: str | None) -> dict | None:
    games = (series_state or {}).get("games") or []
    if gid:
        for g in games:
            if g.get("id") == gid:
                return g
    live = [g for g in games if g.get("started") and not g.get("finished")]
    return (live or games or [None])[-1]


def replay_series(feed: Path, supplement: Path | None = None) -> dict:
    """Replay one GRID series feed (official envelope schema) into game extracts."""
    supp = load_supplement(supplement) if supplement else {}
    games: dict[str, _Game] = {}
    rolled_back: set[str] = set()
    cur_game: _Game | None = None
    cur_round = 0
    series_id = None
    sessions = 0

    def game_for(ev) -> _Game | None:
        nonlocal cur_game
        delta_games = (ev.get("seriesStateDelta") or {}).get("games") or []
        gid = delta_games[0].get("id") if delta_games else None
        if gid and gid in games:
            cur_game = games[gid]
        return cur_game

    for env, ev in iter_events(feed):
        series_id = series_id or env.get("seriesId")
        et = ev.get("type", "")
        if et == "grid-started-feed":
            sessions += 1
            if sessions > 1:  # second session: a separate, usually invalid fragment
                break
            continue
        if et == "series-!started-game":
            rolled_back.add((ev.get("target") or {}).get("id"))
            continue
        if et == "series-started-game":
            gid = ev["target"]["id"]
            if gid not in games:
                games[gid] = _Game(gid, len(games) + 1)
            cur_game = games[gid]
            cur_round = 0
            continue

        g = game_for(ev)
        if g is None:
            continue
        t_abs = _ts(env["occurredAt"])

        if ev.get("includesFullState") and ev.get("seriesState"):
            gs = _find_game(ev["seriesState"], g.id)
            if gs:
                m = gs.get("map") or {}
                if m.get("name"):
                    g.map = m["name"]
                    b = m.get("bounds") or {}
                    if b.get("min"):
                        g.bounds = [b["min"]["x"], b["min"]["y"], b["max"]["x"], b["max"]["y"]]
                for team in gs.get("teams") or []:
                    g.teams[team["id"]] = team.get("name")
                    for p in team.get("players") or []:
                        ch = (p.get("character") or {}).get("id")
                        info = g.players.setdefault(p["id"], {"name": p.get("name"), "team": team["id"], "agent": ch})
                        if ch:
                            info["agent"] = ch

        if et in ("game-started-round", "round-started-freezetime"):
            seq = ((ev.get("target") if et == "game-started-round" else ev.get("actor")) or {}).get("state", {}).get("sequenceNumber")
            cur_round = seq or cur_round + 1
            g.rounds.setdefault(cur_round, {"n": cur_round})
            continue

        if et == "round-ended-freezetime":
            seq = (ev.get("actor") or {}).get("state", {}).get("sequenceNumber") or cur_round
            cur_round = seq
            r = g.rounds.setdefault(seq, {"n": seq})
            r["live_at"] = t_abs
            gs = _find_game(ev.get("seriesState") or {}, g.id) if ev.get("includesFullState") else None
            if gs:
                r["sides"] = {t["id"]: t.get("side") for t in gs.get("teams") or []}
                loadout = {}
                for team in gs.get("teams") or []:
                    for p in team.get("players") or []:
                        items = {it.get("id") for it in (p.get("inventory") or {}).get("items") or []}
                        loadout[p["id"]] = {
                            "op": "operator" in items,
                            "odin": "odin" in items,
                            "value": p.get("loadoutValue"),
                            "spawn": _pos(p),
                        }
                r["loadout"] = loadout
            continue

        r = g.rounds.get(cur_round)
        t_rel = t_abs  # converted to round-relative seconds in _Game.to_json

        if et == "team-won-round" and r is not None:
            r["winner"] = ev["actor"]["id"]
            r["win_type"] = ((ev["actor"].get("stateDelta") or {}).get("round") or {}).get("winType")
        elif et == "player-used-ability":
            actor = ev["actor"]
            pos = supp.get(ev.get("id"))
            if pos:
                x, y, vx, vy, q = pos
            else:
                p = _pos(actor.get("state"))
                if not p:
                    continue
                x, y, vx, vy, q = p[0], p[1], 0.0, 0.0, "grid"
            g.abilities.append([cur_round, t_rel, actor["id"], ev["target"]["id"], x, y, vx, vy, q])
        elif et == "player-killed-player":
            actor, target = ev["actor"], ev["target"]
            rd = (actor.get("stateDelta") or {}).get("round") or {}
            wk = rd.get("weaponKills") or ((actor.get("stateDelta") or {}).get("game") or {}).get("weaponKills") or {}
            weapon = next(iter(wk), None)
            kp, vp = _pos(actor.get("state")), _pos(target.get("state"))
            g.kills.append([cur_round, t_rel, actor["id"], target["id"], weapon,
                            kp[0] if kp else None, kp[1] if kp else None,
                            vp[0] if vp else None, vp[1] if vp else None, bool(rd.get("firstKill"))])
        elif et == "player-damaged-player":
            actor = ev["actor"]
            srcs = ((actor.get("stateDelta") or {}).get("round") or {}).get("damageDealtSources") or []
            if any((s.get("source") or {}).get("name") == "operator" for s in srcs):
                p = _pos(actor.get("state"))
                if p:
                    g.op_shots.append([cur_round, t_rel, actor["id"], p[0], p[1]])
        elif et == "player-completed-plantBomb":
            p = _pos(ev["actor"].get("state"))
            if p:
                g.plants.append([cur_round, t_rel, ev["actor"]["id"], p[0], p[1]])
        elif et == "player-pickedUp-item" and (ev.get("target") or {}).get("id") == "operator" and r is not None:
            r.setdefault("op_pickups", []).append([ev["actor"]["id"], t_abs])

    out_games = [g.to_json() for gid, g in games.items() if gid not in rolled_back and g.map]
    for i, g in enumerate(out_games, 1):
        g["number"] = i
    return {"series_id": series_id, "games": out_games, "version": EXTRACT_VERSION}


def _series_index(data_dir: Path) -> list[dict]:
    with open(data_dir / "val" / "series.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _patches(data_dir: Path) -> dict:
    out = {}
    path = data_dir / "meta" / "games.csv"
    if path.exists():
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("title") == "val":
                    out[row["game_id"]] = {"patch": row.get("patch"), "valid": row.get("session_valid")}
    return out


def _ingest_one(row: dict, data_dir: str, cache_dir: str) -> tuple[str, str]:
    data_dir, cache_dir = Path(data_dir), Path(cache_dir)
    feed = data_dir / row["file"]
    supp = data_dir / row["ability_supplement"] if row.get("ability_supplement") else None
    out = replay_series(feed, supp)
    out.update({"event": row["event"], "stage": row["stage"], "date": row["scheduled_start"], "teams_label": row["teams"]})
    target = cache_dir / "derived" / f"{row['series_id']}.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":")))
    os.replace(tmp, target)
    return row["series_id"], f"{len(out['games'])} maps"


def ingest(data_dir: Path = config.DATA_DIR, cache_dir: Path = config.CACHE_DIR, event_filter: str | None = None,
           force: bool = False, workers: int | None = None, log=print) -> int:
    data_dir, cache_dir = Path(data_dir), Path(cache_dir)
    (cache_dir / "derived").mkdir(parents=True, exist_ok=True)
    rows = [r for r in _series_index(data_dir) if (data_dir / r["file"]).exists()]
    if event_filter:
        rows = [r for r in rows if event_filter.lower() in r["event"].lower()]
    todo = []
    for r in rows:
        target = cache_dir / "derived" / f"{r['series_id']}.json"
        if not force and target.exists():
            try:
                if json.loads(target.read_text()).get("version") == EXTRACT_VERSION:
                    continue
            except ValueError:
                pass
        todo.append(r)
    log(f"[ingest] {len(rows)} series available locally, {len(todo)} to process")
    t0 = time.time()
    done = 0
    with ProcessPoolExecutor(max_workers=workers or max(1, (os.cpu_count() or 2) - 1)) as pool:
        futs = {pool.submit(_ingest_one, r, str(data_dir), str(cache_dir)): r for r in todo}
        for fut in as_completed(futs):
            r = futs[fut]
            try:
                sid, msg = fut.result()
                done += 1
                log(f"[ingest] {done}/{len(todo)} {sid} {r['teams']} ({msg})")
            except Exception as exc:  # keep going; one broken feed must not stop the batch
                log(f"[ingest] FAILED {r['series_id']}: {exc!r}")
    # patch lookup is tiny: store once
    (cache_dir / "patches.json").write_text(json.dumps(_patches(data_dir)))
    log(f"[ingest] done in {time.time() - t0:.0f}s")
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(config.DATA_DIR))
    ap.add_argument("--cache-dir", default=str(config.CACHE_DIR))
    ap.add_argument("--event", default=None, help="substring filter on the event name")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if not (Path(a.data_dir) / "val" / "series.csv").exists():
        print(f"GRID data not found at {a.data_dir}. See README 'Get the official data'.", file=sys.stderr)
        return 2
    ingest(Path(a.data_dir), Path(a.cache_dir), a.event, a.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
