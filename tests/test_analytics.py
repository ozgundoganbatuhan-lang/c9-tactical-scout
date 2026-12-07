import math

from scout.analytics import Filters, confidence, operator, utility, wilson_low
from scout.synthetic import TRUTH


def test_wilson_penalises_small_samples():
    assert wilson_low(3, 4) < wilson_low(30, 40) < 0.75
    assert wilson_low(0, 0) == 0.0
    assert confidence(3, 4) == "low" and confidence(60, 80) == "high"


def test_recovers_planted_trapwire_zone(store):
    u = utility(store, Filters(team="t-alpha", maps=["proving-grounds"], side="defender", cls=["placeable"]))
    z = u["zones"][0]
    assert math.hypot(z["x"] - TRUTH["alpha_trap"][0], z["y"] - TRUTH["alpha_trap"][1]) < 300
    assert z["top_ability"] == "trapwire" and z["top_player"] == "Wire"
    assert abs(z["pct"] / 100 - TRUTH["alpha_trap_rate"]) < 0.15      # planted ~70%
    assert z["rounds_with"] <= z["rounds_total"] == u["sample"]["rounds"]
    assert z["timing"]["buy phase"] >= 0.9 * z["casts"]                 # traps are set before the barrier drops


def test_time_window_filter(store):
    base = Filters(team="t-alpha", maps=["proving-grounds"], cls=["smoke", "recon", "flash", "stall", "placeable"])
    all_ = utility(store, base)["casts"]
    base.t0, base.t1 = 0, 20
    early = utility(store, base)
    assert 0 < early["casts"] < all_
    assert all(0 <= p["t"] <= 20 for p in early["points"])


def test_operator_profiler_recovers_spot_and_timing(store):
    op = operator(store, Filters(team="t-alpha", maps=["proving-grounds"]))
    d = op["rate"]["defender"]
    assert 0.55 < d["op"] / d["rounds"] < 0.85                          # planted 75% outside pistol rounds
    assert op["holders"][0]["player"] == "Hawk"
    z = op["zones"][0]
    assert math.hypot(z["x"] - TRUTH["alpha_op_spot"][0], z["y"] - TRUTH["alpha_op_spot"][1]) < 400
    tot = sum(z["timing"].values())
    assert z["timing"]["0-20s"] / tot > 0.6                             # planted 80% early


def test_filters_by_player_and_side(store):
    u = utility(store, Filters(team="t-alpha", maps=["proving-grounds"], side="attacker", player="a4",
                               cls=["placeable"]))
    assert all(p["player"] == "Wire" and p["side"] == "attacker" for p in u["points"])


def test_team_display_names_drop_a_feed_duplicate_suffix_only_when_unambiguous():
    from scout.store import clean_team_names
    assert clean_team_names({"1": "MIBR (1)", "2": "G2"}) == {"1": "MIBR", "2": "G2"}
    # Two ids would collide without the suffix: keep it.
    assert clean_team_names({"1": "MIBR (1)", "2": "MIBR"}) == {"1": "MIBR (1)", "2": "MIBR"}


def test_operator_detail_pluralises_counts():
    from scout.insights import plural
    assert plural(1, "time") == "1 time"
    assert plural(2, "time") == "2 times"
    assert plural(0, "Op pick-up") == "0 Op pick-ups"
