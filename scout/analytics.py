"""Scouting analytics: utility placement engine and Operator profiler.

Every number returned carries its evidence (numerator, denominator, rounds,
maps, series) so the UI can always show *how strongly* a pattern is supported.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .store import Store
from .taxonomy import CLASS_ORDER, PLACED_AT_CASTER, pretty, role, utility_class

ZONE_RADIUS = 650  # cm: casts within ~6.5 m of a zone centre belong to it
HEAT_CELL = 300    # cm per heatmap cell
CLASS_PREFIX = {"placeable": "P", "recon": "R", "smoke": "S", "stall": "D", "flash": "F", "other": "M"}
TIME_BUCKETS = [("buy phase", -999, 0), ("0-20s", 0, 20), ("20-40s", 20, 40), ("40s+", 40, 999)]


def wilson_low(k: int, n: int, z: float = 1.64) -> float:
    """Lower bound of a 90% Wilson interval: penalises tendencies built on tiny samples."""
    if n == 0:
        return 0.0
    p = k / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / den)


def wilson_interval(k: int, n: int, z: float = 1.64) -> tuple[float, float]:
    """90% Wilson score interval (lo, hi) as fractions."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / den), min(1.0, (centre + margin) / den)


def ci_pct(k: int, n: int) -> list[int]:
    lo, hi = wilson_interval(k, n)
    return [round(100 * lo), round(100 * hi)]


SMALL_N = 12  # below this, show counts ("4/8 duels") instead of percentages


def confidence(k: int, n: int) -> str:
    lo = wilson_low(k, n)
    if n >= 30 and lo >= 0.35:
        return "high"
    if n >= 12 and lo >= 0.2:
        return "medium"
    return "low"


def bucket(t):
    if t is None:
        return None
    for name, a, b in TIME_BUCKETS:
        if a <= t < b:
            return name
    return None


@dataclass
class Filters:
    team: str
    maps: list = field(default_factory=list)
    side: str | None = None          # "attacker" | "defender" | None
    player: str | None = None
    agent: str | None = None
    cls: list = field(default_factory=list)
    ability: str | None = None
    t0: float | None = None
    t1: float | None = None
    event: str | None = None
    opponent: str | None = None
    last_n: int | None = None

    @classmethod
    def from_query(cls, q: dict, store: Store) -> "Filters":
        def one(k):
            v = q.get(k)
            if isinstance(v, list):
                v = v[0] if v else None
            return v or None

        def many(k):
            v = q.get(k) or []
            if isinstance(v, str):
                v = [v]
            out = []
            for item in v:
                out += [s for s in item.split(",") if s]
            return out

        def num(k):
            v = one(k)
            try:
                return float(v) if v is not None else None
            except ValueError:
                return None

        team = store.team_id(one("team")) or one("team")
        return cls(team=team, maps=many("map"), side=one("side"), player=one("player"), agent=one("agent"),
                   cls=many("cls"), ability=one("ability"), t0=num("t0"), t1=num("t1"), event=one("event"),
                   opponent=store.team_id(one("opponent")), last_n=int(num("last_n")) if num("last_n") else None)


def _rounds(g: dict, team: str, side: str | None):
    for r in g["rounds"]:
        s = (r.get("sides") or {}).get(team)
        if s and (side is None or s == side):
            yield r, s


def sample(store: Store, f: Filters) -> dict:
    games = store.games_for(f.team, f.maps, f.event, f.opponent, f.last_n)
    by_side = Counter()
    for g in games:
        for _, s in _rounds(g, f.team, None):
            by_side[s] += 1
    rounds = by_side["attacker"] + by_side["defender"] if not f.side else by_side[f.side]
    return {"series": len({g["_series"]["series_id"] for g in games}), "maps": len(games), "rounds": rounds,
            "rounds_by_side": dict(by_side),
            "date_range": [games[0]["_series"].get("date"), games[-1]["_series"].get("date")] if games else None}


def _zones(points, store: Store, map_name: str | None, max_zones=8, radius=ZONE_RADIUS, prefix="Z"):
    """Greedy density clustering: repeatedly take the densest cell and absorb casts within ZONE_RADIUS."""
    remaining = list(points)
    zones = []
    while remaining and len(zones) < max_zones:
        cells = Counter((int(p["x"] // 400), int(p["y"] // 400)) for p in remaining)
        (cx, cy), _ = cells.most_common(1)[0]
        cxw, cyw = (cx + 0.5) * 400, (cy + 0.5) * 400
        for _ in range(3):  # recentre on the mean of members
            members = [p for p in remaining if math.hypot(p["x"] - cxw, p["y"] - cyw) <= radius]
            if not members:
                break
            cxw = sum(p["x"] for p in members) / len(members)
            cyw = sum(p["y"] for p in members) / len(members)
        members = [p for p in remaining if math.hypot(p["x"] - cxw, p["y"] - cyw) <= radius]
        if len(members) < 3:
            break
        ids = {id(p) for p in members}
        remaining = [p for p in remaining if id(p) not in ids]
        zones.append({"x": round(cxw), "y": round(cyw), "members": members})
    for i, z in enumerate(zones):
        z["label"] = f"{prefix}{i + 1}"
        geo = store.geo.get(map_name) if map_name else None
        z["where"] = geo.describe(z["x"], z["y"]) if geo else ""
    return zones


def utility(store: Store, f: Filters, max_points: int = 3000) -> dict:
    games = store.games_for(f.team, f.maps, f.event, f.opponent, f.last_n)
    smp = sample(store, f)
    pts = []
    round_keys_by_side = Counter()
    game_rounds = []  # [(game_id, rounds on the filtered side)], oldest first: the trend check's denominators
    for g in games:
        sides = {r["n"]: s for r, s in _rounds(g, f.team, f.side)}
        game_rounds.append((g["game_id"], len(sides)))
        for s in sides.values():
            round_keys_by_side[s] += 1
        for a in g["abilities"]:
            rn, t, pid, ab, x, y, vx, vy, q = a
            if rn not in sides:
                continue
            p = g["players"].get(pid) or {}
            if p.get("team") != f.team:
                continue
            c = utility_class(ab)
            if f.cls and c not in f.cls:
                continue
            if not f.cls and c == "other":
                continue
            if f.ability and ab != f.ability:
                continue
            if f.player and pid != f.player:
                continue
            if f.agent and p.get("agent") != f.agent:
                continue
            if f.t0 is not None and (t is None or t < f.t0):
                continue
            if f.t1 is not None and (t is None or t > f.t1):
                continue
            pts.append({"x": x, "y": y, "vx": vx, "vy": vy, "t": t, "ab": ab, "cls": c, "pid": pid,
                        "player": p.get("name"), "agent": p.get("agent"), "side": sides[rn],
                        "rk": (g["game_id"], rn), "map": g["map"], "q": q})
    map_name = f.maps[0] if len(f.maps) == 1 else None
    denom = smp["rounds"]
    zones = []
    prefix = (CLASS_PREFIX.get(f.cls[0], "U") if len(f.cls) == 1 else "U") + ({"defender": "d", "attacker": "a"}.get(f.side, ""))
    for z in _zones(pts, store, map_name, prefix=prefix) if map_name else []:
        m = z.pop("members")
        rk = {p["rk"] for p in m}
        per_game = Counter(gid for gid, _ in rk)
        ab = Counter(p["ab"] for p in m)
        top_ab = ab.most_common(1)[0][0]
        top_members = [p for p in m if p["ab"] == top_ab]   # "Turret by X": X must be who casts the turret
        who = Counter((p["player"], p["agent"]) for p in top_members)
        tb = Counter(bucket(p["t"]) for p in m)
        vx = sum(p["vx"] for p in m) / len(m)
        vy = sum(p["vy"] for p in m) / len(m)
        times = sorted(p["t"] for p in m if p["t"] is not None)
        (top_player, top_agent), top_n = who.most_common(1)[0]
        z.update({
            "casts": len(m), "rounds_with": len(rk), "rounds_total": denom,
            "pct": round(100 * len(rk) / denom, 1) if denom else 0,
            "confidence": confidence(len(rk), denom),
            "top_ability": ab.most_common(1)[0][0], "abilities": ab.most_common(4),
            "top_player": top_player, "top_agent": top_agent, "player_share": round(100 * top_n / len(top_members)),
            "timing": {b[0]: tb.get(b[0], 0) for b in TIME_BUCKETS},
            "median_t": times[len(times) // 2] if times else None,
            "aim": [round(vx, 3), round(vy, 3)],
            "placed_at_caster": ab.most_common(1)[0][0] in PLACED_AT_CASTER,
            # Per map, oldest first: [rounds with a cast in this zone, rounds]. Sums to rounds_with / rounds_total.
            "by_game": [[per_game.get(gid, 0), n] for gid, n in game_rounds],
        })
        zones.append(z)
    hist = Counter()
    for p in pts:
        if p["t"] is not None:
            hist[max(-30, min(100, int(p["t"] // 5) * 5))] += 1
    heat = Counter((int(p["x"] // HEAT_CELL), int(p["y"] // HEAT_CELL)) for p in pts)
    out_pts = []
    if max_points:
        step = max(1, len(pts) // max_points)
        out_pts = [{k: p[k] for k in ("x", "y", "vx", "vy", "t", "ab", "cls", "player", "agent", "side")}
                   for p in pts[::step]]
    return {
        "sample": smp, "casts": len(pts),
        "by_class": dict(Counter(p["cls"] for p in pts)),
        "heat": {"cell": HEAT_CELL, "cells": [[ix, iy, n] for (ix, iy), n in heat.items()]},
        "points": out_pts, "zones": zones,
        "timing": sorted(hist.items()),
        "by_player": [{"player": n, "agent": a, "casts": c} for (n, a), c in
                      Counter((p["player"], p["agent"]) for p in pts).most_common(10)],
    }


def operator(store: Store, f: Filters) -> dict:
    """Operator profiler: buy/possession rate, holders, hand-offs, engagement zones and timing.

    Engagements = Operator kills plus Operator damage events (deduplicated per player within
    1.5 s), so a zone is supported by every duel the Op took there, not only the ones it won.
    """
    games = store.games_for(f.team, f.maps, f.event, f.opponent, f.last_n)
    by_side = {"attacker": Counter(), "defender": Counter()}
    holders = Counter()
    holder_agent = {}
    shifts = 0
    op_game_rounds = 0
    kills, deaths, engagements, footprint = [], [], [], []
    pickups = 0
    by_game = {"attacker": [], "defender": []}  # per map, oldest first: [Op rounds, rounds] (trend check)
    for g in games:
        prev = None
        game_c = {"attacker": [0, 0], "defender": [0, 0]}
        for side_name, cell in game_c.items():
            by_game[side_name].append(cell)  # filled in as this map's rounds are read
        for r, s in _rounds(g, f.team, f.side):
            lo = r.get("loadout") or {}
            mine = [pid for pid in lo if (g["players"].get(pid) or {}).get("team") == f.team]
            ops = [pid for pid in mine if lo[pid].get("op")]
            odin = any(lo[pid].get("odin") for pid in mine)
            side_c = by_side[s]
            side_c["rounds"] += 1
            game_c[s][1] += 1
            game_c[s][0] += bool(ops)
            won = r.get("winner") == f.team
            if ops:
                side_c["op"] += 1
                side_c["op_won"] += won
                for pid in ops:
                    pl = g["players"].get(pid) or {}
                    holders[pl.get("name")] += 1
                    holder_agent.setdefault(pl.get("name"), Counter())[pl.get("agent")] += 1
                if prev is not None and set(ops) != prev:
                    shifts += 1
                prev = set(ops)
                op_game_rounds += 1
            else:
                side_c["no_op_won"] += won
            if odin:
                side_c["odin"] += 1
            pickups += sum(1 for pid, _ in r.get("op_pickups") or []
                           if (g["players"].get(pid) or {}).get("team") == f.team)
            op_owner = set(ops)
            rk = [k for k in g["kills"] if k[0] == r["n"]]
            first_death = min(rk, key=lambda k: k[1] if k[1] is not None else 1e9) if rk else None
            round_eng = []
            for k in sorted(rk, key=lambda k: 0 if k[4] == "operator" else 1):
                killer = g["players"].get(k[2]) or {}
                if k[4] == "operator" and killer.get("team") == f.team and k[5] is not None:
                    rec = {"x": k[5], "y": k[6], "t": k[1], "side": s, "player": killer.get("name"),
                           "agent": killer.get("agent"), "first": k[9], "map": g["map"], "kill": True, "pid": k[2]}
                    kills.append(rec)
                    round_eng.append(rec)
                if k[3] in op_owner and k[7] is not None:
                    victim = g["players"].get(k[3]) or {}
                    d = {"x": k[7], "y": k[8], "t": k[1], "side": s, "player": victim.get("name"),
                         "opening": first_death is k, "map": g["map"]}
                    deaths.append(d)
                    # a lost duel is still an engagement taken from that spot
                    round_eng.append({"x": k[7], "y": k[8], "t": k[1], "side": s, "player": victim.get("name"),
                                      "agent": victim.get("agent"), "first": False, "map": g["map"],
                                      "kill": False, "pid": k[3]})
            for sh in g.get("op_shots") or []:
                if sh[0] != r["n"]:
                    continue
                pl = g["players"].get(sh[2]) or {}
                if pl.get("team") != f.team:
                    continue
                if any(e["pid"] == sh[2] and e["t"] is not None and sh[1] is not None and abs(e["t"] - sh[1]) < 1.5
                       for e in round_eng):
                    continue
                round_eng.append({"x": sh[3], "y": sh[4], "t": sh[1], "side": s, "player": pl.get("name"),
                                  "agent": pl.get("agent"), "first": False, "map": g["map"], "kill": False,
                                  "pid": sh[2]})
            engagements += round_eng
            if op_owner:
                for a in g["abilities"]:
                    if a[0] == r["n"] and a[2] in op_owner and a[1] is not None and a[1] >= 0:
                        footprint.append({"x": a[4], "y": a[5], "t": a[1], "side": s})
    smp = sample(store, f)
    map_name = f.maps[0] if len(f.maps) == 1 else None
    geo = store.geo.get(map_name) if map_name else None
    p70 = store.percentile(map_name, 0.7) if map_name else None
    p40 = store.percentile(map_name, 0.4) if map_name else None
    for k in engagements:
        k["stance"] = None
        if geo and k["side"] == "defender" and p70 is not None:
            pr = geo.progress(k["x"], k["y"])
            if pr is not None:
                k["stance"] = "aggressive" if pr >= p70 else ("passive" if pr <= p40 else "standard")
    zones = []
    if map_name:
        for z in _zones(engagements, store, map_name, max_zones=5, radius=900, prefix="O"):
            m = z.pop("members")
            tb = Counter(bucket(p["t"]) for p in m)
            who = Counter(p["player"] for p in m)
            stance = Counter(p["stance"] for p in m if p["stance"])
            z.update({"engagements": len(m), "kills": sum(1 for p in m if p["kill"]),
                      "timing": {b[0]: tb.get(b[0], 0) for b in TIME_BUCKETS},
                      "top_player": who.most_common(1)[0][0],
                      "player_share": round(100 * who.most_common(1)[0][1] / len(m)),
                      "stance": stance.most_common(1)[0][0] if stance else None,
                      "sides": dict(Counter(p["side"] for p in m)),
                      "first_kills": sum(1 for p in m if p["first"])})
            zones.append(z)
    tb_all = Counter(bucket(k["t"]) for k in engagements)
    stance_all = Counter(k["stance"] for k in engagements if k["stance"])
    total_op_rounds = sum(v["op"] for v in by_side.values())
    for k in engagements:
        k.pop("pid", None)
    rate = {}
    for s, v in by_side.items():
        no_op = v["rounds"] - v["op"]
        rate[s] = {"rounds": v["rounds"], "op": v["op"], "odin": v["odin"],
                   "pct": round(100 * v["op"] / v["rounds"], 1) if v["rounds"] else 0,
                   "confidence": confidence(v["op"], v["rounds"]),
                   "win_with": _pct(v["op_won"], v["op"]), "win_without": _pct(v["no_op_won"], no_op),
                   "n_without": no_op}
    return {
        "sample": smp, "rate": rate, "by_game": by_game,
        "holders": [{"player": p, "rounds": n, "share": round(100 * n / total_op_rounds) if total_op_rounds else 0,
                     "agent": holder_agent[p].most_common(1)[0][0]} for p, n in holders.most_common(6)],
        "shifts": shifts, "op_rounds": op_game_rounds, "pickups": pickups,
        "kills": kills, "engagements": engagements, "deaths": deaths, "footprint": footprint[:3000],
        "opening_deaths": sum(1 for d in deaths if d["opening"]),
        "kill_timing": {b[0]: tb_all.get(b[0], 0) for b in TIME_BUCKETS},
        "stance": dict(stance_all), "zones": zones,
    }


BASELINE_MIN_ROUNDS = 24


def league_baseline(store: Store, team: str, map_name: str, side: str, x: float, y: float, cls: str,
                    ability: str | None = None, agent: str | None = None, radius: float = ZONE_RADIUS) -> dict | None:
    """How often do OTHER teams put the same kind of utility in this zone?

    Numerator: rounds (same map, same side) in which another team cast `ability` within `radius`
    of (x, y). Denominator: that team's rounds on that side in maps where it fielded `agent`.
    If too few such rounds exist, falls back to "any utility of the same class by any other team".
    Returns None when the league sample is still below BASELINE_MIN_ROUNDS.
    """
    def count(match_ability, need_agent):
        k = n = 0
        teams = set()
        for g in store.games:
            if g["map"] != map_name:
                continue
            for tid in g["teams"]:
                if tid == team:
                    continue
                pids = {pid for pid, p in g["players"].items() if p.get("team") == tid}
                if need_agent and not any(g["players"][pid].get("agent") == need_agent for pid in pids):
                    continue
                rounds = {r["n"] for r, _ in _rounds(g, tid, side)}
                if not rounds:
                    continue
                hit = set()
                for a in g["abilities"]:
                    if a[0] in rounds and a[2] in pids and (a[3] == match_ability if match_ability
                                                             else utility_class(a[3]) == cls):
                        if math.hypot(a[4] - x, a[5] - y) <= radius:
                            hit.add(a[0])
                k += len(hit)
                n += len(rounds)
                teams.add(tid)
        return k, n, len(teams)

    k, n, teams = count(ability, agent) if ability and agent else (0, 0, 0)
    scope = f"other teams with {pretty(agent)}" if agent else "other teams"
    if n < BASELINE_MIN_ROUNDS:
        k, n, teams = count(None, None)
        scope = "all other teams, same utility class"
    if n < BASELINE_MIN_ROUNDS:
        return None
    return {"k": k, "n": n, "pct": round(100 * k / n, 1), "teams": teams, "scope": scope}


def league_op_rate(store: Store, team: str, map_name: str, side: str) -> dict | None:
    """Operator possession rate of every other team on this map and side."""
    k = n = 0
    teams = set()
    for g in store.games:
        if g["map"] != map_name:
            continue
        for tid in g["teams"]:
            if tid == team:
                continue
            for r, _ in _rounds(g, tid, side):
                lo = r.get("loadout") or {}
                n += 1
                k += any(v.get("op") for pid, v in lo.items() if (g["players"].get(pid) or {}).get("team") == tid)
                teams.add(tid)
    if n < BASELINE_MIN_ROUNDS:
        return None
    return {"k": k, "n": n, "pct": round(100 * k / n, 1), "teams": len(teams), "scope": "other teams"}


def _pct(k, n):
    return round(100 * k / n, 1) if n else None


def roster(store: Store, f: Filters) -> dict:
    games = store.games_for(f.team, f.maps, f.event, f.opponent, f.last_n)
    players = defaultdict(Counter)
    names = {}
    for g in games:
        for pid, p in g["players"].items():
            if p.get("team") == f.team:
                players[pid][p.get("agent")] += 1
                names[pid] = p.get("name")
    abilities = Counter()
    for g in games:
        for a in g["abilities"]:
            if (g["players"].get(a[2]) or {}).get("team") == f.team and utility_class(a[3]) != "other":
                abilities[a[3]] += 1
    maps = Counter(g["map"] for g in games)
    return {
        "players": [{"id": pid, "name": names[pid], "agents": [{"agent": a, "role": role(a), "maps": n}
                                                                for a, n in c.most_common()]}
                    for pid, c in sorted(players.items(), key=lambda kv: -sum(kv[1].values()))],
        "abilities": [{"id": a, "name": pretty(a), "cls": utility_class(a), "n": n} for a, n in abilities.most_common()],
        "maps": [{"map": m, "n": n} for m, n in maps.most_common()],
        "classes": CLASS_ORDER,
    }


def counter_kit(store: Store, our_team: str, map_name: str | None, need: str, per_action: int = 1) -> list[dict]:
    """Which of OUR players actually bring tools that answer a given threat on this map.

    Every entry carries the `action` the tool performs (destroy / disable / reveal for setups;
    blind / smoke / stall for an Operator) so the counter-plan never claims that a scan
    ability "clears" a turret.
    """
    from .taxonomy import COUNTER_ACTION_ORDER, COUNTER_TOOLS
    action_of = {ab: action for action, abs_ in COUNTER_TOOLS.get(need, {}).items() for ab in abs_}
    games = store.games_for(our_team, [map_name] if map_name else None)
    c = Counter()
    for g in games:
        for a in g["abilities"]:
            p = g["players"].get(a[2]) or {}
            if p.get("team") == our_team and a[3] in action_of:
                c[(p.get("name"), p.get("agent"), a[3])] += 1
    out, taken = [], Counter()
    seen = set()
    for (name, agent, ab), n in c.most_common():
        action = action_of[ab]
        if taken[action] >= per_action or (name, action) in seen:
            continue
        taken[action] += 1
        seen.add((name, action))
        out.append({"player": name, "agent": agent, "ability": ab, "action": action, "uses": n, "maps": len(games)})
    order = COUNTER_ACTION_ORDER.get(need, [])
    out.sort(key=lambda k: order.index(k["action"]) if k["action"] in order else 99)
    return out
