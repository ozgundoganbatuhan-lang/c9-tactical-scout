"""v2 next-round model: no leakage, the fit, the honest evaluation, the timeout read, the counter-plan check."""
import json
import math
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from scout import counterplan, igl, igl_ml
from scout.server import App, make_handler

TEAM, MAP = "t-alpha", "proving-grounds"
PARAMS = {"alpha": 8.0, "half_life": 120.0, "l2": 3.0}


@pytest.fixture(scope="module")
def items(store):
    return igl_ml.build_features(store, None, "inmatch", 8.0, 120.0)


# ---------------- features: built from the past only ----------------
@pytest.mark.parametrize("mode", igl_ml.MODES)
def test_features_never_see_the_future(store, mode):
    rows = igl.round_rows(store)
    full = igl_ml.build_features(store, rows, mode, 8.0, 120.0)
    cut = len(rows) * 2 // 3
    part = igl_ml.build_features(store, rows[:cut], mode, 8.0, 120.0)
    # every round that exists in both runs gets exactly the same features: nothing after it leaked in
    for a, b in zip(part, full):
        assert a["row"]["id"] == b["row"]["id"] and a["row"]["team"] == b["row"]["team"]
        assert np.allclose(a["X"], b["X"]) and a["y"] == b["y"]


def test_round_outcome_is_not_a_feature_of_its_own_round(store):
    rows = igl.round_rows(store)
    items = igl_ml.build_features(store, rows, "inmatch", 8.0, 120.0)
    first = items[50]
    flipped = [dict(r) for r in rows]
    i = rows.index(first["row"])
    flipped[i]["site"] = "Site 1" if first["row"]["site"] != "Site 1" else "Site 2"
    flipped[i]["won"] = not first["row"]["won"]
    again = igl_ml.build_features(store, flipped, "inmatch", 8.0, 120.0)
    assert np.allclose(again[50]["X"], first["X"])


def test_prematch_ignores_the_current_series(store):
    rows = igl.round_rows(store)
    items = igl_ml.build_features(store, rows, "prematch", 8.0, 120.0)
    names = igl_ml.FEATURES["prematch"]
    j = names.index("team")
    by_series = {}
    for it in items:
        r = it["row"]
        key = (r["series"], r["team"], r["map"], r["side"])
        by_series.setdefault(key, []).append(it["X"][:, j])
    # the team's frequency feature is frozen for the whole series
    for xs in by_series.values():
        assert all(np.allclose(xs[0], x) for x in xs)
    assert "last_same" not in names and "last_same" in igl_ml.FEATURES["inmatch"]


def test_class_space_is_structural(store):
    assert igl_ml.class_space(store, MAP, "attacker") == ["Site 1", "Site 2", "no plant"]
    d = igl_ml.class_space(store, MAP, "defender")
    assert d[:3] == ["Site 1", "Site 2", "no setup"] and d[3:] == [c + " + Operator" for c in d[:3]]


def test_split_by_game_keeps_games_whole(items):
    cut = igl_ml.split_by_game(items, 0.8)
    assert 0 < cut < len(items)
    assert items[cut - 1]["row"]["game"] != items[cut]["row"]["game"]


# ---------------- the fit and the metrics ----------------
def test_conditional_logit_recovers_planted_weights():
    rng = np.random.default_rng(0)
    w_true = np.array([1.5, -0.8])
    data = []
    for _ in range(3000):
        K = rng.integers(2, 5)
        X = rng.normal(size=(K, 2))
        s = X @ w_true
        p = np.exp(s - s.max())
        p /= p.sum()
        data.append({"X": X, "classes": list(range(K)), "y": int(rng.choice(K, p=p))})
    w = igl_ml.fit_logit(data, l2=0.01)
    assert np.allclose(w, w_true, atol=0.15)
    P = igl_ml.predict_logit(data[:5], w)
    assert all(math.isclose(p.sum(), 1.0, abs_tol=1e-9) for p in P)


def test_metrics_on_a_known_case():
    its = [{"y": 0}, {"y": 1}]
    m = igl_ml.metrics([np.array([0.8, 0.2]), np.array([0.6, 0.4])], its)
    assert m["top1"] == 50.0 and m["top3"] == 100.0
    assert math.isclose(m["logloss"], round(-(math.log(0.8) + math.log(0.4)) / 2, 4))
    assert math.isclose(m["brier"], round((0.04 + 0.04 + 0.36 + 0.36) / 2, 4))
    assert sum(b["n"] for b in m["reliability"]) == 2
    lo, hi = igl_ml.wilson(50, 100)
    assert lo < 50 < hi


def test_paired_bootstrap_sign():
    d = igl_ml.paired_diff([1] * 60 + [0] * 40, [1] * 40 + [0] * 60, [i % 10 for i in range(100)])
    assert d["diff_pts"] == 20.0 and d["ci95"][0] > 0 and d["p_le_0"] == 0


# ---------------- honest evaluation ----------------
def test_evaluate_scores_a_later_holdout_against_baselines(store):
    r = igl_ml.evaluate(store, "inmatch", dict(PARAMS), log=lambda *a, **k: None)
    assert r["train"]["to"] <= r["holdout"]["from"]
    assert r["train"]["items"] >= 3 * r["holdout"]["items"] > 0
    names = set(r["models"])
    assert {"v2 calibrated", "v2 raw", "frequency, static (v1 baseline)", "frequency, online", "repeat last call",
            "v1 back-off"} <= names
    for m in r["models"].values():
        assert 0 <= m["top1"] <= m["top3"] <= 100 and m["logloss"] > 0 and 0 <= m["brier"] <= 2
    assert 0.5 <= r["temperature"] <= 1.6
    assert set(r["v2_vs_baseline"]) == {"vs_static", "vs_online", "vs_repeat"}


def test_tuning_only_sees_the_training_part(store, monkeypatch):
    seen = []
    real = igl_ml.cross_validate

    def spy(items, l2):
        seen.append(items[-1]["row"]["date"])
        return real(items, l2)
    monkeypatch.setattr(igl_ml, "cross_validate", spy)
    grid = {"alpha": (8.0,), "half_life": (120.0,), "l2": (3.0,)}
    igl_ml.tune(store, None, "prematch", grid, log=lambda *a, **k: None)
    items = igl_ml.build_features(store, None, "prematch", 8.0, 120.0)
    hold_from = items[igl_ml.split_by_game(items, 1 - igl_ml.HOLDOUT)]["row"]["date"]
    assert seen and all(d <= hold_from for d in seen)


def test_model_card_is_saved_and_invalidated_by_new_data(store, tmp_path, monkeypatch):
    monkeypatch.setattr(igl_ml, "eval_path", lambda s: tmp_path / "igl_eval.json")
    for attr in ("_igl_card",):
        if hasattr(store, attr):
            delattr(store, attr)
    card = igl_ml.model_card(store)
    assert (tmp_path / "igl_eval.json").exists() and set(card["modes"]) == set(igl_ml.MODES)
    del store._igl_card
    (tmp_path / "igl_eval.json").write_text(json.dumps({**card, "fingerprint": "stale"}))
    assert igl_ml.model_card(store, compute=False) is None


# ---------------- live read (war room timeout) ----------------
def test_live_model_reads_the_planted_setup(store):
    live = igl_ml.live_model(store)
    r = live.predict(TEAM, MAP, "defender", "full-buy")
    assert r["mode"] == "prematch" and math.isclose(sum(c["p"] for c in r["classes"]), 1.0, abs_tol=0.01)
    assert igl_ml.site_of(r["classes"][0]["label"]) == "Site 2"      # synthetic Alpha sets up on Site 2
    g = live.predict(TEAM, MAP, "defender", "full-buy", "lost", None, [("Site 1", False), ("Site 1", False)])
    assert g["mode"] == "inmatch" and {w["group"] for w in g["why"]} >= {"This game so far", "Season habit"}
    p1 = next(c["p"] for c in g["classes"] if c["label"] == "Site 1")
    p0 = next(c["p"] for c in r["classes"] if c["label"] == "Site 1")
    assert p1 > p0                                                   # the game so far moves the read


def test_timeout_read_payload_and_validation(store):
    r = igl_ml.timeout_read(store, TEAM, MAP, "defender", "full-buy", "t-c9",
                            [{"call": "Site 2", "won": True}], [{"call": "Site 1", "won": False}])
    assert r["read"]["mode"] == "inmatch" and len(r["branches"]) == 2
    assert {b["won"] for b in r["branches"]} == {True, False}
    assert {s["site"] for s in r["sites"]} == {"Site 1", "Site 2"}
    assert 99 <= sum(s["pct"] for s in r["sites"]) + r["none_pct"] <= 101
    json.dumps(r)
    with pytest.raises(ValueError):
        igl_ml.timeout_read(store, TEAM, MAP, "defender", game=[{"call": "Site 9", "won": True}])
    with pytest.raises(ValueError):
        igl_ml.timeout_read(store, TEAM, MAP, "defender", game=[{"call": "Site 1", "won": "yes"}])
    with pytest.raises(ValueError):
        igl_ml.timeout_read(store, TEAM, MAP, "both")


# ---------------- counter-plan payoffs: measured, then re-checked out of sample ----------------
def test_relations():
    assert counterplan.relation("attack", "Site 1", "Site 1 + Operator") == "on|op"
    assert counterplan.relation("attack", "Site 1", "Site 2") == "away|noop"
    assert counterplan.relation("attack", "Site 1", "no setup") == "none|noop"
    assert counterplan.relation("defend", "Site 1", "spread") == "spread"
    assert counterplan.relation("defend", "Site 2", "Site 2") == "on"


def test_counterplan_simulation_and_holdout_check(store):
    r = counterplan.simulate(store, "t-c9", TEAM, MAP, "attack", "any", sims=500)
    assert [p["plan"] for p in r["plans"]] and math.isclose(sum(p["p_best"] for p in r["plans"]), 1.0, abs_tol=0.01)
    assert r["plans"][0]["ewr_pct"] >= r["plans"][-1]["ewr_pct"]
    assert r["verdict"]["level"] in ("edge", "lean", "toss-up") and "Observational" in r["caveat"]
    for p in r["plans"]:
        assert p["ci90"][0] <= p["ewr_pct"] <= p["ci90"][1]
    chk = counterplan.holdout_check(store, "any")
    assert chk["train_rounds"] > chk["holdout_rounds"] > 0
    for m in chk["modes"].values():
        assert m["contrasts"] and all(c["replicated"] in ("yes", "no", "same direction, not significant", "no data")
                                      for c in m["contrasts"])


# ---------------- HTTP ----------------
class _Client:
    def __init__(self, base):
        self.base = base

    def _do(self, req):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def get(self, path):
        return self._do(self.base + path)

    def post(self, path, body):
        return self._do(urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                               headers={"Content-Type": "application/json"}))


@pytest.fixture(scope="module")
def client(store):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(store)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield _Client(f"http://127.0.0.1:{httpd.server_address[1]}")
    httpd.shutdown()


def test_timeout_and_card_over_http(client):
    body = {"team": TEAM, "map": MAP, "side": "attacker", "economy": "full-buy",
            "game": [{"call": "Site 1", "won": True}]}
    st, r = client.post("/api/igl/timeout", body)
    assert st == 200 and r["read"]["mode"] == "inmatch" and r["branches"]
    st, r = client.post("/api/igl/timeout", {**body, "game": [{"call": "Site 7", "won": True}]})
    assert st == 400
    st, c = client.get("/api/igl/card")
    assert st == 200 and "pending" in c


def test_prematch_history_includes_every_earlier_series(store):
    rows = igl.round_rows(store)
    items = igl_ml.build_features(store, rows, "prematch", 8.0, 120.0)
    series = list(dict.fromkeys(r["series"] for r in rows))
    it = next(x for x in items if x["row"]["series"] == series[2])
    r, cls = it["row"], it["classes"]
    before = [x for x in rows[:rows.index(r)] if x["series"] != r["series"]]
    other = [x for x in before if x["map"] == r["map"] and x["side"] == r["side"] and x["team"] != r["team"]]
    from collections import Counter
    cnt = Counter(igl.label(x, "setup") for x in other)
    expect = [math.log((cnt.get(c, 0) + 1) / (len(other) + len(cls))) for c in cls]
    j = igl_ml.FEATURES["prematch"].index("league")
    assert np.allclose(it["X"][:, j], expect)    # the last round of the previous series is included too
