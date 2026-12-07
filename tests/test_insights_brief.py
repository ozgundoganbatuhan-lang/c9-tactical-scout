from scout import brief, config, insights


def test_cards_carry_evidence_and_counter(store):
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    assert r["cards"]
    for c in r["cards"]:
        assert c["evidence"]["n"] > 0 and c["counter"] and c["confidence"] in ("high", "medium", "low")
    kinds = {c["kind"] for c in r["cards"]}
    assert {"utility", "op_zone", "op_rate"} <= kinds
    trap = next(c for c in r["cards"] if c["kind"] == "utility" and c["cls"] == "placeable" and c["side"] == "defender")
    assert "Trapwire" in trap["detail"] and "/96 defense rounds" in trap["claim"]


def test_counter_names_our_players_with_tools(store):
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    trap = next(c for c in r["cards"] if c["kind"] == "utility" and c["cls"] == "placeable" and c["side"] == "defender")
    assert "Vale" in trap["counter"] or "Ash" in trap["counter"]   # our Sova / KAY-O bring clearing tools


def test_self_scout_flags_predictability(store):
    r = insights.build(store, "t-c9", "proving-grounds", "t-c9", mode="self")
    assert any("Predictable" in c["counter"] or "Self-check" in c["counter"] or "habit" in c["counter"]
               for c in r["cards"])


def test_brief_falls_back_without_key(store, monkeypatch):
    monkeypatch.setattr(config, "anthropic_key", lambda: None)
    payload = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    out = brief.generate(payload)
    assert out["engine"] == "deterministic" and "THREATS" in out["text"]


def test_brief_falls_back_when_llm_errors(store, monkeypatch):
    import anthropic

    monkeypatch.setattr(config, "anthropic_key", lambda: "sk-test-invalid")

    class Boom:
        def __init__(self, *a, **k):
            raise anthropic.APIConnectionError(request=None)

    monkeypatch.setattr(anthropic, "Anthropic", Boom)
    out = brief.generate(insights.build(store, "t-alpha", "proving-grounds", "t-c9"))
    assert out["engine"] == "deterministic" and "LLM unavailable" in out["reason"]


def test_llm_receives_only_aggregate_cards(store):
    payload = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    compact = brief._compact(payload)
    text = str(compact)
    assert "abilities" not in compact and "x" not in compact
    assert len(text) < 20000


# ---------- ranking: deviation from the league baseline ----------

def test_structural_smoke_is_suppressed_not_ranked(store):
    """Every synthetic team walls from spawn in ~97% of rounds. That is league-standard, so no card."""
    from scout.analytics import Filters, utility

    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    u = utility(store, Filters(team="t-alpha", maps=["proving-grounds"], side="defender", cls=["smoke"]))
    wall = u["zones"][0]
    assert wall["pct"] >= 90 and wall["top_ability"] == "toxic-screen"      # the raw pattern really is ~100%
    assert not any(c["kind"] == "utility" and c["cls"] == "smoke" and c["zone"]["label"] == wall["label"]
                   and c["side"] == "defender" for c in r["cards"])
    hidden = [s for s in r["suppressed"] if s["cls"] == "smoke" and s["side"] == "defender"]
    assert hidden and hidden[0]["baseline"]["pct"] >= 90 and "league" in hidden[0]["reason"]


def test_cards_ranked_by_deviation_from_league(store):
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    scores = [c["score"] for c in r["cards"]]
    assert scores == sorted(scores, reverse=True)
    top = r["cards"][0]
    # the planted, team-specific trapwire (70% vs a league that rarely traps there) is the top card
    assert top["kind"] == "utility" and top["cls"] == "placeable" and "Trapwire" in top["detail"]
    ev = top["evidence"]
    assert ev["baseline"] and ev["lift"] > 30 and "vs the league" in top["detail"]
    for c in r["cards"]:
        if c["kind"] == "utility" and c["evidence"]["baseline"]:
            assert c["evidence"]["lift"] >= insights.MIN_LIFT


def test_structural_rule_and_score():
    base = {"k": 96, "n": 100, "pct": 96.0, "scope": "other teams"}
    assert insights.is_structural(99.0, base)                       # 99% vs 96%: everyone does it
    assert not insights.is_structural(56.0, {"k": 27, "n": 100, "pct": 27.0, "scope": "x"})
    assert not insights.is_structural(99.0, None)                   # no baseline: never silently hidden
    unusual = insights.deviation_score(43, 77, {"k": 27, "n": 100, "pct": 27.0})
    standard = insights.deviation_score(76, 77, base)
    assert unusual > standard


def test_wilson_interval_on_every_card(store):
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    for c in r["cards"]:
        lo, hi = c["evidence"]["ci"]
        assert 0 <= lo <= c["evidence"]["pct"] + 1 and c["evidence"]["pct"] - 1 <= hi <= 100


# ---------- counter tools: a scan is not a clear ----------

def test_counter_tools_separate_reveal_from_destroy():
    from scout.taxonomy import COUNTER_TOOLS, COUNTER_VERB

    p = COUNTER_TOOLS["placeable"]
    assert "recon-bolt" in p["reveal"] and "recon-bolt" not in p["destroy"]
    assert "shock-bolt" in p["destroy"] and not set(p["reveal"]) & set(p["destroy"])
    assert COUNTER_VERB["reveal"].startswith("scan") and COUNTER_VERB["destroy"].startswith("break")


def test_counter_plan_scans_with_recon_bolt(store):
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    trap = next(c for c in r["cards"] if c["kind"] == "utility" and c["cls"] == "placeable" and c["side"] == "defender")
    text = trap["counter"]
    assert "Scan it with Vale (Sova Recon Bolt) before committing" in text
    assert "Recon Bolt" not in text.split("then")[-1] if "then" in text else True
    assert "clear it" not in text.lower() and "Clear it" not in text
    for c in r["cards"]:
        assert "clear" not in c["counter"].lower()


# ---------- small samples: counts, not percentages ----------

def test_small_sample_shows_counts_and_caps_confidence():
    assert insights.rate_text(4, 8, "duels") == "4/8 duels"
    assert insights.rate_text(43, 77, "defense rounds") == "43/77 defense rounds (56%)"
    assert insights.op_zone_confidence(8) == "medium" and insights.op_zone_confidence(7) == "low"
    assert insights.op_zone_confidence(11) != "high"


def test_small_operator_zone_card_uses_counts(store, monkeypatch):
    """Cut the sample to the last map so the Operator zone has fewer than 12 duels."""
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9", last_n=1)
    small = [c for c in r["cards"] if c["kind"] == "op_zone" and c["evidence"]["n"] < 12]
    assert small, "expected a small-sample Operator zone with last_n=1"
    for c in small:
        assert c["small_sample"] and c["confidence"] in ("medium", "low")
        assert "%" not in c["claim"] and f"/{c['evidence']['n']} duels" in c["claim"]
        assert "Small sample" in c["claim"] and "%" not in c["counter"]


def test_zone_codes_carry_a_readable_name(store):
    r = insights.build(store, "t-alpha", "proving-grounds", "t-c9")
    trap = next(c for c in r["cards"] if c["kind"] == "utility" and c["cls"] == "placeable" and c["side"] == "defender")
    label, where = trap["zone"]["label"], trap["zone"]["where"]
    assert where.startswith("Site ") and f"zone {label} ({where})" in trap["claim"]
