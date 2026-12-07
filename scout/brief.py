"""Pre-match coach brief.

The deterministic engine always writes a brief from the insight cards. If an
Anthropic API key is available, Claude Haiku rewrites the same cards into a
tighter one-page brief. Only aggregate card text and evidence counts are sent:
never raw events, positions or files from the GRID data.
"""
from __future__ import annotations

import json

from . import config

SYSTEM = (
    "You are an assistant coach for a professional VALORANT team. You turn scouting cards into a one-page "
    "pre-match brief for coaches and players. Use ONLY facts and numbers present in the cards; never invent "
    "statistics, players or callouts. Keep zone labels (e.g. Pd1, O2) exactly as given, because the coach "
    "reads them off the heatmap. Percentages in Operator-zone cards are the share of duels in each round-time "
    "window, NOT win rates; never turn them into kill or win counts. When a card gives counts instead of a "
    "percentage (e.g. 4/8 duels) the sample is small: repeat the counts exactly, never convert them to a "
    "percentage, and say it is a small sample. Cards are already ranked by how unusual the pattern is against "
    "the league baseline; keep that order. A Recon Bolt or Haunt scans a setup, it does not destroy it. Each point must cite its evidence as (k/n rounds) or (n engagements). "
    "Write plain text with these sections: THREATS (3 bullets), GAME PLAN (3 bullets: what we do about each "
    "threat), WATCH-OUTS (1-2 bullets on low-confidence or small-sample patterns). Under 220 words."
)


def deterministic(payload: dict) -> str:
    cards = payload.get("cards", [])
    team, map_name, mode = payload.get("team_name"), payload.get("map"), payload.get("mode")
    head = (f"SELF-SCOUT: {team} on {map_name}" if mode == "self" else f"PRE-MATCH BRIEF: vs {team} on {map_name}")
    strong = [c for c in cards if c.get("confidence") in ("high", "medium")][:3]
    weak = [c for c in cards if c.get("confidence") == "low"][:2]
    lines = [head, "", "THREATS" if mode != "self" else "PREDICTABLE HABITS"]
    lines += [f"- {c['claim']}" for c in strong] or ["- No pattern passed the evidence threshold."]
    lines += ["", "GAME PLAN"]
    lines += [f"- {c['counter']}" for c in strong]
    if weak:
        lines += ["", "WATCH-OUTS (small samples)"]
        lines += [f"- {c['claim']} Confidence: low." for c in weak]
    moved = [c for c in strong if (c.get("trend") or {}).get("status") in ("fading", "rising")]
    if moved:
        lines += ["", "CHANGED LATELY (check the latest VOD)"]
        lines += [f"- {c['claim'].split(' in ')[0]}: {c['trend']['text']}" for c in moved]
    small = [c for c in strong if c.get("small_sample")]
    if small:
        lines += ["", "SMALL SAMPLES IN THIS BRIEF"]
        lines += [f"- {c['claim'].split(':')[0]}: n={c['evidence']['n']}, shown as counts; marked {c['confidence']} confidence."
                  for c in small]
    return "\n".join(lines)


def _compact(payload: dict) -> dict:
    keep = ("kind", "side", "claim", "detail", "counter", "confidence", "small_sample")
    ev_keep = ("k", "n", "pct", "ci", "unit", "lift", "engagements")

    def card(c):
        out = {k: c.get(k) for k in keep}
        out["evidence"] = {k: v for k, v in (c.get("evidence") or {}).items() if k in ev_keep}
        if (c.get("trend") or {}).get("text"):
            out["trend"] = c["trend"]["text"]
        return out
    return {"team": payload.get("team_name"), "map": payload.get("map"), "mode": payload.get("mode"),
            "cards": [card(c) for c in payload.get("cards", [])[:10]]}


def generate(payload: dict, use_llm: bool = True, timeout: float = 25.0) -> dict:
    fallback = deterministic(payload)
    key = config.anthropic_key() if use_llm else None
    if not key:
        return {"text": fallback, "engine": "deterministic", "reason": "no API key" if use_llm else "disabled"}
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=1)
        msg = client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=4000,
            output_config={"effort": "low"},
            system=SYSTEM,
            messages=[{"role": "user", "content": "Scouting cards (JSON):\n" + json.dumps(_compact(payload))}],
        )
        if msg.stop_reason in ("refusal", "max_tokens"):
            return {"text": fallback, "engine": "deterministic", "reason": f"model stop: {msg.stop_reason}"}
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if not text:
            return {"text": fallback, "engine": "deterministic", "reason": "empty model reply"}
        return {"text": text, "engine": config.ANTHROPIC_MODEL}
    except Exception as exc:  # network, auth, rate limit: the brief must still be produced
        return {"text": fallback, "engine": "deterministic", "reason": f"LLM unavailable ({type(exc).__name__})"}
