"""Next-round play model v2 and its honest evaluation.

The war-room question is "what does this team do next round?". The target is the same as the
v1 back-test (`igl.label(row, "setup")`): on attack the site they plant on (or no plant), on
defense the site of their early sentinel setup, with or without an Operator.

What v2 adds over the v1 back-off model (`igl.IGLModel`):

* **Online features.** One chronological pass builds, for every round and every candidate play,
  features from information that existed *before* that round only: smoothed team / league
  frequencies, a time-decayed team frequency, economy and previous-result splits, history against
  this opponent and, in `inmatch` mode, what already happened in this game (last call on this
  side, streaks, the other team's last play). `prematch` mode freezes all history at the start
  of the series, which is what a coach has the night before.
* **Conditional logit.** A softmax over the candidate plays with one shared weight per feature,
  fitted by Newton's method with an L2 penalty (numpy). Interpretable: every weight is printed.
* **Temperature scaling** fitted on out-of-fold predictions inside the training period.
* **Honest protocol.** Global chronological split by game: the last 20% of rounds are the
  hold-out and are scored once. Hyper-parameters (smoothing, half-life, L2) are chosen by
  expanding-window time-series cross-validation on the training 80% only. Baselines get the
  same information: a static frequency baseline (v1's), an online one (all prior rounds), and
  in `inmatch` mode "repeat their last call on this side".

Nothing here calls an API. `python -m scout.igl_ml` prints the report; `--json` the raw numbers.
"""
from __future__ import annotations

import math
import threading
from collections import Counter, defaultdict
from datetime import date

import numpy as np

from .igl import IGLModel, label, round_rows
from .store import Store

NONE_ATK, NONE_DEF, OP = "no plant", "no setup", " + Operator"
MODES = ("prematch", "inmatch")
HOLDOUT = 0.2
CV_CUTS = (0.6, 0.7, 0.8, 0.9, 1.0)       # expanding-window folds inside the training part
GRID = {"alpha": (3.0, 8.0, 20.0), "half_life": (45.0, 120.0, 365.0), "l2": (0.3, 3.0)}

PRE_FEATURES = ["league", "team", "team_recent", "team_econ", "league_econ", "team_prev", "vs_opp",
                "is_none", "is_op", "none_x_eco", "op_x_full", "none_x_trail"]
GAME_FEATURES = ["last_same", "last_same_won", "last_site_same", "last_op_same", "game_share",
                 "streak2_same", "opp_last_site", "opp_last_site_won", "last_lost_site_same"]
FEATURES = {"prematch": PRE_FEATURES, "inmatch": PRE_FEATURES + GAME_FEATURES}
FEATURE_GROUP = {"league": "Season habit", "team": "Season habit", "team_recent": "Season habit",
                 "vs_opp": "Season habit", "is_none": "Season habit", "is_op": "Season habit",
                 "team_econ": "Buy and score", "league_econ": "Buy and score", "none_x_eco": "Buy and score",
                 "op_x_full": "Buy and score", "none_x_trail": "Buy and score", "team_prev": "Buy and score",
                 "last_same": "This game so far", "last_same_won": "This game so far",
                 "last_site_same": "This game so far", "last_op_same": "This game so far",
                 "game_share": "This game so far", "streak2_same": "This game so far",
                 "last_lost_site_same": "This game so far",
                 "opp_last_site": "Our last round", "opp_last_site_won": "Our last round"}


# ------------------------------------------------------------------ candidate plays
def site_of(lbl: str) -> str:
    return lbl.replace(OP, "")


def has_op(lbl: str) -> bool:
    return lbl.endswith(OP)


def class_space(store: Store, map_name: str, side: str) -> list[str]:
    """Structural candidate plays for a map and side (from the map's plant zones, never from outcomes)."""
    geo = store.geo.get(map_name)
    sites = [geo.site_name(z["id"]) for z in geo.plant_zones] if geo and geo.plant_zones else []
    if side == "attacker":
        return sites + [NONE_ATK]
    base = sites + [NONE_DEF]
    return base + [s + OP for s in base]


def _day(d: str) -> int:
    try:
        return date.fromisoformat(d[:10]).toordinal()
    except (TypeError, ValueError):
        return 0


# ------------------------------------------------------------------ feature pass
class _Hist:
    """Running counts. `commit()` moves pending rounds into the visible history."""

    def __init__(self):
        self.team = defaultdict(Counter)       # (team, map, side) -> label counts
        self.team_n = Counter()
        self.lg = defaultdict(Counter)         # (map, side) -> counts over all teams
        self.lg_n = Counter()
        self.team_e = defaultdict(Counter)     # (team, map, side, econ)
        self.lg_e = defaultdict(Counter)       # (map, side, econ) over all teams
        self.team_p = defaultdict(Counter)     # (team, map, side, prev)
        self.opp = defaultdict(Counter)        # (team, map, side, opp)
        self.dated = defaultdict(list)         # (team, map, side) -> [(day, label)]
        self.pending = []

    def add(self, r, lab):
        t, m, s = r["team"], r["map"], r["side"]
        self.team[(t, m, s)][lab] += 1
        self.team_n[(t, m, s)] += 1
        self.lg[(m, s)][lab] += 1
        self.lg_n[(m, s)] += 1
        self.team_e[(t, m, s, r["econ"])][lab] += 1
        self.lg_e[(m, s, r["econ"])][lab] += 1
        self.team_p[(t, m, s, r["prev"])][lab] += 1
        self.opp[(t, m, s, r["opp"])][lab] += 1
        self.dated[(t, m, s)].append((_day(r["date"]), lab))

    def commit(self):
        for r, lab in self.pending:
            self.add(r, lab)
        self.pending = []


def _smooth(cnt: Counter, n: float, prior: dict, a: float) -> dict:
    return {c: (cnt.get(c, 0) + a * prior[c]) / (n + a) for c in prior}


def _context_X(h: _Hist, cls: list[str], names: list[str], ctx: dict, g: list, og: list,
               alpha: float, lam: float) -> tuple[np.ndarray, list[float]]:
    """Feature matrix (one row per candidate play) for one round context, from history `h` only.

    ctx: team, map, side, econ, prev, opp, day, score ([ours, theirs] before the round).
    g / og: this game so far, [(label, won)] for the team on this side / the other team on its side.
    Returns X and the online frequency baseline (team counts on map+side, 1 pseudo-round of league).
    """
    t, m, s, e = ctx["team"], ctx["map"], ctx["side"], ctx["econ"]
    K = len(cls)
    sk = (m, s)
    lg_cnt = h.lg[sk] - h.team[(t, m, s)]
    lg_n = h.lg_n[sk] - h.team_n[(t, m, s)]
    p_lg = {c: (lg_cnt.get(c, 0) + 1.0) / (lg_n + K) for c in cls}
    p_team = _smooth(h.team[(t, m, s)], h.team_n[(t, m, s)], p_lg, alpha)
    dec, dn = Counter(), 0.0
    for d, lab in h.dated[(t, m, s)]:
        w = math.exp(-lam * max(0, ctx["day"] - d))
        dec[lab] += w
        dn += w
    p_rec = _smooth(dec, dn, p_lg, alpha)
    lge_cnt = h.lg_e[(m, s, e)] - h.team_e[(t, m, s, e)]
    p_lge = _smooth(lge_cnt, sum(lge_cnt.values()), p_lg, alpha)
    te = h.team_e[(t, m, s, e)]
    prior = {c: p_rec[c] * p_lge[c] / p_lg[c] for c in cls}     # team habit x league economy effect
    z = sum(prior.values())
    p_te = _smooth(te, sum(te.values()), {c: v / z for c, v in prior.items()}, alpha)
    tp = h.team_p[(t, m, s, ctx["prev"])]
    p_tp = _smooth(tp, sum(tp.values()), p_rec, alpha)
    to = h.opp[(t, m, s, ctx["opp"])]
    p_vo = _smooth(to, sum(to.values()), p_rec, alpha)
    last = g[-1] if g else None
    last2 = g[-2] if len(g) >= 2 else None
    olast = og[-1] if og else None
    p_game = _smooth(Counter(lab for lab, _ in g), len(g), p_rec, alpha) if g else p_rec
    score = ctx.get("score") or [0, 0]
    X = np.zeros((K, len(names)))
    for k, c in enumerate(cls):
        none = site_of(c) in (NONE_ATK, NONE_DEF)
        same_site = bool(last) and site_of(last[0]) == site_of(c)
        opp_site = bool(olast) and site_of(olast[0]) == site_of(c) and not none
        f = {"league": math.log(p_lg[c]), "team": math.log(p_team[c]), "team_recent": math.log(p_rec[c]),
             "team_econ": math.log(p_te[c]), "league_econ": math.log(p_lge[c]), "team_prev": math.log(p_tp[c]),
             "vs_opp": math.log(p_vo[c]), "is_none": float(none), "is_op": float(has_op(c)),
             "none_x_eco": float(none and e in ("eco", "half-buy")),
             "op_x_full": float(has_op(c) and e == "full-buy"),
             "none_x_trail": float(none and score[1] - score[0] >= 3),
             "last_same": float(bool(last) and last[0] == c),
             "last_same_won": float(bool(last) and last[0] == c and last[1] is True),
             "last_site_same": float(same_site),
             "last_op_same": float(bool(last) and s == "defender" and has_op(last[0]) == has_op(c)),
             "game_share": math.log(p_game[c]),
             "streak2_same": float(bool(last2) and last[0] == c and last2[0] == c),
             "opp_last_site": float(opp_site),
             "opp_last_site_won": float(opp_site and olast[1] is True),
             "last_lost_site_same": float(same_site and last[1] is False)}
        X[k] = [f[n] for n in names]
    tn = h.team_n[(t, m, s)]
    base = [(h.team[(t, m, s)].get(c, 0) + p_lg[c]) / (tn + 1.0) for c in cls]
    return X, base


def build_features(store: Store, rows: list[dict] | None = None, mode: str = "inmatch",
                   alpha: float = 8.0, half_life: float = 120.0, state: dict | None = None) -> list[dict]:
    """One chronological pass. Each item: the row, its candidate plays, the truth index, X (K x F)
    built from information available before the round, and the online frequency baseline.

    prematch: history frozen at the start of the series (what a coach has the night before).
    inmatch: every earlier round, including earlier rounds of this game.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    rows = round_rows(store) if rows is None else rows
    names = FEATURES[mode]
    h = _Hist()
    spaces = {}
    game_hist = defaultdict(list)     # (game, team, side) -> [(label, won)]
    out = []
    cur_series, cur_round, round_buf = None, None, []
    lam = math.log(2) / half_life
    for r in rows:
        if (r["game"], r["n"]) != cur_round:        # the previous round is over: it becomes history
            for rr, lab in round_buf:
                (h.add(rr, lab) if mode == "inmatch" else h.pending.append((rr, lab)))
                game_hist[(rr["game"], rr["team"], rr["side"])].append((lab, rr["won"]))
            round_buf, cur_round = [], (r["game"], r["n"])
        if mode == "prematch" and r["series"] != cur_series:   # a new series: everything before it is known
            h.commit()
            cur_series = r["series"]
        sk = (r["map"], r["side"])
        if sk not in spaces:
            spaces[sk] = class_space(store, *sk)
        cls = spaces[sk]
        truth = label(r, "setup")
        round_buf.append((r, truth))
        if truth not in cls:
            continue
        other = "defender" if r["side"] == "attacker" else "attacker"
        g = game_hist.get((r["game"], r["team"], r["side"]), []) if mode == "inmatch" else []
        og = game_hist.get((r["game"], r["opp"], other), []) if mode == "inmatch" else []
        ctx = {"team": r["team"], "map": r["map"], "side": r["side"], "econ": r["econ"], "prev": r["prev"],
               "opp": r["opp"], "day": _day(r["date"]), "score": r["score"]}
        X, base = _context_X(h, cls, names, ctx, g, og, alpha, lam)
        out.append({"row": r, "classes": cls, "y": cls.index(truth), "X": X, "base_online": base,
                    "repeat": cls.index(g[-1][0]) if g and g[-1][0] in cls else None})
    if state is not None:                       # everything, for live use after the last round
        for rr, lab in round_buf:
            (h.add(rr, lab) if mode == "inmatch" else h.pending.append((rr, lab)))
        h.commit()
        state["hist"] = h
    return out


# ------------------------------------------------------------------ conditional logit
def _pack(items):
    K = max(len(it["classes"]) for it in items)
    F = items[0]["X"].shape[1]
    X = np.zeros((len(items), K, F))
    M = np.zeros((len(items), K), dtype=bool)
    y = np.zeros(len(items), dtype=int)
    for i, it in enumerate(items):
        k = len(it["classes"])
        X[i, :k], M[i, :k], y[i] = it["X"], True, it["y"]
    return X, M, y


def _probs(X, M, w, T=1.0):
    s = np.where(M, X @ w / T, -np.inf)
    s -= s.max(axis=1, keepdims=True)
    e = np.exp(s)
    return e / e.sum(axis=1, keepdims=True)


def fit_logit(items, l2: float = 1.0, iters: int = 50) -> np.ndarray:
    """Newton-Raphson on the penalised conditional log-likelihood."""
    X, M, y = _pack(items)
    N, K, F = X.shape
    w = np.zeros(F)
    ar = np.arange(N)

    def obj(w):
        p = _probs(X, M, w)
        return np.log(np.clip(p[ar, y], 1e-12, None)).sum() - 0.5 * l2 * w @ w, p

    ll, p = obj(w)
    for _ in range(iters):
        mu = np.einsum("nk,nkf->nf", p, X)
        grad = (X[ar, y] - mu).sum(0) - l2 * w
        Exx = np.einsum("nk,nkf,nkg->fg", p, X, X)
        H = -(Exx - mu.T @ mu) - l2 * np.eye(F)
        step = np.linalg.solve(H, -grad)
        t = 1.0
        while t > 1e-4:
            ll2, p2 = obj(w + t * step)
            if ll2 >= ll - 1e-9:
                break
            t /= 2
        w, gain = w + t * step, ll2 - ll
        ll, p = ll2, p2
        if abs(gain) < 1e-6:
            break
    return w


def predict_logit(items, w, T=1.0) -> list[np.ndarray]:
    if not items:
        return []
    X, M, _ = _pack(items)
    P = _probs(X, M, w, T)
    return [P[i, :len(it["classes"])] for i, it in enumerate(items)]


# ------------------------------------------------------------------ metrics
def metrics(probs: list, items: list) -> dict:
    """top-1/top-3 accuracy, multi-class log-loss and Brier score, top-1 reliability (ECE)."""
    n = len(items)
    if not n:
        return {"n": 0}
    t1 = t3 = 0
    ll = br = 0.0
    bins = defaultdict(lambda: [0, 0.0, 0])
    for p, it in zip(probs, items):
        p = np.asarray(p, dtype=float)
        y = it["y"]
        order = np.argsort(-p, kind="stable")
        t1 += order[0] == y
        t3 += y in order[:3]
        ll -= math.log(max(p[y], 1e-12))
        onehot = np.zeros(len(p))
        onehot[y] = 1
        br += float(((p - onehot) ** 2).sum())
        b = bins[min(9, int(p[order[0]] * 10))]
        b[0] += 1
        b[1] += float(p[order[0]])
        b[2] += int(order[0] == y)
    ece = sum(abs(b[1] - b[2]) for b in bins.values()) / n
    return {"n": n, "top1": round(100 * t1 / n, 1), "top3": round(100 * t3 / n, 1),
            "logloss": round(ll / n, 4), "brier": round(br / n, 4), "ece": round(100 * ece, 1),
            "k1": int(t1), "k3": int(t3),
            "reliability": [{"bin": f"{10 * i}-{10 * i + 10}%", "n": b[0], "said": round(100 * b[1] / b[0], 1),
                             "hit": round(100 * b[2] / b[0], 1)} for i, b in sorted(bins.items())]}


def wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    if not n:
        return [0.0, 100.0]
    p = k / n
    den = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(100 * (c - m) / den, 1), round(100 * (c + m) / den, 1)]


def paired_diff(a_hits: list[int], b_hits: list[int], groups: list, reps: int = 2000, seed: int = 7) -> dict:
    """Difference in top-1 accuracy (a - b) with a 95% cluster bootstrap over games."""
    by = defaultdict(list)
    for x, y, g in zip(a_hits, b_hits, groups):
        by[g].append(x - y)
    keys = list(by)
    sums = np.array([sum(by[k]) for k in keys], dtype=float)
    cnts = np.array([len(by[k]) for k in keys], dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(keys), size=(reps, len(keys)))
    boot = sums[idx].sum(1) / cnts[idx].sum(1)
    d = sums.sum() / cnts.sum()
    return {"diff_pts": round(100 * d, 1), "ci95": [round(100 * float(np.percentile(boot, 2.5)), 1),
                                                     round(100 * float(np.percentile(boot, 97.5)), 1)],
            "p_le_0": round(float((boot <= 0).mean()), 4)}


# ------------------------------------------------------------------ protocol
def split_by_game(items: list[dict], frac: float) -> int:
    """Index of the first item of the first game that starts after `frac` of the items."""
    cut = int(len(items) * frac)
    if cut >= len(items):
        return len(items)
    g = items[cut]["row"]["game"]
    while cut > 0 and items[cut - 1]["row"]["game"] == g:
        cut -= 1
    return cut


def cross_validate(items: list[dict], l2: float) -> dict:
    """Expanding-window time-series CV on `items` (the training part only)."""
    oof_p, oof_items = [], []
    prev = split_by_game(items, CV_CUTS[0] - 0.1)
    for frac in CV_CUTS:
        cut = split_by_game(items, frac)
        tr, va = items[:prev], items[prev:cut]
        if tr and va:
            w = fit_logit(tr, l2)
            oof_p += predict_logit(va, w)
            oof_items += va
        prev = cut
    m = metrics(oof_p, oof_items)
    return {"logloss": m["logloss"], "top1": m["top1"], "n": m["n"], "oof_items": oof_items, "oof_p": oof_p}


def tune(store: Store, rows, mode: str, grid: dict = GRID, log=print) -> dict:
    """Pick (alpha, half_life, l2) by CV log-loss on the training part. The hold-out is not built here."""
    results = []
    for a in grid["alpha"]:
        for hl in grid["half_life"]:
            items = build_features(store, rows, mode, a, hl)
            train = items[:split_by_game(items, 1 - HOLDOUT)]
            for l2 in grid["l2"]:
                cv = cross_validate(train, l2)
                results.append({"alpha": a, "half_life": hl, "l2": l2, "cv_logloss": cv["logloss"],
                                "cv_top1": cv["top1"], "cv_n": cv["n"]})
                log(f"  [{mode}] alpha={a:<5} half_life={hl:<6} l2={l2:<4} CV log-loss {cv['logloss']:.4f}"
                    f"  top-1 {cv['top1']}%  (n={cv['n']})")
    best = min(results, key=lambda r: r["cv_logloss"])
    return {"best": best, "grid": results}


def evaluate(store: Store, mode: str = "inmatch", params: dict | None = None, rows=None,
             focus_teams: list[str] | None = None, log=print) -> dict:
    """Tune on train (unless `params` given), fit on all train, score the hold-out ONCE."""
    rows = round_rows(store) if rows is None else rows
    tuned = None
    if params is None:
        tuned = tune(store, rows, mode, log=log)
        params = {k: tuned["best"][k] for k in ("alpha", "half_life", "l2")}
    items = build_features(store, rows, mode, params["alpha"], params["half_life"])
    cut = split_by_game(items, 1 - HOLDOUT)
    train, test = items[:cut], items[cut:]
    cv = cross_validate(train, params["l2"])
    # temperature from out-of-fold predictions (training period only)
    T = 1.0
    if cv["oof_items"]:
        Xo, Mo, yo = _pack(cv["oof_items"])
        ar = np.arange(len(yo))
        logits = np.log(np.clip(np.vstack([np.pad(p, (0, Xo.shape[1] - len(p))) for p in cv["oof_p"]]), 1e-12, None))
        logits = np.where(Mo, logits, -np.inf)

        def nll(T):
            s = logits / T
            s = s - s.max(1, keepdims=True)
            e = np.exp(s)
            return -np.log(np.clip((e / e.sum(1, keepdims=True))[ar, yo], 1e-12, None)).sum()
        T = float(round(min(np.arange(0.6, 1.61, 0.02), key=nll), 2))
    w = fit_logit(train, params["l2"])
    p_raw = predict_logit(test, w)
    p_cal = predict_logit(test, w, T)

    # baselines on the same hold-out items
    static = _static_freq(train, test, params["alpha"])
    online = [np.array(it["base_online"]) for it in test]
    out = {"mode": mode, "params": params, "temperature": T, "features": FEATURES[mode],
           "weights": {f: round(float(v), 3) for f, v in zip(FEATURES[mode], w)},
           "train": {"items": len(train), "from": train[0]["row"]["date"], "to": train[-1]["row"]["date"]},
           "holdout": {"items": len(test), "from": test[0]["row"]["date"], "to": test[-1]["row"]["date"],
                       "games": len({it["row"]["game"] for it in test})},
           "cv": {"logloss": cv["logloss"], "top1": cv["top1"], "n": cv["n"]},
           "tuning": tuned["grid"] if tuned else None, "models": {}}
    m = out["models"]
    m["v2 calibrated"] = metrics(p_cal, test)
    m["v2 raw"] = metrics(p_raw, test)
    m["frequency, static (v1 baseline)"] = metrics(static, test)
    m["frequency, online"] = metrics(online, test)
    if mode == "inmatch":
        rep = []
        for it, p in zip(test, online):
            if it["repeat"] is None:
                rep.append(p)
            else:
                q = np.full(len(p), 0.25 / max(1, len(p) - 1))
                q[it["repeat"]] = 0.75
                rep.append(q)
        m["repeat last call"] = metrics(rep, test)
    m["v1 back-off"] = metrics(_v1_probs(store, rows, train, test), test)
    for k, v in m.items():
        v["top1_ci95"] = wilson(v["k1"], v["n"])
    hits = lambda P: [int(np.argmax(p) == it["y"]) for p, it in zip(P, test)]  # noqa: E731
    games = [it["row"]["game"] for it in test]
    out["v2_vs_baseline"] = {
        "vs_static": paired_diff(hits(p_cal), hits(static), games),
        "vs_online": paired_diff(hits(p_cal), hits(online), games),
    }
    if mode == "inmatch":
        out["v2_vs_baseline"]["vs_repeat"] = paired_diff(hits(p_cal), hits(rep), games)
    if focus_teams:
        out["teams"] = []
        for t in focus_teams:
            sel = [i for i, it in enumerate(test) if it["row"]["team"] == t]
            if not sel:
                continue
            sub = [test[i] for i in sel]
            out["teams"].append({"team": store.team_names.get(t, t), "n": len(sel),
                                 "v2": metrics([p_cal[i] for i in sel], sub)["top1"],
                                 "static": metrics([static[i] for i in sel], sub)["top1"],
                                 "online": metrics([online[i] for i in sel], sub)["top1"]})
    for v in m.values():
        v.pop("k3", None)
    return out


def _static_freq(train, test, alpha):
    """v1's naive baseline as a distribution: the team's frequency on map+side in the training rounds."""
    cnt, lg = defaultdict(Counter), defaultdict(Counter)
    for it in train:
        r = it["row"]
        lab = it["classes"][it["y"]]
        cnt[(r["team"], r["map"], r["side"])][lab] += 1
        lg[(r["map"], r["side"])][lab] += 1
    out = []
    for it in test:
        r, cls = it["row"], it["classes"]
        L = lg[(r["map"], r["side"])]
        ln = sum(L.values())
        prior = {c: (L.get(c, 0) + 1) / (ln + len(cls)) for c in cls}
        T = cnt[(r["team"], r["map"], r["side"])]
        out.append(np.array([(T.get(c, 0) + 0.01 * prior[c]) / (sum(T.values()) + 0.01) for c in cls]))
    return out


def _v1_probs(store, rows, train, test):
    """The v1 back-off model, fitted on the training rounds only (as in its own back-test)."""
    train_ids = {id(it["row"]) for it in train}
    model = IGLModel(store, [r for r in rows if id(r) in train_ids])
    out = []
    for it in test:
        r = it["row"]
        pred = model.predict(r["team"], r["map"], r["side"], r["econ"], r["prev"], None, "setup")
        pm = {c["label"]: c["p"] for c in pred["classes"]}
        p = np.array([pm.get(c, 0.0) + 1e-4 for c in it["classes"]])
        out.append(p / p.sum())
    return out


# ------------------------------------------------------------------ live use (war room, counter-plan lab)
# Chosen by time-series CV on the training 80% (see `tune`); T from out-of-fold predictions.
# Re-run `python -m scout.igl_ml` after the data changes and copy the printed values here.
TUNED = {"prematch": {"alpha": 8.0, "half_life": 120.0, "l2": 3.0, "T": 0.94},
         "inmatch": {"alpha": 3.0, "half_life": 365.0, "l2": 0.3, "T": 0.92}}     # official GRID data, 2026-12-05


class LiveModel:
    """v2 refitted on ALL rounds with the CV-chosen parameters, for live questions.

    `predict()` uses the in-match feature set when the coach gives what the team did earlier
    in this game (`game`), else the pre-match set. Probabilities are temperature-scaled.
    """

    def __init__(self, store: Store, tuned: dict | None = None):
        self.store, self.tuned = store, tuned or TUNED
        rows = round_rows(store)
        self.fits = {}
        for mode in MODES:
            p = self.tuned[mode]
            st = {}
            items = build_features(store, rows, mode, p["alpha"], p["half_life"], state=st)
            w = fit_logit(items, p["l2"]) if items else np.zeros(len(FEATURES[mode]))
            self.fits[mode] = {"w": w, "hist": st["hist"], "n": len(items)}
        self.last_day = _day(rows[-1]["date"]) if rows else 0

    def predict(self, team: str, map_name: str, side: str, econ: str | None = None, prev: str | None = None,
                opp: str | None = None, game: list | None = None, opp_game: list | None = None) -> dict:
        """game / opp_game: [(label, won)] earlier in this game for the team (same side) / the other team."""
        mode = "inmatch" if game or opp_game else "prematch"
        p, fit = self.tuned[mode], self.fits[mode]
        cls = class_space(self.store, map_name, side)
        if not cls:
            return {"mode": mode, "classes": []}
        ctx = {"team": team, "map": map_name, "side": side, "econ": econ or "full-buy", "prev": prev or "first",
               "opp": opp, "day": self.last_day, "score": [0, 0]}
        X, base = _context_X(fit["hist"], cls, FEATURES[mode], ctx, game or [], opp_game or [],
                             p["alpha"], math.log(2) / p["half_life"])
        w = fit["w"]
        s = X @ w / p["T"]
        e = np.exp(s - s.max())
        probs = e / e.sum()
        h = fit["hist"]
        order = np.argsort(-probs, kind="stable")
        top = int(order[0])
        # why: each feature group's push toward the top call, relative to the probability-weighted average
        mean = probs @ X
        groups = defaultdict(float)
        for j, f in enumerate(FEATURES[mode]):
            groups[FEATURE_GROUP[f]] += float(w[j] * (X[top, j] - mean[j]) / p["T"])
        cnt = h.team[(team, map_name, side)]
        return {"mode": mode, "T": p["T"], "n_team": int(h.team_n[(team, map_name, side)]),
                "classes": [{"label": cls[i], "p": round(float(probs[i]), 4), "pct": round(100 * float(probs[i])),
                             "baseline_pct": round(100 * base[i]), "season_k": int(cnt.get(cls[i], 0))}
                            for i in order],
                "why": [{"group": g, "logit": round(v, 3)} for g, v in sorted(groups.items(), key=lambda x: -abs(x[1]))]}


_LOCK, _CARD_LOCK = threading.Lock(), threading.Lock()


def live_model(store: Store) -> LiveModel:
    m = getattr(store, "_igl_live", None)
    if m is None:
        with _LOCK:
            m = getattr(store, "_igl_live", None)
            if m is None:
                m = store._igl_live = LiveModel(store)
    return m


def _trust(card: dict | None, mode: str, p: float) -> dict | None:
    """How often reads at this confidence were right on the unseen 20% (from the model card)."""
    if not card:
        return None
    m = card["modes"].get(mode, {}).get("models", {}).get("v2 calibrated")
    if not m:
        return None
    i = min(9, int(p * 10))
    b = next((x for x in m["reliability"] if x["bin"] == f"{10 * i}-{10 * i + 10}%"), None)
    return {"bin": f"{10 * i}-{10 * i + 10}%", "said": b["said"] if b else None, "hit": b["hit"] if b else None,
            "n": b["n"] if b else 0, "reliability": m["reliability"], "ece": m["ece"]}


def timeout_read(store: Store, team: str, map_name: str, side: str, econ: str | None = None,
                 our: str | None = None, game: list | None = None, opp_game: list | None = None) -> dict:
    """The war-room timeout: their next call from the game so far, why, and what happens if they win or lose.

    game: their earlier rounds ON THIS SIDE in this game, [{"call": label, "won": bool}], oldest first.
    opp_game: our earlier rounds on the other side, same shape (where we went, did we win).
    """
    if map_name not in store.geo:
        raise ValueError("unknown map")
    if side not in ("attacker", "defender"):
        raise ValueError("side must be attacker or defender")
    if econ and econ not in ("pistol", "eco", "half-buy", "full-buy"):
        raise ValueError("unknown economy")
    other = "defender" if side == "attacker" else "attacker"
    mine, theirs = class_space(store, map_name, side), class_space(store, map_name, other)

    def parse(seq, allowed, who):
        out = []
        for x in (seq or [])[:24]:
            call, won = (x.get("call"), x.get("won")) if isinstance(x, dict) else (None, None)
            if call not in allowed or not isinstance(won, bool):
                raise ValueError(f"{who}: each round needs call in {allowed} and won true/false")
            out.append((call, won))
        return out

    g, og = parse(game, mine, "game"), parse(opp_game, theirs, "opp_game")
    live = live_model(store)
    prev = ("won" if g[-1][1] else "lost") if g else None
    read = live.predict(team, map_name, side, econ, prev, our, g, og)
    if not read["classes"]:
        return {"read": read, "branches": [], "sites": []}
    top = read["classes"][0]
    branches = []
    for won in (True, False):
        nxt = live.predict(team, map_name, side, econ, "won" if won else "lost", our, g + [(top["label"], won)], og)
        branches.append({"if": f"they {'win' if won else 'lose'} this round on {top['label']}", "won": won,
                         "classes": nxt["classes"][:3],
                         "changed": nxt["classes"][0]["label"] != top["label"]})
    geo = store.geo[map_name]
    xy = {geo.site_name(z["id"]): (z["x"], z["y"]) for z in geo.plant_zones}
    sites = []
    for name, (x, y) in xy.items():
        tot = sum(c["p"] for c in read["classes"] if site_of(c["label"]) == name)
        op = sum(c["p"] for c in read["classes"] if site_of(c["label"]) == name and has_op(c["label"]))
        sites.append({"site": name, "x": x, "y": y, "p": round(tot, 4), "pct": round(100 * tot),
                      "op_pct": round(100 * op)})
    none = sum(c["p"] for c in read["classes"] if site_of(c["label"]) in (NONE_ATK, NONE_DEF))
    card = model_card(store, compute=False)
    mode_stats = None
    if card and read["mode"] in card["modes"]:
        mm = card["modes"][read["mode"]]
        mode_stats = {k: {"top1": v["top1"], "top1_ci95": v["top1_ci95"], "logloss": v["logloss"], "brier": v["brier"],
                          "ece": v["ece"], "n": v["n"]} for k, v in mm["models"].items()}
    return {"team": store.team_names.get(team, team), "map": map_name, "side": side, "economy": econ,
            "game": [{"call": c, "won": w} for c, w in g], "opp_game": [{"call": c, "won": w} for c, w in og],
            "classes_mine": mine, "classes_theirs": theirs,
            "read": read, "branches": branches, "sites": sites, "none_pct": round(100 * none),
            "trust": _trust(card, read["mode"], top["p"]), "holdout": mode_stats,
            "card_pending": card is None}


def fingerprint(store: Store) -> str:
    rows = round_rows(store)
    return f"{len(rows)}:{rows[-1]['id'] if rows else ''}"


def eval_path(store: Store):
    return store.cache_dir / "igl_eval.json"


def run_report(store: Store, tune_params: bool = True, log=print) -> dict:
    """Both modes, focus teams, and the fingerprint of the data they were run on."""
    focus = [t["id"] for t in store.teams()[:3]]
    res = {"fingerprint": fingerprint(store), "created": date.today().isoformat(), "modes": {}}
    for mode in MODES:
        params = None if tune_params else {k: TUNED[mode][k] for k in ("alpha", "half_life", "l2")}
        res["modes"][mode] = evaluate(store, mode, params, focus_teams=focus, log=log)
    return res


def model_card(store: Store, compute: bool = True) -> dict | None:
    """The saved evaluation for this data (written by `python -m scout.igl_ml --write`), or a fresh
    run with the TUNED parameters when none matches. Never tunes inside the app."""
    cached = getattr(store, "_igl_card", None)
    if cached is not None or not compute:
        return cached if cached is not None else _model_card(store, False)
    with _CARD_LOCK:
        return _model_card(store, True)


def _model_card(store: Store, compute: bool) -> dict | None:
    cached = getattr(store, "_igl_card", None)
    if cached is not None:
        return cached
    import json
    f = eval_path(store)
    card = None
    if f.exists():
        try:
            card = json.loads(f.read_text())
        except ValueError:
            card = None
        if card and card.get("fingerprint") != fingerprint(store):
            card = None
    if card is None and compute:
        card = run_report(store, tune_params=False, log=lambda *a, **k: None)
        try:
            f.write_text(json.dumps(card, default=float))
        except OSError:
            pass
    if card is not None:
        for m in card["modes"].values():
            m.pop("tuning", None)
        store._igl_card = card
    return card


def main(argv=None):
    import argparse
    import json

    from . import config
    ap = argparse.ArgumentParser(description="Evaluate the v2 next-round model against baselines (honest hold-out).")
    ap.add_argument("--demo", action="store_true", help="use the synthetic demo cache")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quick", action="store_true", help="skip tuning, use the TUNED parameters")
    ap.add_argument("--write", action="store_true", help="save the report next to the data (.cache/igl_eval.json)")
    a = ap.parse_args(argv)
    store = Store(config.CACHE_DIR / "demo" if a.demo else config.CACHE_DIR)
    res = run_report(store, tune_params=not a.quick, log=(lambda *x, **k: None) if a.json else print)
    if a.write:
        eval_path(store).write_text(json.dumps(res, default=float))
    if a.json:
        print(json.dumps(res, indent=1, default=float))
        return 0
    for mode, r in res["modes"].items():
        print(f"\n=== {mode}: train {r['train']['items']} rounds ({r['train']['from']}..{r['train']['to']}), "
              f"hold-out {r['holdout']['items']} rounds / {r['holdout']['games']} maps "
              f"({r['holdout']['from']}..{r['holdout']['to']})")
        print(f"params {r['params']}  T={r['temperature']}  CV log-loss {r['cv']['logloss']}")
        print(f"{'model':<34}{'top-1':>7}{'95% CI':>15}{'top-3':>7}{'logloss':>9}{'brier':>8}{'ECE':>6}")
        for k, v in r["models"].items():
            ci = f"{v['top1_ci95'][0]}-{v['top1_ci95'][1]}"
            print(f"{k:<34}{v['top1']:>7}{ci:>15}{v['top3']:>7}{v['logloss']:>9}{v['brier']:>8}{v['ece']:>6}")
        for k, v in r["v2_vs_baseline"].items():
            print(f"  v2 {k}: {v['diff_pts']:+} pts top-1, 95% CI {v['ci95']}, P(<=0)={v['p_le_0']}")
        print("  reliability (v2 calibrated): " + ", ".join(
            f"{b['bin']} said {b['said']} hit {b['hit']} (n={b['n']})" for b in r["models"]["v2 calibrated"]["reliability"]))
        print("  weights: " + ", ".join(f"{f}={v}" for f, v in r["weights"].items()))
        for t in r.get("teams", []):
            print(f"  {t['team']:<20} n={t['n']:<4} v2 {t['v2']}  static {t['static']}  online {t['online']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
