"""The hosted judge demo (scripts/export_static_demo.py + web/static-demo.js).

* the export is complete, synthetic-only, keyless and passes the GRID-data guard;
* the browser ports (utility placement, timeout read, scenario parser) give the same answers as the
  Python engine on the synthetic data (run under Node when it is installed).
"""
import importlib.util
import itertools
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from scout import analytics, config, igl, igl_agent, igl_ml
from scout.server import App

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


exporter = _load("export_static_demo")
guard = _load("check_no_grid_data")
MAP = "proving-grounds"


@pytest.fixture(scope="module")
def demo(store, tmp_path_factory):
    out = tmp_path_factory.mktemp("static") / "demo"
    mp = pytest.MonkeyPatch()
    mp.setattr(config, "anthropic_key", lambda: None)   # the export must never reach Claude
    igl_ml.model_card(store, compute=True)
    counts = exporter.export(out, store, log=lambda *a: None)
    yield out, counts
    mp.undo()


def read(out, rel):
    return json.loads((out / rel).read_text())


def test_export_has_every_view(demo):
    out, counts = demo
    for f in ("index.html", "app.js", "styles.css", "static-demo.js", "report.html", "vercel.json",
              "api/meta.json", "api/igl-card.json", "api/silhouette.json", "api/casts.json"):
        assert (out / f).is_file(), f
    meta = read(out, "api/meta.json")
    assert meta["source"] == "synthetic" and meta["static_demo"]
    teams = [t["id"] for t in meta["teams"]]
    for t in teams:
        for kind in ("roster", "operator", "insights", "brief", "igl-options", "report"):
            assert (out / "api" / kind / f"{t}.json").is_file(), (kind, t)
        assert (out / "api" / "ask" / f"{t}__{MAP}.json").is_file()
        assert (out / "api" / "timeout" / f"{t}__{MAP}.json").is_file()
    assert counts["ask"] == len(teams) * 2 * 5 * 4 * 4 * 3
    assert read(out, "api/igl-card.json")["pending"] is False


def test_export_is_keyless_and_labelled(demo):
    out, _ = demo
    html = (out / "index.html").read_text()
    assert exporter.BANNER in html and "hidden>" not in html.split('id="synthetic-banner"')[1][:200]
    assert exporter.BANNER in (out / "report.html").read_text()
    assert "/MIBR/" not in (out / "app.js").read_text()     # no real team name in the shipped UI
    for t in ("t-alpha", "t-bravo", "t-c9"):
        opts = read(out, f"api/igl-options/{t}.json")
        assert all(v["llm"] is False for v in opts.values())          # the UI never offers the agent
        for b in read(out, f"api/brief/{t}.json").values():
            assert b["engine"] == "deterministic" and "no API key" in b["reason"]
        for a in read(out, f"api/ask/{t}__{MAP}.json").values():
            assert a["engine"] == "deterministic" and a["cost_usd"] == 0 and a["trace"] == []
    for f in out.rglob("*"):
        if f.is_file():
            assert "sk-ant-" not in f.read_text(errors="replace")


def test_export_passes_grid_data_guard(demo):
    out, _ = demo
    paths = [str(f.relative_to(out)) for f in out.rglob("*") if f.is_file()]
    assert guard.violations(paths, root=out) == []
    assert guard.main(["--dir", str(out)]) == 0


def test_precomputed_answers_match_the_live_api(demo, store):
    out, _ = demo
    app = App(store)
    p = {"team": "t-alpha", "map": MAP, "event": "", "last_n": "5", "opponent": "t-c9", "side": "defender"}
    assert read(out, "api/operator/t-alpha.json")[exporter.canon(p)] == json.loads(
        json.dumps(app.operator(exporter.q_of(p))))
    p = {"team": "t-alpha", "map": MAP, "mode": "opponent", "our": "t-c9"}
    cards = read(out, "api/insights/t-alpha.json")[exporter.canon(p)]["cards"]
    assert cards and cards[0]["claim"] == app.insights(exporter.q_of(p))["cards"][0]["claim"]
    res = igl_agent.ask(store, "t-alpha", MAP, "", {"side": "attacker", "economy": "eco", "previous_round": "lost"},
                        use_llm=False)
    assert read(out, f"api/ask/t-alpha__{MAP}.json")["attacker|eco|lost||setup"]["answer"] == res["answer"]


# ------------------------------------------------------------------ parity with the Python engine (Node)
def _utility_cases(store):
    rng = random.Random(5)
    classes = ["placeable", "recon", "smoke", "stall", "flash"]
    cases = []
    for team, side in itertools.product(("t-alpha", "t-bravo", "t-c9"), ("", "defender", "attacker")):
        for r in range(1, 6):
            for cls in itertools.combinations(classes, r):
                if r in (1, 5) or rng.random() < 0.25:
                    cases.append({"team": team, "map": MAP, "side": side, "cls": ",".join(cls)})
    roster = {t: analytics.roster(store, analytics.Filters(team=t)) for t in ("t-alpha", "t-bravo", "t-c9")}
    for _ in range(120):
        team = rng.choice(list(roster))
        q = {"team": team, "map": MAP, "side": rng.choice(["", "defender", "attacker"]),
             "cls": ",".join(rng.sample(classes, rng.randint(0, 3)))}
        extra = rng.choice(["player", "agent", "ability", "time", "sample", "none"])
        if extra == "player":
            q["player"] = rng.choice(roster[team]["players"])["id"]
        elif extra == "agent":
            q["agent"] = rng.choice(rng.choice(roster[team]["players"])["agents"])["agent"]
        elif extra == "ability":
            q["ability"] = rng.choice(roster[team]["abilities"])["id"]
            q["cls"] = ""
        elif extra == "time":
            t0 = rng.choice([-25, 0, 5, 20, 40])
            q["t0"], q["t1"] = str(t0), str(rng.choice([t0 + 5, t0 + 20, 95]))
        elif extra == "sample":
            q["last_n"] = rng.choice(["5", "10"])
            q["opponent"] = rng.choice(["", "t-c9" if team != "t-c9" else "t-alpha"])
            q["event"] = rng.choice(["", "Synthetic Demo Cup", "demo"])
        cases.append({k: v for k, v in q.items() if v != ""})
    return cases


def _timeout_cases(store):
    rng = random.Random(11)
    cases = []
    for team, side in itertools.product(("t-alpha", "t-bravo", "t-c9"), ("defender", "attacker")):
        mine = igl_ml.class_space(store, MAP, side)
        theirs = igl_ml.class_space(store, MAP, "attacker" if side == "defender" else "defender")
        for _ in range(14):
            game = [{"call": rng.choice(mine), "won": rng.random() < 0.5} for _ in range(rng.choice([0, 0, 1, 2, 3, 5, 8]))]
            opp = [{"call": rng.choice(theirs), "won": rng.random() < 0.5}] if rng.random() < 0.4 else []
            cases.append({"team": team, "our": "t-c9", "map": MAP, "side": side,
                          "economy": rng.choice(["", *igl.ECONS]), "game": game, "opp_game": opp})
    return cases


SCENARIO_QUESTIONS = [
    "They're on an eco after losing pistol. What do they do on attack?",
    "If we stack Site 2 early, where does their Operator go on defense?",
    "Full buy after a won round on defense: where is the setup?",
    "after winning the pistol on T side", "force buy hit", "we smoke B heavy, retake?", "util on site 1",
    "what about a save round", "gun round after a lost round", "do they AWP mid on d", "half-buy bonus attack",
    "Stacking A", "", "pistol", "after losing", "they hold with an op",
]


def _close(a, b, path="$"):
    if isinstance(a, float) or isinstance(b, float):
        assert isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-9 + 1e-12 * abs(b), (path, a, b)
    elif isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), (path, sorted(set(a) ^ set(b)))
        for k in a:
            _close(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, (list, tuple)):
        assert isinstance(b, (list, tuple)) and len(a) == len(b), (path, len(a), len(b) if isinstance(b, list) else b)
        for i, (x, y) in enumerate(zip(a, b)):
            _close(x, y, f"{path}[{i}]")
    else:
        assert a == b, (path, a, b)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_browser_engine_matches_python(demo, store, tmp_path):
    out, _ = demo
    sites = igl_agent.Tools(store, "t-alpha", MAP).sites + ["Site 3"]
    ucases, tcases = _utility_cases(store), _timeout_cases(store)
    rounds = [[x / 8, 0] for x in range(-20, 21)] + [[6.25, 1], [18.75, 1], [0.125, 2], [2.675, 2], [1.0005, 3],
                                                     [-0.0004, 3], [12.345, 1], [99.95, 1], [0.5, 0], [1.5, 0]]
    sums = [[0.1] * 10, [1e16, 1.0, -1e16], [0.3, 0.2, 0.1, -0.6], [2000.5, -1999.9, 0.7]]
    cases = {"utility": ucases, "timeout": tcases, "scenario": [[q, sites] for q in SCENARIO_QUESTIONS],
             "round": rounds, "sum": sums}
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(cases))
    res = subprocess.run(["node", str(ROOT / "tests" / "js" / "parity.js"), str(out), str(f)],
                         capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    js = json.loads(res.stdout)
    assert len(js["utility"]) == len(ucases) > 200 and len(js["timeout"]) == len(tcases) == 84
    assert [round(x, nd) for x, nd in rounds] == js["round"]
    assert [sum(xs) for xs in sums] == js["sum"]
    for q, got in zip(SCENARIO_QUESTIONS, js["scenario"]):
        assert igl_agent.heuristic_scenario(q, sites) == got, q
    for q, got in zip(ucases, js["utility"]):
        want = json.loads(json.dumps(analytics.utility(store, analytics.Filters.from_query(
            {k: [v] for k, v in q.items()}, store))))
        _close(want, got, json.dumps(q))
    assert any(u["zones"] for u in js["utility"])
    for b, got in zip(tcases, js["timeout"]):
        want = json.loads(json.dumps(igl_ml.timeout_read(store, b["team"], MAP, b["side"], b["economy"] or None,
                                                         b["our"], b["game"], b["opp_game"])))
        _close(want, got, json.dumps(b))
    assert {r["read"]["mode"] for r in js["timeout"]} == {"prematch", "inmatch"}
