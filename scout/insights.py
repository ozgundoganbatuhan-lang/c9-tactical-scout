"""Turn analytics into coach-ready insight cards with evidence and anti-strat suggestions.

Everything here is deterministic: same data, same cards. The optional LLM brief
only rewrites these cards into prose; it never invents numbers.

Ranking: a card is worth a coach's time when it shows something THIS team does that
other teams do not. Each utility zone is compared with a league baseline (how often
other teams put the same utility in the same zone on the same map and side). Cards
are ranked by the gap between the team's conservative rate (90% Wilson lower bound)
and that baseline. Patterns every team shows (a buy-phase Viper wall cast from spawn
in ~100% of rounds) are "structural": they are removed from the cards and listed
under `suppressed` so the coach can still see what was hidden and why.
"""
from __future__ import annotations

import itertools
import math
import random

from .analytics import (SMALL_N, Filters, ci_pct, counter_kit, league_baseline, league_op_rate, operator, utility,
                        wilson_low)
from .store import Store
from .taxonomy import COUNTER_VERB, pretty

SIDE_LABEL = {"attacker": "attack", "defender": "defense"}
CLASS_NOUN = {"placeable": "sentinel setups", "recon": "recon", "smoke": "smokes", "stall": "area-denial utility",
              "flash": "flashes"}
MIN_ROUNDS = 6
# A pattern is structural when the league does it almost as often as this team.
STRUCTURAL_BASELINE_PCT = 60
STRUCTURAL_MAX_LIFT = 10
# Below this gap (percentage points) a zone is simply what the league does: not worth a card.
MIN_LIFT = 5


# "Is it still true?": the latest third of the maps (at least 2) against the maps before them.
TREND_P = 0.10           # two-sided, the same 90% level as the cards' Wilson intervals
TREND_MIN_MAPS = 5       # with 4 maps no split can reach p <= 0.10 (2 of 6 splits tie the real one)
TREND_MAX_SPLITS = 5000  # exact test up to this many splits, else a fixed-seed sample of them


def plural(n: int, word: str) -> str:
    """'1 time', '2 times', '0 Op pick-ups'."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _split_pvalue(maps: list, r: int) -> float:
    """Map-level permutation test: how often does a random choice of r "recent" maps differ from
    the rest at least as much as the real latest r maps? Rounds inside a map are not independent
    (same opponent, same plan), so maps, not rounds, are what gets shuffled."""
    k_all, n_all = sum(k for k, _ in maps), sum(n for _, n in maps)

    def gap(idx):
        kr = sum(maps[i][0] for i in idx)
        nr = sum(maps[i][1] for i in idx)
        return abs(kr / nr - (k_all - kr) / (n_all - nr))

    observed = gap(range(len(maps) - r, len(maps)))
    total = math.comb(len(maps), r)
    if total <= TREND_MAX_SPLITS:
        splits = itertools.combinations(range(len(maps)), r)
    else:
        rng = random.Random(len(maps) * 1000 + r)
        splits = (rng.sample(range(len(maps)), r) for _ in range(TREND_MAX_SPLITS))
    hits = count = 0
    for idx in splits:
        count += 1
        hits += gap(idx) >= observed - 1e-12
    return hits / count


def trend(by_game: list, unit: str = "rounds") -> dict:
    """Compare the latest maps with the earlier ones for one card.

    `by_game` is [[k, n], ...] per map, oldest first (k = rounds showing the pattern, n = rounds).
    Returns status "holding" | "fading" | "rising" | "thin" (a side has fewer than SMALL_N rounds)
    | "short" (fewer than TREND_MIN_MAPS maps), with both counts, the p-value and a sentence a coach
    can read. "holding" means no significant change at 90%, not proof that nothing changed.
    """
    maps = [(k, n) for k, n in by_game if n]
    out = {"maps": len(maps)}
    if len(maps) < TREND_MIN_MAPS:
        return {**out, "status": "short",
                "text": f"Trend: only {len(maps)} map{'s' if len(maps) != 1 else ''}, too few to compare recent with earlier."}
    r = max(2, -(-len(maps) // 3))
    recent, earlier = maps[-r:], maps[:-r]
    kr, nr = sum(k for k, _ in recent), sum(n for _, n in recent)
    ke, ne = sum(k for k, _ in earlier), sum(n for _, n in earlier)
    out.update({"recent": {"maps": len(recent), "k": kr, "n": nr}, "earlier": {"maps": len(earlier), "k": ke, "n": ne}})
    before = rate_text(ke, ne, "").replace("  ", " ").strip()
    span = f"last {len(recent)} maps {rate_text(kr, nr, unit)}, the {len(earlier)} before {before}"
    if nr < SMALL_N or ne < SMALL_N:
        return {**out, "status": "thin", "p": None, "text": f"Trend: {span}; too few rounds to tell whether it changed."}
    p = _split_pvalue(maps, r)
    out["p"] = round(p, 3)
    if p > TREND_P:
        return {**out, "status": "holding", "text": f"Still holding: {span} (no significant change, p={p:.2f})."}
    if kr / nr < ke / ne:
        return {**out, "status": "fading", "text": f"Less often lately: {span} (p={p:.2f}). Check their latest VOD before planning around it."}
    return {**out, "status": "rising", "text": f"More often lately: {span} (p={p:.2f}). Possibly a newer habit."}


def _fmt_t(bucket_counts: dict) -> tuple[str, int, int]:
    total = sum(bucket_counts.values())
    if not total:
        return "", 0, 0
    name, n = max(bucket_counts.items(), key=lambda kv: kv[1])
    return name, n, total


def zone_name(z: dict) -> str:
    """Zone code with its readable location: "Pd1 (Site 2, back)"."""
    return f"{z['label']} ({z['where']})" if z.get("where") else z["label"]


def rate_text(k: int, n: int, unit: str) -> str:
    """"43/77 defense rounds (56%)", or counts only when the sample is small."""
    if n < SMALL_N:
        return f"{k}/{n} {unit}"
    return f"{k}/{n} {unit} ({100 * k / n:.0f}%)"


def is_structural(pct: float, baseline: dict | None) -> bool:
    """True when the league shows the same pattern, so the card would tell the coach nothing new."""
    if not baseline:
        return False
    lift = pct - baseline["pct"]
    return (baseline["pct"] >= STRUCTURAL_BASELINE_PCT and lift < STRUCTURAL_MAX_LIFT) or lift < MIN_LIFT


def deviation_score(k: int, n: int, baseline: dict | None, bonus: float = 0.0) -> float:
    """Conservative team rate minus league rate. Without a baseline, fall back to half the Wilson bound."""
    lo = wilson_low(k, n)
    if baseline is None:
        return 0.5 * lo + bonus
    return max(0.0, lo - baseline["pct"] / 100) + 0.05 * lo + bonus


def _baseline_text(pct: float, baseline: dict | None) -> str:
    if baseline is None:
        return " No league baseline for this zone (too few comparable rounds)."
    lift = pct - baseline["pct"]
    return (f" League baseline in this zone: {baseline['k']}/{baseline['n']} rounds ({baseline['pct']:.0f}%, "
            f"{baseline['scope']}), so this is {lift:+.0f} points vs the league.")


def build(store: Store, team: str, map_name: str, our_team: str | None, mode: str = "opponent",
          event: str | None = None, last_n: int | None = None) -> dict:
    tname = store.team_names.get(team, team)
    our_name = store.team_names.get(our_team, our_team) if our_team else None
    cards, suppressed = [], []
    for side in ("defender", "attacker"):
        for cls in ("placeable", "recon", "smoke", "flash", "stall"):
            f = Filters(team=team, maps=[map_name], side=side, cls=[cls], event=event, last_n=last_n)
            u = utility(store, f, max_points=0)
            for z in u["zones"][:2]:
                if z["rounds_with"] < MIN_ROUNDS or z["pct"] < 25:
                    continue
                k, n = z["rounds_with"], z["rounds_total"]
                base = league_baseline(store, team, map_name, side, z["x"], z["y"], cls,
                                       ability=z["top_ability"], agent=z["top_agent"])
                if is_structural(z["pct"], base):
                    suppressed.append({
                        "zone": z["label"], "where": z["where"], "side": side, "cls": cls,
                        "ability": pretty(z["top_ability"]), "k": k, "n": n, "pct": z["pct"], "baseline": base,
                        "reason": (f"{pretty(z['top_ability'])} at zone {zone_name(z)}: {k}/{n} "
                                   f"{SIDE_LABEL[side]} rounds ({z['pct']:.0f}%), but the league does the same in "
                                   f"{base['k']}/{base['n']} rounds ({base['pct']:.0f}%). Standard, not a tendency."),
                    })
                    continue
                tname_bucket, tn, tt = _fmt_t(z["timing"])
                verb = "places" if cls == "placeable" else "casts"
                prep = "at" if cls == "placeable" else "from"
                claim = (f"{tname} {verb} {CLASS_NOUN[cls]} {prep} zone {zone_name(z)} in "
                         f"{rate_text(k, n, SIDE_LABEL[side] + ' rounds')} on {pretty(map_name)}.")
                detail = (f"Mostly {pretty(z['top_ability'])} by {z['top_player']} ({pretty(z['top_agent'])}, "
                          f"{z['player_share']}% of those casts); {tn}/{tt} casts in this zone fall in the {tname_bucket} window"
                          + (f", median {z['median_t']:.0f}s." if z.get("median_t") is not None else ".")
                          + _baseline_text(z["pct"], base))
                card = {
                    "kind": "utility", "side": side, "cls": cls, "zone": z, "claim": claim, "detail": detail,
                    "evidence": {"k": k, "n": n, "pct": z["pct"], "ci": ci_pct(k, n), "unit": "rounds",
                                 "casts": z["casts"], "maps": u["sample"]["maps"], "series": u["sample"]["series"],
                                 "baseline": base,
                                 "lift": round(z["pct"] - base["pct"], 1) if base else None},
                    "confidence": z["confidence"], "small_sample": n < SMALL_N,
                    "score": deviation_score(k, n, base, 0.1 if cls == "placeable" else 0.0),
                }
                # Shown, not used for ranking: on real data the flag rate is close to what chance gives.
                card["trend"] = trend(z.get("by_game") or [], f"{SIDE_LABEL[side]} rounds")
                card["counter"] = _utility_counter(store, card, our_team, our_name, map_name, mode)
                cards.append(card)
    op = operator(store, Filters(team=team, maps=[map_name], event=event, last_n=last_n))
    cards += _operator_cards(store, op, team, tname, map_name, our_team, our_name, mode)
    cards.sort(key=lambda c: -c["score"])
    return {"team": team, "team_name": tname, "map": map_name, "mode": mode, "cards": cards[:12],
            "suppressed": suppressed,
            "ranking": "deviation from league baseline (90% Wilson lower bound minus league rate)",
            "operator": {k: op[k] for k in ("rate", "holders", "kill_timing", "stance", "shifts", "pickups",
                                             "opening_deaths")}}


def _kit_phrases(kit: list[dict]) -> list[str]:
    """["scan it with mitch (Sova Recon Bolt)", "break it with ..."], verb chosen by what the tool does."""
    return [f"{COUNTER_VERB[k['action']]} {k['player']} ({pretty(k['agent'])} {pretty(k['ability'])})" for k in kit]


def _utility_counter(store, card, our_team, our_name, map_name, mode) -> str:
    z, side = card["zone"], card["side"]
    win = max(card["zone"]["timing"].items(), key=lambda kv: kv[1])[0]
    share = rate_text(card["evidence"]["k"], card["evidence"]["n"], f"of our {SIDE_LABEL[side]} rounds")
    if mode == "self":
        return (f"Predictable: opponents can pre-aim or pre-fire zone {z['label']} in {share}. "
                f"Vary placement or timing (current peak window: {win}).")
    if card["cls"] == "placeable" and side == "defender":
        kit = counter_kit(store, our_team, map_name, "placeable") if our_team else []
        ph = _kit_phrases(kit)
        scan = [p for p, k in zip(ph, kit) if k["action"] == "reveal"]
        rest = [p for p, k in zip(ph, kit) if k["action"] != "reveal"]
        steps = ""
        if scan:
            steps = f" {scan[0][0].upper()}{scan[0][1:]} before committing"
            steps += f", then {'; or '.join(rest)}." if rest else "."
        elif rest:
            steps = f" {rest[0][0].upper()}{rest[0][1:]}" + (f"; or {'; or '.join(rest[1:])}" if rest[1:] else "") + "."
        else:
            steps = " Check it before committing."
        when = "set during the buy phase" if win == "buy phase" else f"usually placed in the {win} window"
        return (f"Expect their {pretty(z['top_ability'])} setup at zone {z['label']} ({when}).{steps} "
                f"Or fake toward it and hit the other site once the setup is spent.")
    if card["cls"] == "placeable":
        return (f"Zone {z['label']} is their flank watch ({pretty(z['top_ability'])}). Lurks through it will be spotted; "
                f"if you want a late flank, break the setup first or rotate through another lane.")
    if card["cls"] == "recon":
        return (f"Their info comes from zone {z['label']} in the {win} window: hold off-angles or "
                f"break line of sight there instead of standard positions.")
    if card["cls"] == "smoke":
        return (f"Smokes at zone {z['label']} mark their execute/retake lane. Pre-place stall or "
                f"save util to punish under the smoke in the {win} window.")
    if card["cls"] == "flash":
        return f"Flashes come from zone {z['label']} in the {win} window: turn or swing late off that timing."
    return f"Area denial is used at zone {z['label']}: avoid committing through it in the {win} window."


def op_zone_confidence(engagements: int) -> str:
    """Operator-zone confidence from the number of duels. Under SMALL_N it can never be "high"."""
    if engagements >= 15:
        return "high"
    return "medium" if engagements >= 8 else "low"


def _operator_cards(store, op, team, tname, map_name, our_team, our_name, mode) -> list[dict]:
    cards = []
    for side in ("defender", "attacker"):
        r = op["rate"][side]
        if r["rounds"] >= MIN_ROUNDS and r["op"] >= 3 and r["pct"] >= 15:
            holder = op["holders"][0] if op["holders"] else None
            base = league_op_rate(store, team, map_name, side)
            claim = (f"{tname} has an Operator in {rate_text(r['op'], r['rounds'], SIDE_LABEL[side] + ' rounds')} "
                     f"on {pretty(map_name)}.")
            detail = (f"Primary holder: {holder['player']} ({pretty(holder['agent'])}, {holder['share']}% of Op rounds). "
                      f"Holder changed {plural(op['shifts'], 'time')} between Op rounds; {plural(op['pickups'], 'Op pick-up')}."
                      if holder else "")
            if r["win_with"] is not None and r["win_without"] is not None:
                if min(r["op"], r["n_without"]) < SMALL_N:
                    detail += (f" Rounds won: {round(r['win_with'] * r['op'] / 100)}/{r['op']} with the Op vs "
                               f"{round(r['win_without'] * r['n_without'] / 100)}/{r['n_without']} without (small sample).")
                else:
                    detail += (f" Round win rate with Op {r['win_with']:.0f}% (n={r['op']}) vs without "
                               f"{r['win_without']:.0f}% (n={r['n_without']}).")
            if base:
                detail += (f" League Op rate on this map and side: {base['k']}/{base['n']} rounds "
                           f"({base['pct']:.0f}%), so this is {r['pct'] - base['pct']:+.0f} points vs the league.")
            often = "most" if r["pct"] >= 50 else "many"
            share = rate_text(r["op"], r["rounds"], f"{SIDE_LABEL[side]} rounds")
            if mode == "self":
                counter = (f"Self-check: an Op in {share} is easy to plan around"
                           + ("; our win rate is lower with it, so review those rounds." if (r["win_with"] or 0) < (r["win_without"] or 0) else "."))
            else:
                counter = (f"Plan for an Op on {often} {SIDE_LABEL[side]} rounds: smoke or flash its lane before first contact "
                           "and punish with utility rather than dry peeks.")
            tr = trend(op.get("by_game", {}).get(side) or [], f"{SIDE_LABEL[side]} rounds")
            cards.append({"kind": "op_rate", "side": side, "claim": claim, "detail": detail, "trend": tr,
                          "evidence": {"k": r["op"], "n": r["rounds"], "pct": r["pct"], "ci": ci_pct(r["op"], r["rounds"]),
                                       "unit": "rounds", "baseline": base,
                                       "lift": round(r["pct"] - base["pct"], 1) if base else None},
                          "confidence": r["confidence"], "small_sample": r["rounds"] < SMALL_N,
                          "score": (0.15 + deviation_score(r["op"], r["rounds"], base) * 0.9),
                          "counter": counter})
    for z in op["zones"][:3]:
        if z["engagements"] < 5:
            continue
        tb_name, tn, tt = _fmt_t(z["timing"])
        early = z["timing"].get("0-20s", 0)
        mid = z["timing"].get("20-40s", 0)
        late = z["timing"].get("40s+", 0)
        small = tt < SMALL_N
        # Small samples are reported as counts ("4/8 duels"), never as percentages.
        sh = (lambda n: f"{n}/{tt} duels") if small else (lambda n: f"{round(100 * n / tt)}% ({n}/{tt})")
        stance = f"{z['stance']} " if z.get("stance") else ""
        claim = (f"{z['top_player']} takes Operator duels from {stance}zone {zone_name(z)}: "
                 f"{sh(early)} at 0-20s, {sh(mid)} at 20-40s and {sh(late)} after 40s."
                 + (f" Small sample (n={tt})." if small else ""))
        sides = ", ".join(f"{n} on {SIDE_LABEL.get(sd, sd)}" for sd, n in z["sides"].items())
        detail = (f"{z['engagements']} Op engagements in this zone ({z['kills']} kills, {z['first_kills']} opening kills; "
                  f"{sides}); {z['player_share']}% by {z['top_player']}.")
        kit = counter_kit(store, our_team, map_name, "operator") if our_team and mode != "self" else []
        ph = _kit_phrases(kit)[:2]
        if mode == "self":
            counter = f"Our Op at zone {z['label']} is a readable habit ({tb_name} peak). Rotate angles between halves."
        elif early >= max(mid, late):
            first = (f"{ph[0][0].upper()}{ph[0][1:]}" + (f", or {ph[1]}," if ph[1:] else "") + " first"
                     if ph else "Blind or smoke it first")
            counter = (f"Do not dry-peek zone {z['label']} in the first 20s. {first}, "
                       f"or delay contact: {sh(mid)} come at 20-40s.")
        elif late >= mid:
            counter = (f"The Op sits on zone {z['label']} for retakes/post-plant ({sh(late)} after 40s). "
                       "Plan post-plant positions that do not expose that line, or check it with utility before the spike goes down.")
        else:
            counter = (f"The Op takes zone {z['label']} duels mid-round ({sh(mid)} at 20-40s): take early space there "
                       "before it sets up, or force it to rotate with a fake.")
        conf = op_zone_confidence(z["engagements"])
        cards.append({"kind": "op_zone", "side": "defender" if z["sides"].get("defender", 0) >= z["sides"].get("attacker", 0) else "attacker",
                      "zone": z, "claim": claim, "detail": detail,
                      "evidence": {"k": tn, "n": tt, "pct": round(100 * tn / tt) if tt else 0, "ci": ci_pct(tn, tt),
                                   "unit": "duels", "window": tb_name,
                                   "engagements": z["engagements"], "kills": z["kills"]},
                      "confidence": conf, "small_sample": small,
                      "score": (0.2 + min(0.3, z["engagements"] / 60)) * (0.8 if small else 1.0), "counter": counter})
    return cards
