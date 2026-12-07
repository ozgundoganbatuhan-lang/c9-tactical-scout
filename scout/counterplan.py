"""Counter-plan lab: OUR plan vs THEIR predicted response, scored on historical rounds.

Three stages, each one checkable on its own:

1. **Their response.** We attack: their defensive setup (site of the sentinel setup, with or
   without an Operator) from the calibrated v2 model (`igl_ml.LiveModel`), in-match when the
   coach gives their last call. We defend: where their early attack utility lands (Site N or
   spread), a smoothed frequency back-off (league -> team -> team + buy).
2. **The payoff of each matchup.** Every past round with both teams on the chosen buy is reduced
   to a *relation* between the attackers' early-utility site and the defenders' setup: utility
   ON their setup site, AWAY from it, or no setup (attack, split by whether the defense had an
   Operator), or ON / AWAY / spread (defense). Round win rate per relation is estimated with a
   nested Beta back-off: league on all maps -> league on this map -> this opponent on this map,
   PRIOR pseudo-rounds per level, fixed before looking at the hold-out.
3. **Simulation.** SIMS Monte-Carlo draws of both uncertainties (Dirichlet around their response
   distribution, Beta for every payoff cell) give each plan an expected round win rate with a
   90% interval, the probability that it is the best plan, and the difference to our usual plan.

Everything is observational: a relation is where utility *went*, not a controlled experiment,
and team strength is not removed. `holdout_check()` re-measures the payoff table on the last 20%
of rounds (the same chronological hold-out as the model back-test) and the UI shows it.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

import numpy as np

from .igl import SPREAD, round_rows
from .igl_ml import HOLDOUT, NONE_DEF, OP, class_space, has_op, live_model, site_of, wilson
from .store import Store

PRIOR = 30.0          # pseudo-rounds each back-off level borrows from its parent
SIMS = 4000
MODES = ("attack", "defend")
ECON_FILTERS = ("full-buy", "any")
REL_LABEL = {"on|op": "Utility ON their setup site · they have an Op",
             "away|op": "Utility AWAY from their setup · they have an Op",
             "none|op": "No setup to hit · they have an Op",
             "on|noop": "Utility ON their setup site · no Op",
             "away|noop": "Utility AWAY from their setup · no Op",
             "none|noop": "No setup to hit · no Op",
             "on": "Their utility lands ON our setup site",
             "away": "Their utility goes AWAY from our setup",
             "spread": "Their utility is spread (no main site)"}


# ------------------------------------------------------------------ historical rounds
def round_pairs(store: Store) -> list[dict]:
    """Both teams' view of every round, chronological. Cached on the store."""
    cached = getattr(store, "_cp_pairs", None)
    if cached is not None:
        return cached
    by = defaultdict(dict)
    order = []
    for r in round_rows(store):
        k = (r["game"], r["n"])
        if k not in by:
            order.append(k)
        by[k][r["side"]] = r
    out = []
    for k in order:
        d = by[k]
        a, df = d.get("attacker"), d.get("defender")
        if not a or not df or a["won"] is None:
            continue
        out.append({"id": a["id"], "game": a["game"], "date": a["date"], "map": a["map"], "n": a["n"],
                    "atk": a["team"], "dfn": df["team"], "atk_econ": a["econ"], "def_econ": df["econ"],
                    "atk_focus": df["opp_focus"],          # where the ATTACKERS' early utility went
                    "setup": df["site"], "def_op": df["op"], "atk_won": bool(a["won"])})
    store._cp_pairs = out
    return out


def relation(mode: str, plan: str, resp: str) -> str:
    if mode == "attack":
        s = site_of(resp)
        rel = "none" if s == NONE_DEF else ("on" if s == plan else "away")
        return f"{rel}|{'op' if has_op(resp) else 'noop'}"
    return "spread" if resp == SPREAD else ("on" if resp == plan else "away")


def pair_view(mode: str, p: dict):
    """(plan, response, our_win) of a historical round from the planning team's side, or None."""
    if mode == "attack":
        if not p["atk_focus"].startswith("Site"):
            return None
        return p["atk_focus"], p["setup"] + (OP if p["def_op"] else ""), p["atk_won"]
    if not p["setup"].startswith("Site"):
        return None
    return p["setup"], p["atk_focus"], not p["atk_won"]


def _econ_ok(p: dict, econ: str) -> bool:
    return econ == "any" or (p["atk_econ"] == econ and p["def_econ"] == econ)


def payoff_table(store: Store, mode: str, map_name: str, opp: str | None, econ: str = "full-buy",
                 pairs: list[dict] | None = None) -> dict:
    """Win rate per relation with the nested back-off. Returns Beta parameters and the ladder."""
    pairs = round_pairs(store) if pairs is None else pairs
    resp_team = "dfn" if mode == "attack" else "atk"
    levels = [("league, all maps", lambda p: True),
              ("league, this map", lambda p: p["map"] == map_name),
              ("this opponent, this map", lambda p: p["map"] == map_name and p[resp_team] == opp)]
    counts = [defaultdict(lambda: [0, 0, []]) for _ in levels]
    tot = [0, 0]
    for p in pairs:
        if not _econ_ok(p, econ):
            continue
        v = pair_view(mode, p)
        if v is None:
            continue
        rel = relation(mode, v[0], v[1])
        tot[0] += v[2]
        tot[1] += 1
        for i, (_, ok) in enumerate(levels):
            if ok(p):
                c = counts[i][rel]
                c[0] += v[2]
                c[1] += 1
                c[2].append(p["id"])
    base = (tot[0] + 1) / (tot[1] + 2)
    rels = [k for k in REL_LABEL if (("|" in k) == (mode == "attack"))]
    cells = {}
    for rel in rels:
        m, ladder = base, []
        a = b = None
        for i, (name, _) in enumerate(levels):
            k, n, ids = counts[i][rel]
            a, b = k + PRIOR * m, (n - k) + PRIOR * (1 - m)
            m = a / (a + b)
            ladder.append({"level": name, "k": k, "n": n, "raw_pct": round(100 * k / n, 1) if n else None,
                           "post_pct": round(100 * m, 1)})
        top = counts[-1][rel][2] or counts[-2][rel][2]
        cells[rel] = {"rel": rel, "label": REL_LABEL[rel], "a": a, "b": b, "pct": round(100 * m, 1),
                      "ci90": _beta_ci(a, b), "ladder": ladder, "evidence_ids": top[-6:]}
    return {"cells": cells, "base_pct": round(100 * base, 1), "rounds": tot[1]}


def _beta_ci(a: float, b: float, q=(0.05, 0.95)) -> list[float]:
    rng = np.random.default_rng(1)
    d = rng.beta(a, b, 4000)
    return [round(100 * float(np.quantile(d, q[0])), 1), round(100 * float(np.quantile(d, q[1])), 1)]


# ------------------------------------------------------------------ their response
def defend_response(store: Store, team: str, map_name: str, econ: str | None, pairs=None) -> dict:
    """Where their early attack utility lands: league -> team -> team + buy, Dirichlet back-off."""
    pairs = round_pairs(store) if pairs is None else pairs
    sites = [c for c in class_space(store, map_name, "attacker") if c.startswith("Site")]
    cls = sites + [SPREAD]
    mine = [p for p in pairs if p["map"] == map_name]
    levels = [("league, this map", [p for p in mine if p["atk"] != team]),
              ("team, this map", [p for p in mine if p["atk"] == team])]
    if econ:
        levels.append((f"team + {econ}", [p for p in levels[1][1] if p["atk_econ"] == econ]))
    prob = {c: 1 / len(cls) for c in cls}
    ladder = []
    for name, rows in levels:
        cnt = Counter(p["atk_focus"] if p["atk_focus"] in cls else SPREAD for p in rows)
        n = len(rows)
        prob = {c: (cnt.get(c, 0) + 8.0 * prob[c]) / (n + 8.0) for c in cls}
        ladder.append({"level": name, "n": n})
    order = sorted(cls, key=lambda c: -prob[c])
    return {"source": "frequency back-off (league -> team -> team + buy)", "ladder": ladder,
            "n_team": levels[1][1].__len__(),
            "classes": [{"label": c, "p": round(prob[c], 4), "pct": round(100 * prob[c])} for c in order]}


def our_usual(store: Store, mode: str, team: str | None, map_name: str, pairs=None) -> dict | None:
    if not team:
        return None
    pairs = round_pairs(store) if pairs is None else pairs
    key, plans = ("atk", "atk_focus") if mode == "attack" else ("dfn", "setup")
    cnt = Counter(p[plans] for p in pairs if p["map"] == map_name and p[key] == team and p[plans].startswith("Site"))
    if not cnt:
        return None
    plan, k = cnt.most_common(1)[0]
    return {"plan": plan, "k": k, "n": sum(cnt.values())}


# ------------------------------------------------------------------ simulation
def simulate(store: Store, our: str | None, opp: str, map_name: str, mode: str = "attack", econ: str = "full-buy",
             prev: str | None = None, their_last: str | None = None, their_last_won: bool | None = None,
             sims: int = SIMS, seed: int = 11) -> dict:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if econ not in ECON_FILTERS:
        raise ValueError(f"economy must be one of {ECON_FILTERS}")
    if map_name not in store.geo:
        raise ValueError("unknown map")
    pairs = round_pairs(store)
    sites = [c for c in class_space(store, map_name, "attacker") if c.startswith("Site")]
    their_side = "defender" if mode == "attack" else "attacker"
    if mode == "attack":
        game = [(their_last, their_last_won)] if their_last else None
        if their_last and their_last not in class_space(store, map_name, "defender"):
            raise ValueError("their_last must be one of their setup labels on this map")
        resp = live_model(store).predict(opp, map_name, "defender", None if econ == "any" else econ, prev, our, game)
        resp["source"] = ("v2 in-match model (calibrated)" if resp["mode"] == "inmatch"
                          else "v2 pre-match model (calibrated)")
    else:
        resp = defend_response(store, opp, map_name, None if econ == "any" else econ, pairs)
    table = payoff_table(store, mode, map_name, opp, econ, pairs)
    labels = [c["label"] for c in resp["classes"]]
    p_hat = np.array([c["p"] for c in resp["classes"]], dtype=float)
    p_hat = p_hat / p_hat.sum()
    conc = float(min(120, max(12, resp.get("n_team") or 12)))
    rng = np.random.default_rng(seed)
    R = rng.dirichlet(conc * p_hat + 0.05, sims)                          # (S, R)
    rels = list(table["cells"])
    C = np.stack([rng.beta(table["cells"][r]["a"], table["cells"][r]["b"], sims) for r in rels], 1)  # (S, rel)
    ri = {r: i for i, r in enumerate(rels)}
    plans = []
    E = np.zeros((sims, len(sites)))
    for j, plan in enumerate(sites):
        idx = [ri[relation(mode, plan, lab)] for lab in labels]
        E[:, j] = (R * C[:, idx]).sum(1)
        mix = Counter()
        for lab, p in zip(labels, p_hat):
            mix[relation(mode, plan, lab)] += float(p)
        plans.append({"plan": plan, "matrix": [{"response": lab, "p": round(float(p), 4),
                                                "rel": relation(mode, plan, lab),
                                                "win_pct": table["cells"][relation(mode, plan, lab)]["pct"]}
                                               for lab, p in zip(labels, p_hat)],
                      "relation_mix": {k: round(v, 4) for k, v in mix.items()}})
    best_idx = E.argmax(1)
    usual = our_usual(store, mode, our, map_name, pairs)
    ref_j = sites.index(usual["plan"]) if usual and usual["plan"] in sites else None
    ref = E[:, ref_j] if ref_j is not None else E.mean(1)
    for j, pl in enumerate(plans):
        e = E[:, j]
        d = e - ref
        pl.update({"ewr_pct": round(100 * float(e.mean()), 1),
                   "ci90": [round(100 * float(np.quantile(e, 0.05)), 1), round(100 * float(np.quantile(e, 0.95)), 1)],
                   "p_best": round(float((best_idx == j).mean()), 3),
                   "delta_pts": round(100 * float(d.mean()), 1),
                   "delta_ci90": [round(100 * float(np.quantile(d, 0.05)), 1), round(100 * float(np.quantile(d, 0.95)), 1)],
                   "draws": [round(float(x), 4) for x in e[:: max(1, sims // 120)][:120]]})
    order = sorted(range(len(plans)), key=lambda j: -plans[j]["ewr_pct"])
    plans = [plans[j] for j in order]
    verdict = _verdict(plans, E[:, order], usual)
    return {"mode": mode, "map": map_name, "economy": econ, "sims": sims, "seed": seed,
            "us": store.team_names.get(our, our) if our else None,
            "them": store.team_names.get(opp, opp), "their_side": their_side,
            "context": {"previous_round": prev, "their_last": their_last, "their_last_won": their_last_won},
            "response": resp, "payoff": table, "plans": plans, "usual": usual,
            "reference": f"our usual plan ({usual['plan']}, {usual['k']}/{usual['n']} rounds)" if ref_j is not None
            else "the average of the plans", "verdict": verdict,
            "caveat": "Observational: relations are where utility went in past rounds, not controlled tests; "
                      "team strength is not removed. Read deltas whose interval crosses 0 as no measurable edge."}


def _verdict(plans: list[dict], E: np.ndarray, usual: dict | None) -> dict:
    if len(plans) < 2:
        return {"level": "none", "text": "Only one site on this map."}
    d = E[:, 0] - E[:, 1]
    lo, hi = float(np.quantile(d, 0.05)), float(np.quantile(d, 0.95))
    pb = plans[0]["p_best"]
    gap = round(100 * float(d.mean()), 1)
    b = plans[0]["plan"]
    if lo > 0:
        level, text = "edge", f"{b} is the better plan: +{gap} pts over {plans[1]['plan']} (90% interval +{round(100 * lo, 1)} to +{round(100 * hi, 1)})."
    elif pb >= 0.75:
        level, text = "lean", f"Lean {b}: +{gap} pts over {plans[1]['plan']}, best in {round(100 * pb)}% of simulations, but the 90% interval ({round(100 * lo, 1)} to +{round(100 * hi, 1)}) includes 0."
    else:
        level, text = "toss-up", f"No measurable edge: {b} leads by {gap} pts but is best in only {round(100 * pb)}% of simulations. Choose on other information."
    return {"level": level, "text": text, "gap_pts": gap, "gap_ci90": [round(100 * lo, 1), round(100 * hi, 1)]}


# ------------------------------------------------------------------ out-of-sample check
def holdout_check(store: Store, econ: str = "full-buy") -> dict:
    """Does the league payoff table, measured on the first 80% of rounds, hold on the last 20%?"""
    cached = getattr(store, "_cp_check", {}).get(econ)
    if cached:
        return cached
    pairs = round_pairs(store)
    cut = int(len(pairs) * (1 - HOLDOUT))
    while 0 < cut < len(pairs) and pairs[cut - 1]["game"] == pairs[cut]["game"]:
        cut -= 1
    train, test = pairs[:cut], pairs[cut:]
    out = {"econ": econ, "train_rounds": len(train), "holdout_rounds": len(test),
           "holdout_from": test[0]["date"] if test else None, "modes": {}}
    for mode in MODES:
        rows = []
        tr, te = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
        for src, dst in ((train, tr), (test, te)):
            for p in src:
                if not _econ_ok(p, econ):
                    continue
                v = pair_view(mode, p)
                if v is None:
                    continue
                c = dst[relation(mode, v[0], v[1])]
                c[0] += v[2]
                c[1] += 1
        for rel in [k for k in REL_LABEL if (("|" in k) == (mode == "attack"))]:
            a, b = tr[rel], te[rel]
            rows.append({"rel": rel, "label": REL_LABEL[rel], "train_k": a[0], "train_n": a[1],
                         "train_pct": round(100 * a[0] / a[1], 1) if a[1] else None,
                         "holdout_k": b[0], "holdout_n": b[1],
                         "holdout_pct": round(100 * b[0] / b[1], 1) if b[1] else None,
                         "holdout_ci95": wilson(b[0], b[1])})
        # Brier of "relation win rate from train" vs "one base rate from train", on the hold-out
        base = sum(v[0] for v in tr.values()) / max(1, sum(v[1] for v in tr.values()))
        b_rel = b_base = 0.0
        n = 0
        for rel, (k, m) in te.items():
            p = (tr[rel][0] + 1) / (tr[rel][1] + 2)
            b_rel += k * (1 - p) ** 2 + (m - k) * p ** 2
            b_base += k * (1 - base) ** 2 + (m - k) * base ** 2
            n += m
        contrasts = []
        pairs_to_test = ([("on|op", "away|op"), ("on|noop", "away|noop")] if mode == "attack"
                         else [("on", "away"), ("spread", "away")])
        for x, y in pairs_to_test:
            contrasts.append({"compare": f"{x} vs {y}", "train_diff_pts": _diff(tr[x], tr[y]),
                              "holdout_diff_pts": _diff(te[x], te[y]),
                              "holdout_ci95": _diff_ci(te[x], te[y]),
                              "replicated": _replicated(tr[x], tr[y], te[x], te[y])})
        out["modes"][mode] = {"relations": rows, "contrasts": contrasts, "holdout_n": n,
                              "brier_relations": round(b_rel / n, 4) if n else None,
                              "brier_base_rate": round(b_base / n, 4) if n else None}
    store._cp_check = {**getattr(store, "_cp_check", {}), econ: out}
    return out


def _diff(a, b):
    return round(100 * (a[0] / a[1] - b[0] / b[1]), 1) if a[1] and b[1] else None


def _diff_ci(a, b, z=1.96):
    if not (a[1] and b[1]):
        return None
    p1, p2 = a[0] / a[1], b[0] / b[1]
    se = math.sqrt(p1 * (1 - p1) / a[1] + p2 * (1 - p2) / b[1])
    return [round(100 * (p1 - p2 - z * se), 1), round(100 * (p1 - p2 + z * se), 1)]


def _replicated(tr_a, tr_b, te_a, te_b) -> str:
    d0, d1, ci = _diff(tr_a, tr_b), _diff(te_a, te_b), _diff_ci(te_a, te_b)
    if d0 is None or d1 is None:
        return "no data"
    if ci and (ci[0] > 0 or ci[1] < 0) and (d0 > 0) == (d1 > 0):
        return "yes"
    if (d0 > 0) == (d1 > 0):
        return "same direction, not significant"
    return "no"


def main(argv=None):
    import argparse

    from . import config
    ap = argparse.ArgumentParser(description="Does the counter-plan payoff table hold on unseen rounds?")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--economy", default="full-buy", choices=ECON_FILTERS)
    a = ap.parse_args(argv)
    store = Store(config.CACHE_DIR / "demo" if a.demo else config.CACHE_DIR)
    chk = holdout_check(store, a.economy)
    print(f"train {chk['train_rounds']} rounds, hold-out {chk['holdout_rounds']} rounds from {chk['holdout_from']}, "
          f"economy {chk['econ']}")
    for mode, m in chk["modes"].items():
        print(f"\n[{mode}] win rate by relation (train -> hold-out):")
        for r in m["relations"]:
            print(f"  {r['label']:<52} {r['train_pct']}% ({r['train_k']}/{r['train_n']}) -> "
                  f"{r['holdout_pct']}% ({r['holdout_k']}/{r['holdout_n']})")
        for c in m["contrasts"]:
            print(f"  {c['compare']:<22} train {c['train_diff_pts']:+} pts, hold-out {c['holdout_diff_pts']:+} pts "
                  f"(95% CI {c['holdout_ci95']}) -> replicated: {c['replicated']}")
        print(f"  Brier on hold-out: relation table {m['brier_relations']} vs one base rate {m['brier_base_rate']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
