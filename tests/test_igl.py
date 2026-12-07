"""Opponent IGL simulator: the data model, its tools, the agent loop (mocked client) and the API."""
import json
import math
from types import SimpleNamespace as NS

import pytest

from scout import igl, igl_agent

TEAM, MAP = "t-alpha", "proving-grounds"


@pytest.fixture(scope="module")
def model(store):
    return igl.model_for(store)


# ---------------- model (pure) ----------------
def test_econ_bucket_and_interval():
    assert igl.econ_bucket(1, None) == "pistol" and igl.econ_bucket(13, 99999) == "pistol"
    assert igl.econ_bucket(2, 3000) == "eco" and igl.econ_bucket(2, 12000) == "half-buy" and igl.econ_bucket(2, 20000) == "full-buy"
    assert igl.econ_bucket(5, None) is None
    lo, hi = igl.interval(0.5, 40)
    assert lo < 50 < hi and igl.interval(0.5, 0) == [0, 100]


def test_round_rows_are_chronological_and_complete(store):
    rows = igl.round_rows(store)
    assert rows and all(r["side"] in ("attacker", "defender") for r in rows)
    assert {r["prev"] for r in rows} <= set(igl.PREVS)
    first = [r for r in rows if r["n"] == 1]
    assert all(r["prev"] == "first" and r["econ"] == "pistol" for r in first)
    assert all(r["site"] in (igl.NO_PLANT,) or r["site"].startswith("Site") for r in rows if r["side"] == "attacker")


def test_predict_is_a_distribution_with_evidence(model):
    p = model.predict(TEAM, MAP, "defender", target="setup")
    assert math.isclose(sum(c["p"] for c in p["classes"]), 1.0, abs_tol=0.01)
    top = p["classes"][0]
    assert top["k"] <= top["n"] == p["n"] and top["evidence_ids"]
    assert p["levels"][0]["level"].startswith("league") and p["naive_baseline"]["n"] > 0
    assert p["confidence"] == "high" and not p["thin"]


def test_planted_sentinel_setup_is_the_top_defense_call(model):
    # synthetic Opponent Alpha sets its trapwire at Site 2 in ~70% of defense rounds
    p = model.predict(TEAM, MAP, "defender", target="site")
    assert p["classes"][0]["label"] == "Site 2" and p["classes"][0]["pct"] >= 55


def test_thin_context_backs_off_and_says_so(model):
    p = model.predict(TEAM, MAP, "defender", econ="eco", prev="lost", target="site")
    assert p["n"] < 12 and p["thin"] and "Thin sample" in p["note"]
    # with no rows at the deepest level the prediction equals the last level that had data
    team_only = model.predict(TEAM, MAP, "defender", target="site")
    assert p["classes"][0]["label"] == team_only["classes"][0]["label"]


def test_league_and_scene(model):
    lg = model.league(TEAM, MAP, "defender", target="site")
    assert lg["league_n"] > 0 and lg["rows"] and "lift_pts" in lg["rows"][0]
    sc = model.scene(TEAM, MAP, "defender")
    assert sc["utility"] and sc["drawn_from"]["n"] >= 8 and sc["spawn"]
    assert all({"x", "y", "pct", "ability", "aim"} <= set(z) for z in sc["utility"])
    json.dumps(sc)  # must be serialisable for the API


def test_backtest_reports_model_and_naive(store):
    res = igl.backtest(store, [TEAM])
    e = res["teams"][0]["by_side"]["all"]
    assert e["n"] > 0 and 0 <= e["model_top1"] <= e["model_top3"] <= 100
    assert e["naive_top1"] is not None and "pooled" in res


# ---------------- tools (pure) ----------------
def test_tools_validate_and_cite(store):
    t = igl_agent.Tools(store, TEAM, MAP)
    assert t.sites == ["Site 1", "Site 2"]
    base = {"side": "defender", "economy": None, "previous_round": None, "other_team_early_utility": None}
    q = t.query_model({**base, "target": "site"})
    assert q["classes"] and "x" not in q["classes"][0]
    ex = t.get_examples({**base, "play": "Site 2", "limit": 3})
    assert ex["shown"] == 3 and all(r["play"] == "Site 2" for r in ex["rounds"])
    assert all("x" not in r and "y" not in r for r in ex["rounds"])
    assert set(t.cited) >= {r["id"] for r in ex["rounds"]}
    assert t.compare_to_league({**base, "target": "site"})["rows"]
    with pytest.raises(ValueError):
        t.run("query_model", {**base, "side": "both"})
    with pytest.raises(ValueError):
        t.run("query_model", {**base, "economy": "rich"})
    with pytest.raises(ValueError):
        t.run("drop_table", {})


def test_heuristic_scenario_parser():
    s = igl_agent.heuristic_scenario("They're on an eco after losing pistol, on attack. What do they do?", ["Site 1", "Site 2"])
    assert s["economy"] == "eco" and s["previous_round"] == "lost" and s["side"] == "attacker"
    s = igl_agent.heuristic_scenario("If we stack site 2, where does their Operator go on defense?", ["Site 1", "Site 2"])
    assert s["other_team_early_utility"] == "Site 2" and s["target"] == "operator" and s["side"] == "defender"
    s = igl_agent.heuristic_scenario("If we stack B?", ["Site 1", "Site 2"])
    assert s["other_team_early_utility"] is None  # letters are not mapped without verified callouts


def test_cost_formula():
    u = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    assert math.isclose(igl_agent.cost_usd("claude-opus-5-5", u), 4.0 + 2.0)
    assert math.isclose(igl_agent.cost_usd("claude-haiku-5-5", u), 0.10 + 0.05)


# ---------------- agent loop with a mocked client ----------------
def _usage(i=1000, o=200):
    return NS(input_tokens=i, output_tokens=o, cache_read_input_tokens=0, cache_creation_input_tokens=0)


def _text(t):
    return NS(type="text", text=t)


def _tool(i, name, inp):
    return NS(type="tool_use", id=i, name=name, input=inp)


class FakeClient:
    """Scripted Messages API: Haiku gets the scenario JSON, Opus gets the queued replies in order."""

    def __init__(self, replies, scenario=None):
        self.replies, self.scenario, self.calls = list(replies), scenario, []
        self.messages = self

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        if kw["model"] == igl_agent.CHEAP_MODEL:
            if self.scenario is None:
                raise RuntimeError("parser down")
            return NS(content=[_text(json.dumps(self.scenario))], usage=_usage(300, 40), stop_reason="end_turn")
        assert kw["model"] == igl_agent.REASON_MODEL and kw["thinking"] == {"type": "adaptive"}
        assert "tool_choice" not in kw  # forced tool choice is rejected on this model
        return self.replies.pop(0)


BASE = {"side": "defender", "economy": None, "previous_round": None, "other_team_early_utility": None}


def _good_replies():
    return [
        NS(stop_reason="tool_use", usage=_usage(), content=[
            _tool("t1", "query_model", {**BASE, "target": "site"}),
            _tool("t2", "get_examples", {**BASE, "play": "Site 2", "limit": 2})]),
        NS(stop_reason="end_turn", usage=_usage(1500, 300), content=[_text("CALL: Site 2 setup (PLACEHOLDER)")]),
    ]


def test_agent_answers_with_tools_logs_cost_and_caches(store, tmp_path):
    client = FakeClient(_good_replies(), scenario={**BASE, "target": "site"})
    r = igl_agent.ask(store, TEAM, MAP, "Where is their setup on defense?", client=client, cache_dir=tmp_path)
    assert r["engine"] == igl_agent.REASON_MODEL and r["turns"] == 2 and not r["cached"]
    assert [t["tool"] for t in r["trace"]] == ["query_model", "get_examples"]
    # tool results went back in ONE user message, as tool_result blocks
    last = client.calls[-1]["messages"][-1]
    assert last["role"] == "user" and {b["type"] for b in last["content"]} == {"tool_result"}
    assert r["examples"] and r["scene"]["site"]["classes"]
    assert r["cost_usd"] > 0
    log = (tmp_path / "costs.jsonl").read_text().splitlines()
    assert len(log) == 1 and json.loads(log[0])["turns"] == 2
    # same question again: served from cache, no API call, no cost
    n = len(client.calls)
    r2 = igl_agent.ask(store, TEAM, MAP, "Where is their setup on defense?", client=client, cache_dir=tmp_path)
    assert r2["cached"] and r2["cost_usd"] == 0 and len(client.calls) == n and r2["answer"] == r["answer"]


def test_agent_cites_round_ids_from_text(store, tmp_path):
    rid = igl.model_for(store).predict(TEAM, MAP, "defender", target="site")["classes"][0]["evidence_ids"][-1]
    client = FakeClient([NS(stop_reason="end_turn", usage=_usage(), content=[_text(f"CALL: Site 2 (e.g. {rid}, fake-m9-r99)")])],
                        scenario=BASE | {"target": None})
    r = igl_agent.ask(store, TEAM, MAP, "setup?", client=client, cache_dir=tmp_path)
    assert r["cited"] == [rid] and r["unknown_ids"] == ["fake-m9-r99"] and r["examples"][0]["id"] == rid


def test_agent_turn_cap(store, tmp_path):
    loop = [NS(stop_reason="tool_use", usage=_usage(), content=[_tool(f"t{i}", "query_model", {**BASE, "target": "site"})])
            for i in range(igl_agent.MAX_TURNS + 3)]
    client = FakeClient(loop, scenario=None)  # parser fails -> regex result stands
    r = igl_agent.ask(store, TEAM, MAP, "keep thinking", client=client, cache_dir=tmp_path)
    opus_calls = [c for c in client.calls if c["model"] == igl_agent.REASON_MODEL]
    assert len(opus_calls) == igl_agent.MAX_TURNS and r["turns"] == igl_agent.MAX_TURNS
    assert "parser fell back" in r["reason"] and "turn cap" in r["reason"]
    assert r["answer"].startswith("CALL:")  # deterministic answer survives a capped run


def test_agent_bad_tool_input_is_returned_as_error(store, tmp_path):
    client = FakeClient([
        NS(stop_reason="tool_use", usage=_usage(), content=[_tool("t1", "query_model", {**BASE, "side": "middle", "target": "site"})]),
        NS(stop_reason="end_turn", usage=_usage(), content=[_text("CALL: thin")]),
    ], scenario=BASE | {"target": None})
    r = igl_agent.ask(store, TEAM, MAP, "bad input", client=client, cache_dir=tmp_path)
    res = client.calls[-1]["messages"][-1]["content"][0]
    assert res["is_error"] and "side" in res["content"] and r["trace"][0]["error"]


def test_api_error_falls_back_to_model_answer(store, tmp_path):
    class Boom(FakeClient):
        def create(self, **kw):
            if kw["model"] == igl_agent.REASON_MODEL:
                raise ConnectionError("offline")
            return super().create(**kw)
    r = igl_agent.ask(store, TEAM, MAP, "setup?", client=Boom([], scenario=BASE | {"target": None}), cache_dir=tmp_path)
    assert r["engine"] == "deterministic" and "LLM unavailable" in r["reason"] and r["answer"].startswith("CALL:")
    assert not (tmp_path / "answers").exists()  # fallbacks are not cached


def test_chips_override_parsed_question(store, tmp_path):
    r = igl_agent.ask(store, TEAM, MAP, "what on attack?", {"side": "defender", "target": "operator"},
                      use_llm=False, cache_dir=tmp_path)
    assert r["scenario"]["side"] == "defender" and r["engine"] == "deterministic"
    with pytest.raises(ValueError):
        igl_agent.ask(store, TEAM, MAP, "", {"economy": "rich"}, use_llm=False, cache_dir=tmp_path)
    with pytest.raises(ValueError):
        igl_agent.ask(store, TEAM, "nowhere", "", use_llm=False, cache_dir=tmp_path)
