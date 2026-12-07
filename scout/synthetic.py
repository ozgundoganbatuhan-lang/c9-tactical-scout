"""SYNTHETIC demo data in the official GRID envelope schema.

Used when the licensed GRID data is not available (judges without the data
repo, CI, unit tests). Every team name carries "(synthetic)" and the UI shows a
banner, so nobody can mistake it for real match data.

The generator plants known tendencies ("ground truth") so the tests can prove
the engine recovers them, e.g. Opponent Alpha's sentinel puts a trapwire at
(2000, 3000) in ~70% of defense rounds and its Operator player takes early
duels from (-1500, 2600).
"""
from __future__ import annotations

import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEMO_VERSION = "2"  # bump when the generator changes, so a stale .cache/demo is rebuilt
MAPS = {"proving-grounds": [-6000, -6000, 6000, 6000]}
DEF_SPAWN, ATK_SPAWN = (0, 5000), (0, -5000)
SITES = [(-3000, 2500), (3000, 2500)]

TEAMS = {
    "t-c9": ("Cloud9 (synthetic)", [("p1", "Nova", "jett"), ("p2", "Rook", "omen"), ("p3", "Vale", "sova"),
                                    ("p4", "Kite", "killjoy"), ("p5", "Ash", "kay/o")]),
    "t-alpha": ("Opponent Alpha (synthetic)", [("a1", "Hawk", "jett"), ("a2", "Mist", "viper"), ("a3", "Lynx", "fade"),
                                               ("a4", "Wire", "cypher"), ("a5", "Bolt", "raze")]),
    "t-bravo": ("Opponent Bravo (synthetic)", [("b1", "Flint", "neon"), ("b2", "Haze", "brimstone"),
                                               ("b3", "Echo", "skye"), ("b4", "Vex", "vyse"), ("b5", "Dart", "chamber")]),
}

# Ground truth used by tests
TRUTH = {
    "alpha_trap": (2000.0, 3000.0),       # Wire (cypher) trapwire, ~70% of defense rounds
    "alpha_trap_rate": 0.7,
    "alpha_op_spot": (-1500.0, 2600.0),   # Hawk Operator duels, mostly 0-20 s
    "alpha_op_rate_def": 0.75,
}

ABILITIES = {
    "jett": ["tailwind", "cloudburst"], "omen": ["dark-cover", "paranoia"], "sova": ["recon-bolt", "shock-bolt"],
    "killjoy": ["alarmbot", "turret"], "kay/o": ["flash-drive", "zero-point"], "viper": ["toxic-screen", "poison-cloud"],
    "fade": ["haunt", "prowler"], "cypher": ["trapwire", "spycam"], "raze": ["boom-bot", "paint-shells"],
    "neon": ["high-gear", "relay-bolt"], "brimstone": ["sky-smoke", "incendiary"], "skye": ["guiding-light", "trailblazer"],
    "vyse": ["razorvine", "shear"], "chamber": ["trademark", "headhunter"],
}


# One "wall" smoke per controller, cast from spawn before the barrier drops (see generate_series).
CONTROLLER_SMOKE = {"viper": "toxic-screen", "omen": "dark-cover", "brimstone": "sky-smoke"}
TRUTH["structural_smoke_rate"] = 0.97


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class _Feed:
    def __init__(self, series_id: str):
        self.series_id = series_id
        self.seq = 0
        self.lines: list[str] = []
        self.supp: list[str] = []
        self.n = 0

    def emit(self, t: datetime, events: list[dict]):
        self.seq += 1
        for e in events:
            self.n += 1
            e.setdefault("id", f"{self.series_id}-e{self.n}")
            e.setdefault("seriesStateDelta", {"id": self.series_id})
            e.setdefault("includesFullState", False)
            e["type"] = f"{e['actor']['type']}-{e['action']}-{e['target']['type']}"
        self.lines.append(json.dumps({"id": f"env-{self.seq}", "correlationId": f"c-{self.seq}", "occurredAt": _iso(t),
                                      "seriesId": self.series_id, "sequenceNumber": self.seq, "events": events}))


def _player_state(pid, name, team, side, pos, agent=None, items=None):
    game = {"id": pid, "name": name, "position": {"x": pos[0], "y": pos[1]}}
    if agent:
        game["character"] = {"id": agent, "name": agent}
    if items is not None:
        game["inventory"] = {"items": [{"id": i, "name": i} for i in items]}
    return {"id": pid, "name": name, "teamId": team, "side": side, "game": game}


def _jit(rng, p, s=250):
    return (round(p[0] + rng.gauss(0, s), 1), round(p[1] + rng.gauss(0, s), 1))


def generate_series(series_id: str, team_a: str, team_b: str, start: datetime, rng: random.Random, maps=2):
    f = _Feed(series_id)
    srng = random.Random(f"structural-{series_id}")  # separate stream: planted tendencies stay unchanged
    t = start
    f.emit(t, [{"actor": {"type": "grid", "id": "grid"}, "action": "started", "target": {"type": "feed", "id": "feed"}}])
    for gi in range(maps):
        gid = f"{series_id}-g{gi + 1}"
        mname = "proving-grounds"
        b = MAPS[mname]
        t += timedelta(minutes=5)
        f.emit(t, [{"actor": {"type": "series", "id": series_id}, "action": "started",
                    "target": {"type": "game", "id": gid}}])
        delta = {"id": series_id, "games": [{"id": gid}]}
        for rn in range(1, 25):
            sides = {team_a: "defender" if (rn <= 12) == (gi % 2 == 0) else "attacker"}
            sides[team_b] = "attacker" if sides[team_a] == "defender" else "defender"
            t += timedelta(seconds=40)
            f.emit(t, [{"actor": {"type": "game", "id": gid}, "action": "started",
                        "target": {"type": "round", "id": f"round-{rn}", "state": {"sequenceNumber": rn}},
                        "seriesStateDelta": delta}])
            loadouts = {}
            teams_state = []
            for tid in (team_a, team_b):
                players = []
                for pid, name, agent in TEAMS[tid][1]:
                    spawn = DEF_SPAWN if sides[tid] == "defender" else ATK_SPAWN
                    items = ["classic", "vandal"]
                    op_rate = TRUTH["alpha_op_rate_def"] if sides[tid] == "defender" else 0.2
                    if agent == "jett" and rn not in (1, 13) and rng.random() < op_rate:
                        items = ["classic", "operator"]
                    loadouts[pid] = items
                    players.append({"id": pid, "name": name, "character": {"id": agent, "name": agent},
                                    "inventory": {"items": [{"id": i} for i in items]}, "loadoutValue": 3900,
                                    "position": {"x": _jit(rng, spawn, 300)[0], "y": _jit(rng, spawn, 300)[1]}})
                teams_state.append({"id": tid, "name": TEAMS[tid][0], "side": sides[tid], "players": players})
            t += timedelta(seconds=30)
            live = t
            full = {"id": series_id, "games": [{"id": gid, "started": True, "finished": False,
                                                 "map": {"name": mname, "bounds": {"min": {"x": b[0], "y": b[1]},
                                                                                  "max": {"x": b[2], "y": b[3]}}},
                                                 "teams": teams_state}]}
            f.emit(live, [{"actor": {"type": "round", "id": f"round-{rn}", "state": {"sequenceNumber": rn}},
                           "action": "ended", "target": {"type": "freezetime", "id": f"freezetime-{rn}"},
                           "seriesState": full, "includesFullState": True, "seriesStateDelta": delta}])
            # utility
            for tid in (team_a, team_b):
                side = sides[tid]
                for pid, name, agent in TEAMS[tid][1]:
                    for ab in ABILITIES.get(agent, []):
                        if ab == "trapwire" and side == "defender":
                            if rng.random() > TRUTH["alpha_trap_rate"]:
                                continue
                            pos, dt = _jit(rng, TRUTH["alpha_trap"], 120), -rng.uniform(5, 20)
                        else:
                            if rng.random() < 0.45:
                                continue
                            base = SITES[rng.randrange(2)]
                            pos = _jit(rng, (base[0], base[1] + (900 if side == "defender" else -2200)), 700)
                            dt = rng.uniform(0, 40)
                        ts = live + timedelta(seconds=dt)
                        st = _player_state(pid, name, tid, side, pos)
                        ev = {"actor": {"type": "player", "id": pid, "state": st}, "action": "used",
                              "target": {"type": "ability", "id": ab}, "seriesStateDelta": delta}
                        f.emit(ts, [ev])
                        f.supp.append(json.dumps({
                            "series_id": series_id, "game_id": gid, "grid_event_id": ev["id"], "in_grid": True,
                            "occurred_at": _iso(ts), "player_id": pid, "ability": ab, "slot": "ABILITY_1",
                            "interpolated": {"position": {"x": pos[0] + 15, "y": pos[1] - 10, "z": 0},
                                             "view": {"x": 0.0, "y": -1.0 if side == "defender" else 1.0, "z": 0},
                                             "velocity": {"x": 0, "y": 0, "z": 0}, "weight": 0.5},
                            "quality": "ok", "charges_consumed": 1}))
            # structural habit shared by EVERY team: the controller smokes from spawn in the buy phase.
            # The engine must recognise it as league-standard and keep it off the cards.
            for tid in (team_a, team_b):
                side = sides[tid]
                pid, name, agent = next(p for p in TEAMS[tid][1] if p[2] in CONTROLLER_SMOKE)
                if srng.random() < 0.97:
                    spawn = DEF_SPAWN if side == "defender" else ATK_SPAWN
                    pos = _jit(srng, (spawn[0] + 400, spawn[1]), 120)
                    ts = live - timedelta(seconds=srng.uniform(8, 25))
                    ev = {"actor": {"type": "player", "id": pid, "state": _player_state(pid, name, tid, side, pos)},
                          "action": "used", "target": {"type": "ability", "id": CONTROLLER_SMOKE[agent]},
                          "seriesStateDelta": delta}
                    f.emit(ts, [ev])
                    f.supp.append(json.dumps({
                        "series_id": series_id, "game_id": gid, "grid_event_id": ev["id"], "in_grid": True,
                        "occurred_at": _iso(ts), "player_id": pid, "ability": CONTROLLER_SMOKE[agent],
                        "slot": "ABILITY_2",
                        "interpolated": {"position": {"x": pos[0], "y": pos[1], "z": 0},
                                         "view": {"x": 0.0, "y": -1.0 if side == "defender" else 1.0, "z": 0},
                                         "velocity": {"x": 0, "y": 0, "z": 0}, "weight": 0.5},
                        "quality": "ok", "charges_consumed": 1}))
            # duels: Operator holders take early duels from their spot
            for tid in (team_a, team_b):
                other = team_b if tid == team_a else team_a
                for pid, name, agent in TEAMS[tid][1]:
                    if "operator" in loadouts[pid] and sides[tid] == "defender":
                        spot = TRUTH["alpha_op_spot"] if tid == "t-alpha" else (1800.0, 1500.0)
                        dt = rng.uniform(3, 18) if rng.random() < 0.8 else rng.uniform(22, 38)
                        victim = rng.choice(TEAMS[other][1])
                        kp, vp = _jit(rng, spot, 150), _jit(rng, (spot[0], spot[1] - 2500), 600)
                        f.emit(live + timedelta(seconds=dt), [{
                            "actor": {"type": "player", "id": pid,
                                      "state": _player_state(pid, name, tid, "defender", kp),
                                      "stateDelta": {"round": {"weaponKills": {"operator": 1}, "firstKill": dt < 20}}},
                            "action": "killed",
                            "target": {"type": "player", "id": victim[0],
                                       "state": _player_state(victim[0], victim[1], other, "attacker", vp)},
                            "seriesStateDelta": delta}])
            winner = team_a if rng.random() < 0.5 else team_b
            if sides[winner] == "attacker" or rng.random() < 0.5:
                atk = team_a if sides[team_a] == "attacker" else team_b
                planter = TEAMS[atk][1][0]
                site = SITES[rng.randrange(2)]
                f.emit(live + timedelta(seconds=55), [{
                    "actor": {"type": "player", "id": planter[0],
                              "state": _player_state(planter[0], planter[1], atk, "attacker", _jit(rng, site, 300))},
                    "action": "completed", "target": {"type": "plantBomb", "id": "plantBomb"},
                    "seriesStateDelta": delta}])
            t = live + timedelta(seconds=80)
            f.emit(t, [{"actor": {"type": "team", "id": winner,
                                  "stateDelta": {"round": {"won": True, "winType": "opponentEliminated"}}},
                        "action": "won", "target": {"type": "round", "id": f"round-{rn}"}, "seriesStateDelta": delta}])
    f.emit(t, [{"actor": {"type": "grid", "id": "grid"}, "action": "ended", "target": {"type": "feed", "id": "feed"}}])
    return f


def build_dataset(out_dir: Path, seed: int = 9) -> Path:
    """Write a tiny data repo (same layout as the official one) with synthetic feeds."""
    rng = random.Random(seed)
    out_dir = Path(out_dir)
    (out_dir / "val").mkdir(parents=True, exist_ok=True)
    (out_dir / "val-ability-supplements").mkdir(parents=True, exist_ok=True)
    (out_dir / "meta").mkdir(parents=True, exist_ok=True)
    matchups = [("t-c9", "t-alpha"), ("t-alpha", "t-bravo"), ("t-c9", "t-bravo"), ("t-bravo", "t-alpha"),
                ("t-alpha", "t-c9"), ("t-c9", "t-bravo")]
    rows = []
    start = datetime(2026, 1, 10, 18, tzinfo=timezone.utc)
    for i, (a, b) in enumerate(matchups):
        sid = f"90000{i + 1}"
        feed = generate_series(sid, a, b, start + timedelta(days=7 * i), rng)
        (out_dir / "val" / f"events_{sid}_grid.jsonl").write_text("\n".join(feed.lines) + "\n")
        (out_dir / "val-ability-supplements" / f"{sid}.jsonl").write_text("\n".join(feed.supp) + "\n")
        rows.append({"series_id": sid, "event": "Synthetic Demo Cup", "stage": "Groups",
                     "scheduled_start": _iso(start + timedelta(days=7 * i)), "teams": f"{TEAMS[a][0]} vs {TEAMS[b][0]}",
                     "file": f"val/events_{sid}_grid.jsonl", "ability_supplement": f"val-ability-supplements/{sid}.jsonl"})
    with open(out_dir / "val" / "series.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (out_dir / "SYNTHETIC.txt").write_text("Synthetic demo data generated by scout/synthetic.py. Not real matches.\n")
    return out_dir


def build_demo_cache(cache_dir: Path, seed: int = 9, log=print) -> Path:
    """Generate synthetic feeds and ingest them with the real pipeline into ``cache_dir``."""
    from .ingest import ingest

    cache_dir = Path(cache_dir)
    data = build_dataset(cache_dir / "synthetic-data", seed)
    ingest(data, cache_dir, workers=1, force=True, log=log)
    for f in (cache_dir / "derived").glob("*.json"):
        d = json.loads(f.read_text())
        d["synthetic"] = True
        f.write_text(json.dumps(d))
    (cache_dir / "DEMO_VERSION").write_text(DEMO_VERSION)
    return cache_dir
