"""Opponent IGL simulator: what does the scouted team do NEXT round?

A small, transparent Bayesian model. Every (game, round, team) becomes one row with
its round context (side, economy bucket, previous-round outcome) and what the team
then did (site hit on attack, sentinel setup site on defense, Operator or not).

Prediction is a hierarchical back-off with Dirichlet smoothing. Each level is a
subset of the level before it; the posterior of one level is the prior of the next:

    league (other teams, same map + side)
      -> league + economy
        -> team (map + side)
          -> team + economy
            -> team + economy + previous outcome
              -> ... + what-if condition (where the other team's early utility went)

    p_level(c) = (k_level(c) + ALPHA * p_parent(c)) / (n_level + ALPHA)

So a context seen 40 times speaks for itself, and a context seen 3 times mostly
repeats its parent. Every answer carries k/n at the most specific level, the
levels it backed off through, a 90% interval and the ids of the rounds behind it.

Scope: this module predicts plays from round context. It is NOT the economy
Operator view and not a per-round order view; economy is only a conditioning
variable here.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from .analytics import SMALL_N, _zones
from .store import Store
from .taxonomy import pretty, utility_class

ALPHA = 6.0            # prior strength, in pseudo-rounds. Fixed up front, not tuned on the hold-out.
ECON_ECO = 7500        # team loadout value at barrier drop (5 players): below = eco
ECON_FULL = 17500      # at or above = full buy; in between = half-buy / force
EARLY_T = 20.0         # "early" utility: buy phase and the first 20 s
SETUP_T = 15.0
ECONS = ("pistol", "eco", "half-buy", "full-buy")
PREVS = ("first", "won", "lost")
TARGETS = ("site", "operator", "setup")
NO_PLANT, NO_SETUP, SPREAD = "no plant", "no setup", "spread"
SCENE_CLASSES = ("placeable", "smoke", "recon", "stall", "flash")


def econ_bucket(n: int, value: float | None) -> str | None:
    if n in (1, 13):
        return "pistol"
    if value is None:
        return None
    return "eco" if value < ECON_ECO else ("half-buy" if value < ECON_FULL else "full-buy")


def interval(p: float, n: float, z: float = 1.64) -> list[int]:
    """90% Wilson interval for a (smoothed) rate p over n effective rounds, in percent."""
    if n <= 0:
        return [0, 100]
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(max(0.0, p * (1 - p)) / n + z * z / (4 * n * n))
    return [round(100 * max(0.0, (centre - margin) / den)), round(100 * min(1.0, (centre + margin) / den))]


def _site(geo, x: float, y: float) -> str | None:
    if not geo or not geo.plant_zones:
        return None
    z = min(geo.plant_zones, key=lambda z: math.hypot(z["x"] - x, z["y"] - y))
    return geo.site_name(z["id"])


def _majority(sites: list) -> str | None:
    sites = [s for s in sites if s]
    if not sites:
        return None
    top, n = Counter(sites).most_common(1)[0]
    return top if n * 2 >= len(sites) else None


def round_rows(store: Store) -> list[dict]:
    """One row per (game, round, team), in chronological order. Cached on the store."""
    cached = getattr(store, "_igl_rows", None)
    if cached is not None:
        return cached
    rows = []
    games = sorted(store.games, key=lambda g: (g["_series"].get("date") or "", str(g["_series"]["series_id"]), g["number"]))
    for g in games:
        geo = store.geo.get(g["map"])
        sid, date = str(g["_series"]["series_id"]), (g["_series"].get("date") or "")[:10]
        team_of = {pid: p.get("team") for pid, p in g["players"].items()}
        casts, plants = defaultdict(list), {}
        for a in g["abilities"]:
            casts[a[0]].append(a)
        for p in g["plants"]:
            plants.setdefault(p[0], p)
        score = Counter()
        prev_winner, prev_n = None, None
        for r in g["rounds"]:
            sides, lo, n = r.get("sides") or {}, r.get("loadout") or {}, r["n"]
            for tid in g["teams"]:
                side = sides.get(tid)
                if not side:
                    continue
                opp = next((t for t in g["teams"] if t != tid), None)
                mine = [pid for pid in lo if team_of.get(pid) == tid]
                vals = [lo[pid].get("value") for pid in mine]
                value = sum(vals) if vals and all(v is not None for v in vals) else None
                ops = [pid for pid in mine if lo[pid].get("op")]
                prev = "first" if n in (1, 13) or prev_winner is None or prev_n != n - 1 else (
                    "won" if prev_winner == tid else "lost")
                early = [a for a in casts.get(n, []) if a[1] is not None and a[1] < EARLY_T
                         and utility_class(a[3]) != "other"]
                opp_sites = [_site(geo, a[4], a[5]) for a in early if team_of.get(a[2]) == opp]
                focus = _majority(opp_sites) if len(opp_sites) >= 2 else None
                if side == "attacker":
                    p = plants.get(n)
                    play = (_site(geo, p[3], p[4]) if p and team_of.get(p[2]) == tid else None) or NO_PLANT
                else:
                    setup = [_site(geo, a[4], a[5]) for a in casts.get(n, []) if team_of.get(a[2]) == tid
                             and utility_class(a[3]) == "placeable" and a[1] is not None and a[1] < SETUP_T]
                    play = _majority(setup) or NO_SETUP
                rows.append({
                    "id": f"{sid}-m{g['number']}-r{n}", "series": sid, "game": g["game_id"], "date": date,
                    "map": g["map"], "team": tid, "opp": opp, "side": side, "n": n,
                    "econ": econ_bucket(n, value), "value": value, "prev": prev,
                    "score": [score[tid], score[opp]], "won": r.get("winner") == tid if r.get("winner") else None,
                    "site": play, "op": bool(ops), "op_holder": (g["players"].get(ops[0]) or {}).get("name") if ops else None,
                    "opp_focus": focus or SPREAD, "_g": g,
                })
            if r.get("winner"):
                score[r["winner"]] += 1
            prev_winner, prev_n = r.get("winner"), n
    store._igl_rows = rows
    return rows


def label(row: dict, target: str) -> str:
    if target == "operator":
        return "Operator" if row["op"] else "no Operator"
    if target == "setup" and row["side"] == "defender":
        return f"{row['site']} + Operator" if row["op"] else row["site"]
    return row["site"]


def describe_round(store: Store, row: dict) -> dict:
    """Compact, coordinate-free description of one past round (safe to cite and to send to the agent)."""
    return {"id": row["id"], "date": row["date"], "vs": store.team_names.get(row["opp"], row["opp"]),
            "map": pretty(row["map"]), "round": row["n"], "score_before": f"{row['score'][0]}-{row['score'][1]}",
            "side": "attack" if row["side"] == "attacker" else "defense", "economy": row["econ"],
            "previous_round": row["prev"], "play": row["site"], "operator": row["op_holder"] or False,
            "other_team_early_utility": row["opp_focus"],
            "result": "won" if row["won"] else ("lost" if row["won"] is False else "unknown")}


class IGLModel:
    def __init__(self, store: Store, rows: list[dict] | None = None, alpha: float = ALPHA):
        self.store = store
        self.rows = round_rows(store) if rows is None else rows
        self.alpha = alpha
        self.by_ms = defaultdict(list)
        for r in self.rows:
            self.by_ms[(r["map"], r["side"])].append(r)

    # ---------- context levels ----------
    def levels(self, team, map_name, side, econ=None, prev=None, opp_focus=None) -> list[tuple[str, list]]:
        base = self.by_ms.get((map_name, side), [])
        league = [r for r in base if r["team"] != team]
        mine = [r for r in base if r["team"] == team]
        out = [("league: other teams, same map and side", league)]
        if econ:
            out.append((f"league + {econ}", [r for r in league if r["econ"] == econ]))
        out.append(("team: this map and side", mine))
        cur = mine
        if econ:
            cur = [r for r in cur if r["econ"] == econ]
            out.append((f"team + {econ}", cur))
        if prev:
            cur = [r for r in cur if r["prev"] == prev]
            out.append((f"team + {' + '.join(x for x in (econ, f'previous round {prev}') if x)}", cur))
        if opp_focus:
            cur = [r for r in cur if r["opp_focus"] == opp_focus]
            out.append((f"... + other team's early utility on {opp_focus}", cur))
        return out

    def matched(self, team, map_name, side, econ=None, prev=None, opp_focus=None) -> list[dict]:
        return self.levels(team, map_name, side, econ, prev, opp_focus)[-1][1]

    # ---------- prediction ----------
    def predict(self, team, map_name, side, econ=None, prev=None, opp_focus=None, target="site") -> dict:
        if target not in TARGETS:
            raise ValueError(f"target must be one of {TARGETS}")
        levels = self.levels(team, map_name, side, econ, prev, opp_focus)
        classes = sorted({label(r, target) for r in self.by_ms.get((map_name, side), [])})
        if not classes:
            return {"target": target, "classes": [], "levels": [], "n": 0, "thin": True, "confidence": "none",
                    "note": "No rounds for this map and side in the data."}
        p = {c: 1.0 / len(classes) for c in classes}
        trail = []
        for name, rows in levels:
            cnt = Counter(label(r, target) for r in rows)
            n = len(rows)
            p = {c: (cnt.get(c, 0) + self.alpha * p[c]) / (n + self.alpha) for c in classes}
            top = max(classes, key=lambda c: (cnt.get(c, 0), p[c]))
            trail.append({"level": name, "n": n, "top": top if n else None, "k": cnt.get(top, 0) if n else 0})
        last = levels[-1][1]
        cnt, n = Counter(label(r, target) for r in last), len(last)
        team_rows = next(rows for name, rows in levels if name.startswith("team:"))
        naive = Counter(label(r, target) for r in team_rows).most_common(1)
        geo = self.store.geo.get(map_name)
        site_xy = {geo.site_name(z["id"]): (z["x"], z["y"]) for z in geo.plant_zones} if geo else {}
        out = []
        for c in sorted(classes, key=lambda c: -p[c]):
            ids = [r["id"] for r in last if label(r, target) == c]
            item = {"label": c, "p": round(p[c], 3), "pct": round(100 * p[c]), "k": cnt.get(c, 0), "n": n,
                    "ci": interval(p[c], n + self.alpha), "evidence_ids": ids[-8:]}
            xy = site_xy.get(c.replace(" + Operator", ""))
            if xy:
                item["x"], item["y"] = xy
            out.append(item)
        return {
            "target": target, "team": self.store.team_names.get(team, team), "map": map_name, "side": side,
            "context": {"economy": econ, "previous_round": prev, "other_team_early_utility": opp_focus},
            "classes": out, "levels": trail, "n": n, "thin": n < SMALL_N,
            "confidence": "high" if n >= 30 else ("medium" if n >= SMALL_N else "low"),
            "naive_baseline": {"label": naive[0][0], "k": naive[0][1], "n": len(team_rows)} if naive else None,
            "note": (f"Thin sample: only {n} past round(s) match the full context, so the probabilities lean on "
                     f"the broader levels listed in `levels`." if n < SMALL_N else ""),
        }

    def ranked(self, team, map_name, side, econ=None, prev=None, target="setup") -> list[str]:
        return [c["label"] for c in self.predict(team, map_name, side, econ, prev, None, target)["classes"]]

    # ---------- league comparison ----------
    def league(self, team, map_name, side, econ=None, prev=None, target="site") -> dict:
        mine = self.predict(team, map_name, side, econ, prev, None, target)
        rows = [r for r in self.by_ms.get((map_name, side), []) if r["team"] != team
                and (not econ or r["econ"] == econ) and (not prev or r["prev"] == prev)]
        cnt, n = Counter(label(r, target) for r in rows), len(rows)
        out = []
        for c in mine["classes"]:
            lp = cnt.get(c["label"], 0) / n if n else None
            out.append({"label": c["label"], "team_pct": c["pct"], "team_k": c["k"], "team_n": c["n"],
                        "league_pct": round(100 * lp) if lp is not None else None, "league_k": cnt.get(c["label"], 0),
                        "league_n": n, "lift_pts": round(c["pct"] - 100 * lp) if lp is not None else None})
        return {"target": target, "team": mine.get("team"), "map": map_name, "side": side,
                "context": {"economy": econ, "previous_round": prev}, "rows": out,
                "league_teams": len({r["team"] for r in rows}), "league_n": n, "thin": n < 24 or mine["thin"],
                "note": "League = every other team in the dataset on this map and side, same context."
                        + (" League sample is thin (under 24 rounds)." if n < 24 else "")}

    # ---------- what the setup looks like on the map ----------
    def scene(self, team, map_name, side, econ=None, prev=None, opp_focus=None, min_rounds: int = 8) -> dict:
        """Predicted setup for the map: site probabilities, utility zones and Operator spots.

        Utility and Operator geometry come from the most specific level that still has
        `min_rounds` rounds; the level used is named in `drawn_from` so the UI can say so.
        """
        levels = [lv for lv in self.levels(team, map_name, side, econ, prev, opp_focus) if lv[0].startswith(("team", "..."))]
        name, rows = next(((nm, rs) for nm, rs in reversed(levels) if len(rs) >= min_rounds), levels[0])
        n = len(rows)
        keys = defaultdict(set)
        for r in rows:
            keys[r["game"]].add(r["n"])
        pts, ops = [], []
        for r in {r["game"]: r for r in rows}.values():
            g, rounds = r["_g"], keys[r["game"]]
            for a in g["abilities"]:
                p = g["players"].get(a[2]) or {}
                c = utility_class(a[3])
                if a[0] in rounds and p.get("team") == team and c in SCENE_CLASSES and a[1] is not None and a[1] < 30:
                    pts.append({"x": a[4], "y": a[5], "vx": a[6], "vy": a[7], "t": a[1], "ab": a[3], "cls": c,
                                "player": p.get("name"), "rk": (g["game_id"], a[0])})
            for k in g["kills"]:
                if k[0] not in rounds:
                    continue
                killer, victim = g["players"].get(k[2]) or {}, g["players"].get(k[3]) or {}
                if k[4] == "operator" and killer.get("team") == team and k[5] is not None:
                    ops.append({"x": k[5], "y": k[6], "t": k[1], "player": killer.get("name"), "rk": (g["game_id"], k[0])})
                elif victim.get("team") == team and k[7] is not None and \
                        ((next((x for x in g["rounds"] if x["n"] == k[0]), {}).get("loadout") or {}).get(k[3]) or {}).get("op"):
                    ops.append({"x": k[7], "y": k[8], "t": k[1], "player": victim.get("name"), "rk": (g["game_id"], k[0])})
        zones = []
        for z in _zones(pts, self.store, map_name, max_zones=6, prefix="W"):
            m = z.pop("members")
            rk = {p["rk"] for p in m}
            ab = Counter(p["ab"] for p in m).most_common(1)[0][0]
            who = Counter(p["player"] for p in m if p["ab"] == ab).most_common(1)[0][0]
            ts = sorted(p["t"] for p in m)
            z.update({"k": len(rk), "n": n, "pct": round(100 * len(rk) / n) if n else 0, "ability": ab,
                      "cls": utility_class(ab), "player": who, "median_t": round(ts[len(ts) // 2]),
                      "aim": [round(sum(p["vx"] for p in m) / len(m), 3), round(sum(p["vy"] for p in m) / len(m), 3)]})
            zones.append(z)
        zones.sort(key=lambda z: -z["k"])
        op_rounds = [r for r in rows if r["op"]]
        op_zones = []
        for z in _zones(ops, self.store, map_name, max_zones=3, radius=900, prefix="O"):
            m = z.pop("members")
            z.update({"duels": len(m), "rounds": len({p["rk"] for p in m}), "n_op_rounds": len(op_rounds),
                      "player": Counter(p["player"] for p in m).most_common(1)[0][0],
                      "early": sum(1 for p in m if p["t"] is not None and p["t"] < 20)})
            op_zones.append(z)
        ctx = dict(team=team, map_name=map_name, side=side, econ=econ, prev=prev, opp_focus=opp_focus)
        geo = self.store.geo.get(map_name)
        holders = Counter(r["op_holder"] for r in op_rounds)
        return {
            "team": self.store.team_names.get(team, team), "map": map_name, "side": side,
            "context": {"economy": econ, "previous_round": prev, "other_team_early_utility": opp_focus},
            "site": self.predict(target="site", **ctx), "operator": self.predict(target="operator", **ctx),
            "utility": zones[:5], "op_zones": op_zones,
            "op_holders": [{"player": p, "rounds": c} for p, c in holders.most_common(2)],
            "drawn_from": {"level": name, "n": n},
            "spawn": list(geo.def_spawn if side == "defender" else geo.atk_spawn) if geo and geo.def_spawn and geo.atk_spawn else None,
            "matched_ids": [r["id"] for r in self.matched(**ctx)][-40:],
        }


def model_for(store: Store) -> IGLModel:
    m = getattr(store, "_igl_model", None)
    if m is None:
        m = store._igl_model = IGLModel(store)
    return m


# ---------- back-test ----------

def backtest(store: Store, teams: list[str], holdout: float = 0.2) -> dict:
    """Chronological hold-out: the last `holdout` of each team's rounds are predicted from earlier data only.

    Target = "setup": on attack the site hit (or no plant), on defense the sentinel setup site
    with/without an Operator. Baseline = that team's most frequent labels on the same map and
    side in the training rounds (league frequency when the team has none there).
    """
    rows = round_rows(store)
    out = {"holdout": holdout, "alpha": ALPHA, "teams": []}
    for team in teams:
        mine = [r for r in rows if r["team"] == team]
        cut = int(len(mine) * (1 - holdout))
        test = mine[cut:]
        if not test:
            continue
        first = test[0]
        start = rows.index(first)
        train = [r for r in rows[:start] if r["game"] != first["game"] or r["team"] != team or r["n"] < first["n"]]
        train = [r for r in train if not (r["game"] == first["game"] and r["n"] >= first["n"])]
        model = IGLModel(store, train)
        res = {s: Counter() for s in ("all", "attacker", "defender")}
        bins = defaultdict(lambda: [0, 0.0, 0])
        for r in test:
            pred = model.predict(team, r["map"], r["side"], r["econ"], r["prev"], None, "setup")
            ranked = [c["label"] for c in pred["classes"]]
            truth = label(r, "setup")
            pool = [x for x in model.by_ms.get((r["map"], r["side"]), [])]
            tm = [x for x in pool if x["team"] == team] or pool
            naive = [c for c, _ in Counter(label(x, "setup") for x in tm).most_common(3)]
            for key in ("all", r["side"]):
                c = res[key]
                c["n"] += 1
                c["m1"] += bool(ranked[:1] == [truth])
                c["m3"] += truth in ranked[:3]
                c["b1"] += bool(naive[:1] == [truth])
                c["b3"] += truth in naive[:3]
                c["classes"] += len(ranked)
            if pred["classes"]:
                top = pred["classes"][0]
                b = bins[min(4, int(top["p"] * 5))]
                b[0] += 1
                b[1] += top["p"]
                b[2] += top["label"] == truth
        pct = lambda k, n: round(100 * k / n, 1) if n else None
        entry = {"team": store.team_names.get(team, team), "train_rounds": cut, "test_rounds": len(test),
                 "test_from": first["date"], "by_side": {}}
        for key, c in res.items():
            n = c["n"]
            entry["by_side"][key] = {"n": n, "model_top1": pct(c["m1"], n), "model_top3": pct(c["m3"], n),
                                     "naive_top1": pct(c["b1"], n), "naive_top3": pct(c["b3"], n),
                                     "avg_classes": round(c["classes"] / n, 1) if n else None,
                                     "k": {k: c[k] for k in ("m1", "m3", "b1", "b3")}}
        entry["calibration"] = [{"bin": f"{20 * i}-{20 * i + 20}%", "n": b[0], "mean_p": round(100 * b[1] / b[0]),
                                 "hit": round(100 * b[2] / b[0])} for i, b in sorted(bins.items()) if b[0]]
        out["teams"].append(entry)
    tot = Counter()
    for e in out["teams"]:
        a = e["by_side"]["all"]
        tot["n"] += a["n"]
        for k, v in a["k"].items():
            tot[k] += v
    if tot["n"]:
        out["pooled"] = {"n": tot["n"], **{name: round(100 * tot[k] / tot["n"], 1) for name, k in
                                           (("model_top1", "m1"), ("model_top3", "m3"), ("naive_top1", "b1"), ("naive_top3", "b3"))}}
    return out


def main(argv=None):
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Back-test the opponent IGL model on a chronological hold-out.")
    ap.add_argument("--teams", default="", help="comma-separated team names (default: the 3 teams with most maps)")
    ap.add_argument("--demo", action="store_true", help="use the synthetic demo cache")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from . import config
    store = Store(config.CACHE_DIR / "demo" if a.demo else config.CACHE_DIR)
    teams = [store.team_id(t.strip()) for t in a.teams.split(",") if t.strip()] or [t["id"] for t in store.teams()[:3]]
    res = backtest(store, [t for t in teams if t])
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    print(f"Hold-out: last {int(100 * res['holdout'])}% of each team's rounds, chronological. alpha={res['alpha']}")
    print(f"{'team':<22}{'side':<10}{'n':>5}{'model@1':>9}{'naive@1':>9}{'model@3':>9}{'naive@3':>9}{'classes':>9}")
    for e in res["teams"]:
        for side, s in e["by_side"].items():
            print(f"{e['team'][:21]:<22}{side:<10}{s['n']:>5}{s['model_top1']:>9}{s['naive_top1']:>9}"
                  f"{s['model_top3']:>9}{s['naive_top3']:>9}{s['avg_classes']:>9}")
        print("   calibration of the top pick: " + ", ".join(
            f"{b['bin']}: said {b['mean_p']}% hit {b['hit']}% (n={b['n']})" for b in e["calibration"]))
    if res.get("pooled"):
        p = res["pooled"]
        print(f"{'POOLED':<22}{'all':<10}{p['n']:>5}{p['model_top1']:>9}{p['naive_top1']:>9}{p['model_top3']:>9}{p['naive_top3']:>9}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
