""""Is it still true?": the trend check on every round-rate card (latest third of maps vs the rest)."""
from scout import brief, insights
from scout.analytics import Filters, operator, utility
from scout.insights import trend
from scout.store import Store
from scout.synthetic import TRUTH


def test_trend_needs_enough_maps_and_rounds():
    assert trend([[5, 12]] * 4)["status"] == "short"
    t = trend([[1, 2]] * 6)
    assert t["status"] == "thin" and t["p"] is None and "too few rounds" in t["text"]


def test_trend_flags_a_clear_change_in_both_directions():
    before, after = [[10, 12]] * 4, [[1, 12]] * 2
    down = trend(before + after)
    assert down["status"] == "fading" and down["recent"] == {"maps": 2, "k": 2, "n": 24}
    assert down["earlier"] == {"maps": 4, "k": 40, "n": 48}
    assert down["p"] <= 0.10 and down["text"].startswith("Less often lately: last 2 maps 2/24")
    up = trend([[1, 12]] * 4 + [[10, 12]] * 2)
    assert up["status"] == "rising" and up["text"].startswith("More often lately")


def test_trend_is_a_map_level_permutation_test():
    # The real split is the most extreme of C(6,2) = 15 possible "recent" pairs: p = 1/15.
    assert trend([[10, 12]] * 4 + [[1, 12]] * 2)["p"] == round(1 / 15, 3)
    # A stable pattern with ordinary noise is not flagged.
    t = trend([[8, 12], [9, 12], [7, 12], [8, 12], [9, 12], [8, 12]])
    assert t["status"] == "holding" and t["p"] > 0.10 and "no significant change" in t["text"]


def test_per_map_counts_add_up_to_the_card_evidence(store):
    u = utility(store, Filters(team="t-alpha", maps=["proving-grounds"], side="defender", cls=["placeable"]), max_points=0)
    for z in u["zones"]:
        assert sum(k for k, _ in z["by_game"]) == z["rounds_with"]
        assert sum(n for _, n in z["by_game"]) == z["rounds_total"] == u["sample"]["rounds"]
    op = operator(store, Filters(team="t-alpha", maps=["proving-grounds"]))
    for side in ("defender", "attacker"):
        assert sum(k for k, _ in op["by_game"][side]) == op["rate"][side]["op"]
        assert sum(n for _, n in op["by_game"][side]) == op["rate"][side]["rounds"]


def test_planted_stationary_tendencies_hold(store):
    cards = insights.build(store, "t-alpha", "proving-grounds", "t-c9")["cards"]
    top = cards[0]
    assert top["cls"] == "placeable" and top["trend"]["status"] == "holding"
    assert top["trend"]["recent"]["k"] + top["trend"]["earlier"]["k"] == top["evidence"]["k"]
    assert all(c["trend"]["status"] == "holding" for c in cards if c.get("trend"))


def test_a_setup_dropped_in_the_latest_maps_is_flagged(demo_cache):
    s = Store(demo_cache)  # own instance: the change below must not leak into other tests
    latest = s.games_for("t-alpha", ["proving-grounds"])[-3:]
    wire = {pid for pid, p in latest[0]["players"].items() if p.get("name") == "Wire"}
    for g in latest:
        g["abilities"] = [a for a in g["abilities"] if not (a[2] in wire and a[3] == "trapwire")]
    payload = insights.build(s, "t-alpha", "proving-grounds", "t-c9")
    trap = next(c for c in payload["cards"] if c["kind"] == "utility" and c["cls"] == "placeable"
                and abs(c["zone"]["x"] - TRUTH["alpha_trap"][0]) < 700)
    assert trap["trend"]["status"] == "fading"
    recent = trap["trend"]["recent"]
    assert recent["maps"] == 3 and recent["n"] == 36 and recent["k"] <= 3  # only other placeables are left
    text = brief.deterministic(payload)
    assert "CHANGED LATELY" in text and "Less often lately: last 3 maps" in text
