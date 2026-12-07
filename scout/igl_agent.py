"""Opponent IGL simulator: a Claude agent on top of the data model in `igl.py`.

Flow for one coach question:

1. Scenario. The chips the coach clicked (side, economy, previous round, "we stack Site N")
   win. Anything left open is read from the question: by Claude Haiku (`claude-haiku-5-5`,
   one cheap structured-output call) when a key is available, else by a small regex parser.
2. Map scene. `IGLModel.scene()` is deterministic and always returned, so the war room
   animates the predicted setup with or without a key.
3. Answer. With a key, Claude Opus (`claude-opus-5-5`) answers through three tools:
   `query_model`, `get_examples` and `compare_to_league`. It must cite the probability, k/n
   and round ids for every claim, and say when a sample is thin. At most MAX_TURNS model
   turns per question; every call's token usage and dollar cost go to
   `.cache/igl_agent/costs.jsonl`. Without a key (or on any API error) a deterministic answer
   is written from the same model output.

Answers are cached on disk by (question, team, map, scenario, data fingerprint), so a repeated
question costs nothing and tests never call the API.

What Claude sees: the coach question, model outputs (probabilities, counts, levels) and
coordinate-free round summaries (date, opponent name, round number, score, side, economy,
play, result). Never positions, raw events or files.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from . import config
from .igl import ECONS, PREVS, SPREAD, TARGETS, describe_round, model_for
from .store import Store
from .taxonomy import pretty

REASON_MODEL = "claude-opus-5-5"
CHEAP_MODEL = "claude-haiku-5-5"
MAX_TURNS = 10            # model turns per question (each turn may call several tools)
# USD per million tokens: input, output, cache read, cache write (5 min)
PRICES = {REASON_MODEL: (4.00, 20.00, 0.20, 5.00), CHEAP_MODEL: (0.10, 0.50, 0.01, 0.125)}
AGENT_DIR = config.CACHE_DIR / "igl_agent"
ROUND_ID = re.compile(r"\b[\w.]+-m\d+-r\d+\b")


# ---------------------------------------------------------------- cost accounting
def cost_usd(model: str, usage) -> float:
    p = PRICES.get(model, PRICES[REASON_MODEL])
    g = (lambda k: getattr(usage, k, None) or 0) if not isinstance(usage, dict) else (lambda k: usage.get(k) or 0)
    return (g("input_tokens") * p[0] + g("output_tokens") * p[1] + g("cache_read_input_tokens") * p[2]
            + g("cache_creation_input_tokens") * p[3]) / 1e6


def _usage_dict(usage) -> dict:
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {k: (getattr(usage, k, None) or 0) for k in keys}


def log_cost(entry: dict, log_dir: Path | None = None) -> None:
    d = log_dir or AGENT_DIR
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "costs.jsonl", "a") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}) + "\n")


def total_cost(log_dir: Path | None = None) -> dict:
    f = (log_dir or AGENT_DIR) / "costs.jsonl"
    rows = [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []
    return {"questions": len(rows), "usd": round(sum(r.get("usd", 0) for r in rows), 4)}


# ---------------------------------------------------------------- tools (pure)
class Tools:
    """The three tools the agent may call. Team and map are fixed by the session, not by the model."""

    def __init__(self, store: Store, team: str, map_name: str):
        self.store, self.team, self.map = store, team, map_name
        self.model = model_for(store)
        self.sites = sorted({r["site"] for r in self.model.by_ms.get((map_name, "attacker"), [])
                             if r["site"].startswith(("Site", "A ", "B ", "C "))})
        self.cited: list[str] = []

    def _ctx(self, a: dict) -> dict:
        side = a.get("side")
        if side not in ("attacker", "defender"):
            raise ValueError("side must be 'attacker' or 'defender'")
        econ, prev, focus = a.get("economy") or None, a.get("previous_round") or None, a.get("other_team_early_utility") or None
        if econ and econ not in ECONS:
            raise ValueError(f"economy must be one of {ECONS}")
        if prev and prev not in PREVS:
            raise ValueError(f"previous_round must be one of {PREVS}")
        if focus and focus not in self.sites + [SPREAD]:
            raise ValueError(f"other_team_early_utility must be one of {self.sites + [SPREAD]}")
        return dict(team=self.team, map_name=self.map, side=side, econ=econ, prev=prev, opp_focus=focus)

    def query_model(self, a: dict) -> dict:
        target = a.get("target") or "setup"
        if target not in TARGETS:
            raise ValueError(f"target must be one of {TARGETS}")
        out = self.model.predict(target=target, **self._ctx(a))
        for c in out.get("classes", []):
            c.pop("x", None), c.pop("y", None)
            self.cited += c["evidence_ids"][-3:]
        return out

    def get_examples(self, a: dict) -> dict:
        ctx = self._ctx(a)
        rows = self.model.matched(**ctx)
        play = a.get("play")
        if play:
            rows = [r for r in rows if r["site"] == play or (play == "Operator" and r["op"])]
        limit = max(1, min(int(a.get("limit") or 6), 12))
        picked = rows[-limit:]
        self.cited += [r["id"] for r in picked]
        return {"matched": len(rows), "shown": len(picked), "rounds": [describe_round(self.store, r) for r in picked],
                "note": "Most recent first-to-last. Thin sample." if len(rows) < 12 else "Most recent rounds last."}

    def compare_to_league(self, a: dict) -> dict:
        ctx = self._ctx(a)
        ctx.pop("opp_focus")
        return self.model.league(target=a.get("target") or "site", **ctx)

    def run(self, name: str, args: dict) -> dict:
        fn = {"query_model": self.query_model, "get_examples": self.get_examples,
              "compare_to_league": self.compare_to_league}.get(name)
        if not fn:
            raise ValueError(f"unknown tool {name}")
        return fn(args or {})


def _opt(enum: list | None = None, kind: str = "string", **extra) -> dict:
    """Nullable field; JSON-schema enums must not mix with a type list, so use anyOf."""
    base = {"type": kind, **({"enum": list(enum)} if enum else {}), **extra}
    return {"anyOf": [base, {"type": "null"}]}


def tool_specs(sites: list[str]) -> list[dict]:
    ctx = {
        "side": {"type": "string", "enum": ["attacker", "defender"], "description": "Side the SCOUTED team plays."},
        "economy": {**_opt(ECONS), "description": "Scouted team's buy: pistol, eco (<7.5k team loadout), half-buy, full-buy (>=17.5k)."},
        "previous_round": {**_opt(PREVS), "description": "Did the scouted team win or lose the previous round ('first' = first round of a half)."},
        "other_team_early_utility": {**_opt(sites + [SPREAD]), "description": "Where the OTHER team (us) put most early utility (first 20 s). Use for 'if we stack X'."},
    }
    req = ["side", "economy", "previous_round", "other_team_early_utility"]
    return [
        {"name": "query_model",
         "description": "Bayesian back-off model: probability of each play for the scouted team in this round context. "
                        "Returns classes with p/pct, k/n at the most specific level, 90% interval, the back-off levels "
                        "with their sample sizes, the naive most-frequent baseline, and evidence round ids. "
                        "target: 'site' (attack: site hit or no plant; defense: sentinel setup site), 'operator' "
                        "(Op bought or not), 'setup' (defense site + Operator combined).",
         "input_schema": {"type": "object", "additionalProperties": False, "required": req + ["target"],
                          "properties": {**ctx, "target": {"type": "string", "enum": list(TARGETS)}}}},
        {"name": "get_examples",
         "description": "The actual past rounds that match a context (optionally only those where they made `play`, e.g. "
                        "'Site 1', 'no plant', 'Operator'). Use to cite rounds behind a claim.",
         "input_schema": {"type": "object", "additionalProperties": False, "required": req,
                          "properties": {**ctx, "play": _opt(),
                                         "limit": _opt(kind="integer", minimum=1, maximum=12)}}},
        {"name": "compare_to_league",
         "description": "Same context for every other team in the dataset on this map and side: is the scouted team's "
                        "habit unusual? Returns team pct vs league pct and the lift in points.",
         "input_schema": {"type": "object", "additionalProperties": False,
                          "required": ["side", "economy", "previous_round", "target"],
                          "properties": {k: ctx[k] for k in ("side", "economy", "previous_round")}
                          | {"target": {"type": "string", "enum": list(TARGETS)}}}},
    ]


SYSTEM = (
    "You are the opponent-IGL simulator in a VALORANT scouting tool used by a professional coach. You predict how "
    "the scouted team plays the next round and answer what-if questions. You only know what the tools return.\n"
    "Rules:\n"
    "- Call query_model before any prediction. Use get_examples to cite real rounds and compare_to_league when the "
    "coach asks whether something is unusual. Make independent tool calls in parallel.\n"
    "- Every claim carries its number and evidence: probability, k/n at the most specific level, and 1-3 round ids "
    "exactly as the tools return them (e.g. 2843-m1-r14).\n"
    "- When n at the most specific level is under 12, say 'thin sample (n=...)' and say which broader level the "
    "probability leans on. Never present a smoothed probability from n=0 as an observed habit.\n"
    "- Sites are numbered (Site 1, Site 2, ...) because the data has no site letters. If the coach says A/B/C, say "
    "the letter cannot be mapped and answer per numbered site.\n"
    "- Economy, previous round and 'other team's early utility' are only conditioning variables. Do not build an "
    "economy or round-order report.\n"
    "- Write for a coach between rounds: plain text, under 170 words. Start with one line 'CALL: <most likely play> "
    "(<pct>%, k/n)'. Then 2-4 short bullets with evidence. End with one 'COUNTER:' line for our team."
)


# ---------------------------------------------------------------- scenario parsing
def _site_from_text(q: str, sites: list[str]) -> str | None:
    m = re.search(r"\b(?:stack|stacking|stacked|heavy|load|flood|utility on|util on|smoke)\w*\s+(?:on\s+|the\s+)?(?:site\s*)?(\d|[abc])\b", q, re.I)
    if not m:
        return None
    tok = m.group(1).upper()
    cand = [s for s in sites if s.endswith(" " + tok) or s.startswith(tok + " ")]
    return cand[0] if cand else None


def heuristic_scenario(question: str, sites: list[str]) -> dict:
    q = question.lower()
    out = {"side": None, "economy": None, "previous_round": None, "other_team_early_utility": None, "target": None}
    if re.search(r"\b(defen[cs]e|defending|retake|hold|on d)\b", q):
        out["side"] = "defender"
    if re.search(r"\b(attack|attacking|execute|hit|plant|on t)\b", q):
        out["side"] = out["side"] or "attacker"
    if "pistol" in q and re.search(r"(after|lost|losing|won|winning)\s+(the\s+)?pistol", q):
        out["previous_round"] = "lost" if re.search(r"(lost|losing)\s+(the\s+)?pistol", q) else "won"
    elif "pistol" in q:
        out["economy"] = "pistol"
    if re.search(r"\b(eco|save|saving)\b", q):
        out["economy"] = "eco"
    elif re.search(r"\b(force|half[- ]?buy|bonus)\b", q):
        out["economy"] = "half-buy"
    elif re.search(r"\b(full[- ]?buy|full buy|gun round)\b", q):
        out["economy"] = "full-buy"
    if out["previous_round"] is None:
        if re.search(r"\b(after|lost|losing) (a |the )?(round|last)", q) or "after losing" in q:
            out["previous_round"] = "lost"
        elif re.search(r"\b(after|won|winning) (a |the )?(round|last)", q) or "after winning" in q:
            out["previous_round"] = "won"
    out["other_team_early_utility"] = _site_from_text(question, sites)
    if re.search(r"\b(op|operator|awp|sniper)\b", q):
        out["target"] = "operator"
    return out


SCENARIO_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["side", "economy", "previous_round", "other_team_early_utility", "target"],
    "properties": {
        "side": _opt(["attacker", "defender"]),
        "economy": _opt(ECONS),
        "previous_round": _opt(PREVS),
        "other_team_early_utility": _opt(),
        "target": _opt(TARGETS),
    },
}


def llm_scenario(client, question: str, sites: list[str]) -> tuple[dict, dict]:
    """Cheap step: Claude Haiku turns the question into the model's context variables."""
    prompt = (f"Coach question about the SCOUTED team (the opponent): {question!r}\n"
              f"Valid numbered sites on this map: {sites}. 'previous_round' is the scouted team's result in the round "
              "before ('lost' if they lost pistol). 'other_team_early_utility' = the site where WE (the coach's team) "
              "stack or put early utility, only if the coach says so and the site maps to a numbered site; null if "
              "it is a letter that cannot be mapped. Use null for anything not stated.")
    msg = client.messages.create(model=CHEAP_MODEL, max_tokens=800, output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCENARIO_SCHEMA}},
                                 messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    data = json.loads(text)
    if data.get("other_team_early_utility") not in sites + [SPREAD]:
        data["other_team_early_utility"] = None
    return data, {"model": CHEAP_MODEL, **_usage_dict(msg.usage), "usd": cost_usd(CHEAP_MODEL, msg.usage)}


def merge_scenario(chosen: dict, parsed: dict) -> dict:
    out = {k: (chosen.get(k) if chosen.get(k) not in (None, "") else parsed.get(k)) for k in
           ("side", "economy", "previous_round", "other_team_early_utility", "target")}
    out["side"] = out["side"] or "defender"
    out["target"] = out["target"] or "setup"
    return out


# ---------------------------------------------------------------- deterministic answer
def deterministic_answer(store: Store, scene: dict, scen: dict) -> str:
    side_word = "attack" if scen["side"] == "attacker" else "defense"
    s, o = scene["site"], scene["operator"]
    if not s["classes"]:
        return "No rounds for this map and side in the data."
    top = s["classes"][0]
    op = next((c for c in o["classes"] if c["label"] == "Operator"), None)
    drawn = scene["drawn_from"]
    who = ", ".join(f"{h['player']} {h['rounds']}" for h in scene["op_holders"])
    op_line = (f"Operator bought: {op['pct']}% ({op['k']}/{op['n']} matching rounds)" if op else "Operator: no data")
    lines = []
    if scen.get("target") == "operator":
        lines.append(f"CALL: {op_line} on {side_word}.")
        if scene["op_zones"]:
            z = scene["op_zones"][0]
            lines.append(f"- Most likely Op spot {z['label']} ({z['where']}): {z['duels']} duels in {z['rounds']} rounds, "
                         f"{z['early']} before 20 s (from '{drawn['level']}', n={drawn['n']}).")
        lines.append(f"- Site read: {top['label']} {top['pct']}% ({top['k']}/{top['n']}).")
    else:
        lines.append(f"CALL: {top['label']} ({top['pct']}%, {top['k']}/{top['n']} matching rounds) on {side_word}.")
        for c in s["classes"][1:3]:
            if c["pct"] >= 5:
                lines.append(f"- Next: {c['label']} {c['pct']}% ({c['k']}/{c['n']}).")
        lines.append(f"- {op_line}.")
        if scene["op_zones"]:
            z = scene["op_zones"][0]
            lines.append(f"- Op spot {z['label']} ({z['where']}): {z['duels']} duels in {z['rounds']} rounds.")
    if who:
        lines.append(f"- Op holders in the {drawn['n']} rounds drawn on the map ('{drawn['level']}'): {who}.")
    if s["thin"]:
        deep = next((lv for lv in reversed(s["levels"]) if lv["n"] >= 12), None)
        lines.append(f"- Thin sample (n={s['n']}): the numbers lean on '{deep['level']}' (n={deep['n']})." if deep
                     else f"- Thin sample (n={s['n']}).")
    ids = top["evidence_ids"][-3:]
    if ids:
        lines.append("- Rounds: " + ", ".join(ids))
    nb = s.get("naive_baseline")
    if nb:
        lines.append(f"- Their overall habit on this map/side: {nb['label']} {nb['k']}/{nb['n']}.")
    return "\n".join(lines)


# ---------------------------------------------------------------- agent loop
def _block_dict(b):
    return b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else b


def run_agent(client, tools: Tools, question: str, scen: dict, team_name: str, max_turns: int = MAX_TURNS) -> dict:
    specs = tool_specs(tools.sites)
    specs[-1] = {**specs[-1], "cache_control": {"type": "ephemeral"}}
    brief = (f"Scouted team: {team_name}. Map: {pretty(tools.map)}. Numbered sites: {tools.sites}.\n"
             f"Scenario already parsed from the coach's clicks and words (the scouted team's view): {json.dumps(scen)}.\n"
             f"Coach question: {question}")
    messages = [{"role": "user", "content": brief}]
    usage_rows, trace, text, turns = [], [], "", 0
    for turns in range(1, max_turns + 1):
        msg = client.messages.create(model=REASON_MODEL, max_tokens=6000, thinking={"type": "adaptive"},
                                     output_config={"effort": "medium"}, system=SYSTEM, tools=specs, messages=messages)
        usage_rows.append({"model": REASON_MODEL, **_usage_dict(msg.usage), "usd": cost_usd(REASON_MODEL, msg.usage)})
        if msg.stop_reason == "refusal":
            raise RuntimeError("model refusal")
        messages.append({"role": "assistant", "content": [_block_dict(b) for b in msg.content]})
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip() or text
        calls = [b for b in msg.content if getattr(b, "type", "") == "tool_use"]
        if msg.stop_reason != "tool_use" or not calls:
            break
        results = []
        for b in calls:
            try:
                res, err = tools.run(b.name, dict(b.input or {})), False
            except (ValueError, TypeError) as exc:
                res, err = {"error": str(exc)}, True
            trace.append({"tool": b.name, "input": b.input, "error": err})
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(res, default=str), "is_error": err})
        messages.append({"role": "user", "content": results})
    capped = msg.stop_reason == "tool_use"
    return {"text": "" if capped else text, "turns": turns, "trace": trace, "usage": usage_rows, "hit_turn_cap": capped}


# ---------------------------------------------------------------- public entry point
def _fingerprint(store: Store) -> str:
    rows = model_for(store).rows
    return f"{len(rows)}:{rows[-1]['id'] if rows else ''}"


def ask(store: Store, team: str, map_name: str, question: str = "", chosen: dict | None = None,
        use_llm: bool = True, client=None, cache_dir: Path | None = None) -> dict:
    """Answer one coach question. Returns scenario, map scene, answer text, cited rounds, engine and cost."""
    if map_name not in store.geo:
        raise ValueError("unknown map")
    if not store.team_names.get(team):
        raise ValueError("unknown team")
    question = (question or "").strip()[:400]
    cache_dir = cache_dir or AGENT_DIR
    tools = Tools(store, team, map_name)
    chosen = {k: v for k, v in (chosen or {}).items() if v not in (None, "")}
    for k, allowed in (("side", ("attacker", "defender")), ("economy", ECONS), ("previous_round", PREVS),
                       ("target", TARGETS), ("other_team_early_utility", tools.sites + [SPREAD])):
        if k in chosen and chosen[k] not in allowed:
            raise ValueError(f"{k} must be one of {list(allowed)}")

    key_material = json.dumps([question, team, map_name, chosen, _fingerprint(store), REASON_MODEL], sort_keys=True)
    h = hashlib.sha256(key_material.encode()).hexdigest()[:20]
    cache_file = cache_dir / "answers" / f"{h}.json"

    api_key = config.anthropic_key() if (use_llm and question and client is None) else None
    if client is None and api_key:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key, timeout=60, max_retries=1)
    llm = bool(use_llm and question and client is not None)

    if llm and cache_file.exists():
        cached = json.loads(cache_file.read_text())
        return {**cached, "cached": True, "cost_usd": 0.0}

    parsed, usage, engine, reason = heuristic_scenario(question, tools.sites), [], "deterministic", ""
    if llm:
        try:
            p, u = llm_scenario(client, question, tools.sites)
            parsed, usage = p, [u]
        except Exception as exc:  # parsing is optional; the regex result stands
            reason = f"scenario parser fell back ({type(exc).__name__})"
    scen = merge_scenario(chosen, parsed)
    ctx = dict(team=team, map_name=map_name, side=scen["side"], econ=scen["economy"], prev=scen["previous_round"],
               opp_focus=scen["other_team_early_utility"])
    scene = tools.model.scene(**ctx)
    text, trace, turns = deterministic_answer(store, scene, scen), [], 0
    if llm:
        try:
            res = run_agent(client, tools, question, scen, store.team_names.get(team, team))
            usage += res["usage"]
            trace, turns = res["trace"], res["turns"]
            if res["text"]:
                text, engine = res["text"], REASON_MODEL
            elif res["hit_turn_cap"]:
                reason = "; ".join(x for x in (reason, f"agent hit the {MAX_TURNS}-turn cap, showing the model answer") if x)
        except Exception as exc:  # network, auth, refusal: the coach still gets the model's answer
            reason = "; ".join(x for x in (reason, f"LLM unavailable ({type(exc).__name__})") if x)
    elif use_llm and question:
        reason = "no API key"
    cited = ROUND_ID.findall(text)
    if not cited and scene["site"]["classes"]:
        cited = scene["site"]["classes"][0]["evidence_ids"][-3:]
    cited = list(dict.fromkeys(cited))
    rows_by_id = {r["id"]: r for r in tools.model.rows if r["map"] == map_name and r["team"] == team}
    known = [i for i in cited if i in rows_by_id]
    examples = [describe_round(store, rows_by_id[i]) for i in known]
    for r in reversed(tools.model.matched(**ctx)):
        if len(examples) >= 8:
            break
        if r["id"] not in known:
            examples.append(describe_round(store, r))
            known.append(r["id"])
    usd = round(sum(u["usd"] for u in usage), 5)
    out = {"question": question, "scenario": scen, "scene": scene, "answer": text, "engine": engine, "reason": reason,
           "cited": [i for i in cited if i in rows_by_id], "unknown_ids": [i for i in cited if i not in rows_by_id],
           "examples": examples, "trace": trace, "turns": turns, "cost_usd": usd, "cached": False}
    if usage:
        log_cost({"q": hashlib.sha256(question.encode()).hexdigest()[:12], "team": team, "map": map_name,
                  "turns": turns, "calls": usage, "usd": usd}, cache_dir)
    if engine != "deterministic":
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(out, default=str))
    return out
