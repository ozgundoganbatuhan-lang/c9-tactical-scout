/* C9 Tactical Scout: static demo engine (no server, no API key, synthetic data only).
 *
 * The hosted judge demo has no Python process behind it. This file stands in for the JSON API:
 *   - utility placement: a line-for-line port of scout/analytics.py utility() over the synthetic casts,
 *     so every filter (class, player, agent, ability, round time, sample) works;
 *   - timeout read: a port of scout/igl_ml.py timeout_read() over the fitted model exported by
 *     scripts/export_static_demo.py (same weights, same history features);
 *   - war room questions: a port of the regex scenario parser (igl_agent.heuristic_scenario) that looks
 *     up the deterministic model answer precomputed for that scenario. The Claude agent is OFF here;
 *   - everything else (meta, roster, Operator, cards, brief, report) is precomputed JSON.
 * tests/test_static_export.py runs this file under Node and checks parity with the Python engine.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ScoutDemo = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /* ---------------- Python numerics ---------------- */
  // round() with Python semantics: exact decimal value of the double, ties to even.
  function pyRound(x, nd) {
    nd = nd || 0;
    if (x === null || x === undefined || !isFinite(x)) return x;
    if (nd === 0) {
      const f = Math.floor(x), d = x - f;
      let r;
      if (d > 0.5) r = f + 1; else if (d < 0.5) r = f; else r = f % 2 === 0 ? f : f + 1;
      return r === 0 ? 0 : r;
    }
    const long = Math.abs(x).toFixed(Math.min(100, nd + 30));
    const dot = long.indexOf(".");
    const tail = long.slice(dot + 1 + nd);
    if (/^50*$/.test(tail)) {             // an exact tie: keep the even digit
      const digits = long.slice(0, dot) + long.slice(dot + 1, dot + 1 + nd);
      const last = +digits[digits.length - 1];
      const scaled = BigInt(digits) + (last % 2 === 0 ? 0n : 1n);
      const v = Number(scaled) / Math.pow(10, nd);
      return x < 0 ? -v : v;
    }
    return Number(x.toFixed(nd));
  }
  // sum() of floats in CPython >= 3.12: Neumaier compensated summation.
  function pySum(xs) {
    let s = 0, c = 0;
    for (const x of xs) {
      const t = s + x;
      if (Math.abs(s) >= Math.abs(x)) c += (s - t) + x; else c += (x - t) + s;
      s = t;
    }
    return c && isFinite(c) ? s + c : s;
  }
  // float // float in CPython
  function floorDiv(a, b) {
    let mod = a % b;
    let div = (a - mod) / b;
    if (mod && (b < 0) !== (mod < 0)) div -= 1;
    let fl = Math.floor(div);
    if (div - fl > 0.5) fl += 1;
    return fl;
  }
  // collections.Counter with insertion order; mostCommon is stable like Python's.
  class Counter {
    constructor() { this.m = new Map(); }
    add(k, n) { this.m.set(k, (this.m.get(k) || 0) + (n === undefined ? 1 : n)); }
    get(k) { return this.m.get(k) || 0; }
    get size() { return this.m.size; }
    mostCommon(n) {
      const items = [...this.m.entries()];
      items.sort((a, b) => b[1] - a[1]);   // Array.prototype.sort is stable
      return n === undefined ? items : items.slice(0, n);
    }
  }
  const hypot = (a, b) => Math.hypot(a, b);

  /* ---------------- taxonomy / analytics constants (mirror scout/*.py) ---------------- */
  const ZONE_RADIUS = 650, HEAT_CELL = 300;
  const CLASS_PREFIX = { placeable: "P", recon: "R", smoke: "S", stall: "D", flash: "F", other: "M" };
  const TIME_BUCKETS = [["buy phase", -999, 0], ["0-20s", 0, 20], ["20-40s", 20, 40], ["40s+", 40, 999]];

  function wilsonLow(k, n, z) {
    z = z || 1.64;
    if (n === 0) return 0.0;
    const p = k / n, den = 1 + z * z / n, centre = p + z * z / (2 * n);
    const margin = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n));
    return Math.max(0.0, (centre - margin) / den);
  }
  function confidence(k, n) {
    const lo = wilsonLow(k, n);
    if (n >= 30 && lo >= 0.35) return "high";
    if (n >= 12 && lo >= 0.2) return "medium";
    return "low";
  }
  function bucket(t) {
    if (t === null || t === undefined) return null;
    for (const [name, a, b] of TIME_BUCKETS) if (a <= t && t < b) return name;
    return null;
  }

  /* ---------------- geometry (scout/store.py MapGeo) ---------------- */
  function siteName(geo, zoneId) {
    const num = zoneId.replace("Plant zone ", "");
    const letter = (geo.site_letters || {})[num];
    return letter ? `${letter} site` : `Site ${num}`;
  }
  function progress(geo, x, y) {
    const d = geo.def_spawn, a = geo.atk_spawn;
    if (!(d && a)) return null;
    const dx = a[0] - d[0], dy = a[1] - d[1], L2 = dx * dx + dy * dy;
    if (L2 === 0) return null;
    return ((x - d[0]) * dx + (y - d[1]) * dy) / L2;
  }
  function describe(geo, x, y) {
    const p = progress(geo, x, y);
    if (!geo.plant_zones || !geo.plant_zones.length) return "open map";
    let near = geo.plant_zones[0], best = hypot(near.x - x, near.y - y);
    for (const z of geo.plant_zones.slice(1)) { const dd = hypot(z.x - x, z.y - y); if (dd < best) { best = dd; near = z; } }
    const d = hypot(near.x - x, near.y - y);
    const site = siteName(geo, near.id);
    const pz = progress(geo, near.x, near.y);
    const rel = p !== null && pz !== null ? p - pz : null;
    const m = () => String(pyRound(d / 100, 0));
    if (d < 1300) {
      if (rel === null || Math.abs(rel) < 0.03) return site;
      return `${site}, ${rel > 0 ? "front" : "back"}`;
    }
    for (const [spawn, who] of [[geo.atk_spawn, "attacker"], [geo.def_spawn, "defender"]]) {
      if (spawn && hypot(spawn[0] - x, spawn[1] - y) < 1800) return `${who} spawn area`;
    }
    if (rel !== null && d < 3200) {
      if (rel > 0.12) return `${site} approach`;
      if (rel < -0.12) return `behind ${site}`;
      return `beside ${site}, ${m()} m`;
    }
    if (rel !== null && rel > 0.12) return `attacker half, ${m()} m from ${site}`;
    return `${m()} m from ${site}`;
  }

  /* ---------------- utility placement (scout/analytics.py) ---------------- */
  function teamId(data, v) {
    if (!v) return null;
    if (data.team_names[v]) return v;
    for (const [tid, n] of Object.entries(data.team_names)) if (n && n.toLowerCase() === String(v).toLowerCase()) return tid;
    return null;
  }
  function filtersFromQuery(q, data) {
    const one = (k) => (q[k] === undefined || q[k] === null || q[k] === "" ? null : String(q[k]));
    const many = (k) => (one(k) ? one(k).split(",").filter(Boolean) : []);
    const num = (k) => { const v = one(k); if (v === null) return null; const f = Number(v); return Number.isNaN(f) ? null : f; };
    const team = teamId(data, one("team")) || one("team");
    const ln = num("last_n");
    return { team, maps: many("map"), side: one("side"), player: one("player"), agent: one("agent"), cls: many("cls"),
             ability: one("ability"), t0: num("t0"), t1: num("t1"), event: one("event"),
             opponent: teamId(data, one("opponent")), last_n: ln ? Math.trunc(ln) : null };
  }
  function gamesFor(data, team, maps, event, opponent, lastN) {
    let out = data.games.filter((g) => team in g.teams);
    if (maps && maps.length) out = out.filter((g) => maps.includes(g.map));
    if (event) out = out.filter((g) => (g._series.event || "").toLowerCase().includes(event.toLowerCase()));
    if (opponent) out = out.filter((g) => opponent in g.teams);
    out = out.map((g, i) => [g, i]).sort((A, B) => {
      const a = A[0], b = B[0], da = a._series.date || "", db = b._series.date || "";
      if (da !== db) return da < db ? -1 : 1;
      if (a.number !== b.number) return a.number - b.number;
      return A[1] - B[1];
    }).map((x) => x[0]);
    if (lastN) out = out.slice(-lastN);
    return out;
  }
  function roundsOf(g, team, side) {
    const out = [];
    for (const r of g.rounds) { const s = (r.sides || {})[team]; if (s && (side === null || s === side)) out.push([r, s]); }
    return out;
  }
  function sample(data, f) {
    const games = gamesFor(data, f.team, f.maps, f.event, f.opponent, f.last_n);
    const bySide = new Counter();
    for (const g of games) for (const [, s] of roundsOf(g, f.team, null)) bySide.add(s);
    const rounds = !f.side ? bySide.get("attacker") + bySide.get("defender") : bySide.get(f.side);
    return { series: new Set(games.map((g) => g._series.series_id)).size, maps: games.length, rounds,
             rounds_by_side: Object.fromEntries(bySide.m),
             date_range: games.length ? [games[0]._series.date ?? null, games[games.length - 1]._series.date ?? null] : null };
  }
  function zonesOf(points, geo, maxZones, radius, prefix) {
    let remaining = points.slice();
    const zones = [];
    while (remaining.length && zones.length < maxZones) {
      const cells = new Counter();
      for (const p of remaining) cells.add(`${Math.trunc(floorDiv(p.x, 400))},${Math.trunc(floorDiv(p.y, 400))}`);
      const [cx, cy] = cells.mostCommon(1)[0][0].split(",").map(Number);
      let cxw = (cx + 0.5) * 400, cyw = (cy + 0.5) * 400;
      for (let i = 0; i < 3; i++) {
        const members = remaining.filter((p) => hypot(p.x - cxw, p.y - cyw) <= radius);
        if (!members.length) break;
        cxw = pySum(members.map((p) => p.x)) / members.length;
        cyw = pySum(members.map((p) => p.y)) / members.length;
      }
      const members = remaining.filter((p) => hypot(p.x - cxw, p.y - cyw) <= radius);
      if (members.length < 3) break;
      const ids = new Set(members);
      remaining = remaining.filter((p) => !ids.has(p));
      zones.push({ x: pyRound(cxw), y: pyRound(cyw), members });
    }
    zones.forEach((z, i) => { z.label = `${prefix}${i + 1}`; z.where = geo ? describe(geo, z.x, z.y) : ""; });
    return zones;
  }
  function utility(data, q, maxPoints) {
    maxPoints = maxPoints === undefined ? 3000 : maxPoints;
    const f = filtersFromQuery(q, data);
    if (!f.team) throw new Error("team is required");
    const games = gamesFor(data, f.team, f.maps, f.event, f.opponent, f.last_n);
    const smp = sample(data, f);
    const pts = [], gameRounds = [];
    for (const g of games) {
      const sides = new Map(roundsOf(g, f.team, f.side).map(([r, s]) => [r.n, s]));
      gameRounds.push([g.game_id, sides.size]);
      for (const a of g.abilities) {
        const [rn, t, pid, ab, x, y, vx, vy, qq] = a;
        if (!sides.has(rn)) continue;
        const p = g.players[pid] || {};
        if (p.team !== f.team) continue;
        const c = data.utility_class[ab] || "other";
        if (f.cls.length && !f.cls.includes(c)) continue;
        if (!f.cls.length && c === "other") continue;
        if (f.ability && ab !== f.ability) continue;
        if (f.player && pid !== f.player) continue;
        if (f.agent && p.agent !== f.agent) continue;
        if (f.t0 !== null && (t === null || t < f.t0)) continue;
        if (f.t1 !== null && (t === null || t > f.t1)) continue;
        pts.push({ x, y, vx, vy, t, ab, cls: c, pid, player: p.name ?? null, agent: p.agent ?? null, side: sides.get(rn),
                   rk: `${g.game_id}|${rn}`, gid: g.game_id, map: g.map, q: qq });
      }
    }
    const mapName = f.maps.length === 1 ? f.maps[0] : null;
    const geo = mapName ? data.geo[mapName] : null;
    const denom = smp.rounds, zones = [];
    const prefix = (f.cls.length === 1 ? CLASS_PREFIX[f.cls[0]] || "U" : "U") + ({ defender: "d", attacker: "a" }[f.side] || "");
    for (const z of mapName ? zonesOf(pts, geo, 8, ZONE_RADIUS, prefix) : []) {
      const m = z.members; delete z.members;
      const rk = new Map(); for (const p of m) if (!rk.has(p.rk)) rk.set(p.rk, p.gid);
      const perGame = new Counter(); for (const gid of rk.values()) perGame.add(gid);
      const ab = new Counter(); for (const p of m) ab.add(p.ab);
      const topAb = ab.mostCommon(1)[0][0];
      const topMembers = m.filter((p) => p.ab === topAb);
      const who = new Counter(); const whoKey = new Map();
      for (const p of topMembers) { const k = JSON.stringify([p.player, p.agent]); who.add(k); whoKey.set(k, [p.player, p.agent]); }
      const tb = new Counter(); for (const p of m) tb.add(String(bucket(p.t)));
      const vx = pySum(m.map((p) => p.vx)) / m.length, vy = pySum(m.map((p) => p.vy)) / m.length;
      const times = m.map((p) => p.t).filter((t) => t !== null).sort((a, b) => a - b);
      const [topKey, topN] = who.mostCommon(1)[0];
      const [topPlayer, topAgent] = whoKey.get(topKey);
      Object.assign(z, {
        casts: m.length, rounds_with: rk.size, rounds_total: denom,
        pct: denom ? pyRound(100 * rk.size / denom, 1) : 0,
        confidence: confidence(rk.size, denom),
        top_ability: topAb, abilities: ab.mostCommon(4),
        top_player: topPlayer, top_agent: topAgent, player_share: pyRound(100 * topN / topMembers.length),
        timing: Object.fromEntries(TIME_BUCKETS.map((b) => [b[0], tb.get(b[0])])),
        median_t: times.length ? times[Math.floor(times.length / 2)] : null,
        aim: [pyRound(vx, 3), pyRound(vy, 3)],
        placed_at_caster: data.placed_at_caster.includes(topAb),
        by_game: gameRounds.map(([gid, n]) => [perGame.get(gid), n]),
      });
      zones.push(z);
    }
    const hist = new Counter();
    for (const p of pts) if (p.t !== null) hist.add(Math.max(-30, Math.min(100, Math.trunc(floorDiv(p.t, 5)) * 5)));
    const heat = new Counter();
    for (const p of pts) heat.add(`${Math.trunc(floorDiv(p.x, HEAT_CELL))},${Math.trunc(floorDiv(p.y, HEAT_CELL))}`);
    let outPts = [];
    if (maxPoints) {
      const step = Math.max(1, Math.floor(pts.length / maxPoints));
      for (let i = 0; i < pts.length; i += step) {
        const p = pts[i];
        outPts.push({ x: p.x, y: p.y, vx: p.vx, vy: p.vy, t: p.t, ab: p.ab, cls: p.cls, player: p.player, agent: p.agent, side: p.side });
      }
    }
    const byClass = new Counter(); for (const p of pts) byClass.add(p.cls);
    const byPlayer = new Counter(); const bpKey = new Map();
    for (const p of pts) { const k = JSON.stringify([p.player, p.agent]); byPlayer.add(k); bpKey.set(k, [p.player, p.agent]); }
    return {
      sample: smp, casts: pts.length,
      by_class: Object.fromEntries(byClass.m),
      heat: { cell: HEAT_CELL, cells: [...heat.m.entries()].map(([k, n]) => [...k.split(",").map(Number), n]) },
      points: outPts, zones,
      timing: [...hist.m.entries()].sort((a, b) => a[0] - b[0]),
      by_player: byPlayer.mostCommon(10).map(([k, c]) => ({ player: bpKey.get(k)[0], agent: bpKey.get(k)[1], casts: c })),
    };
  }

  /* ---------------- war room: scenario parser (scout/igl_agent.py) ---------------- */
  function siteFromText(q, sites) {
    const m = /\b(?:stack|stacking|stacked|heavy|load|flood|utility on|util on|smoke)\w*\s+(?:on\s+|the\s+)?(?:site\s*)?(\d|[abc])\b/i.exec(q);
    if (!m) return null;
    const tok = m[1].toUpperCase();
    const cand = sites.filter((s) => s.endsWith(" " + tok) || s.startsWith(tok + " "));
    return cand.length ? cand[0] : null;
  }
  function heuristicScenario(question, sites) {
    const q = question.toLowerCase();
    const out = { side: null, economy: null, previous_round: null, other_team_early_utility: null, target: null };
    if (/\b(defen[cs]e|defending|retake|hold|on d)\b/.test(q)) out.side = "defender";
    if (/\b(attack|attacking|execute|hit|plant|on t)\b/.test(q)) out.side = out.side || "attacker";
    if (q.includes("pistol") && /(after|lost|losing|won|winning)\s+(the\s+)?pistol/.test(q)) {
      out.previous_round = /(lost|losing)\s+(the\s+)?pistol/.test(q) ? "lost" : "won";
    } else if (q.includes("pistol")) out.economy = "pistol";
    if (/\b(eco|save|saving)\b/.test(q)) out.economy = "eco";
    else if (/\b(force|half[- ]?buy|bonus)\b/.test(q)) out.economy = "half-buy";
    else if (/\b(full[- ]?buy|full buy|gun round)\b/.test(q)) out.economy = "full-buy";
    if (out.previous_round === null) {
      if (/\b(after|lost|losing) (a |the )?(round|last)/.test(q) || q.includes("after losing")) out.previous_round = "lost";
      else if (/\b(after|won|winning) (a |the )?(round|last)/.test(q) || q.includes("after winning")) out.previous_round = "won";
    }
    out.other_team_early_utility = siteFromText(question, sites);
    if (/\b(op|operator|awp|sniper)\b/.test(q)) out.target = "operator";
    return out;
  }
  const SCN_KEYS = ["side", "economy", "previous_round", "other_team_early_utility", "target"];
  function mergeScenario(chosen, parsed) {
    const out = {};
    for (const k of SCN_KEYS) out[k] = chosen[k] !== null && chosen[k] !== undefined && chosen[k] !== "" ? chosen[k] : parsed[k] ?? null;
    out.side = out.side || "defender";
    out.target = out.target || "setup";
    return out;
  }
  const scenarioKey = (s) => SCN_KEYS.map((k) => s[k] || "").join("|");

  /* ---------------- timeout read (scout/igl_ml.py) ---------------- */
  const OP = " + Operator", NONE_ATK = "no plant", NONE_DEF = "no setup";
  const siteOf = (l) => l.replace(OP, "");
  const hasOp = (l) => l.endsWith(OP);

  function predict(tm, side, econ, prev, game, oppGame) {
    const mode = game.length || oppGame.length ? "inmatch" : "prematch";
    const S = tm.sides[side], M = S.modes[mode], cls = S.classes_mine;
    if (!cls.length) return { mode, classes: [] };
    const X = M.X[`${econ || "full-buy"}|${prev || "first"}`].map((row) => row.slice());
    const names = M.names, col = (n) => names.indexOf(n), a = M.alpha;
    if (mode === "inmatch") {
      const last = game.length ? game[game.length - 1] : null, last2 = game.length >= 2 ? game[game.length - 2] : null;
      const olast = oppGame.length ? oppGame[oppGame.length - 1] : null;
      const gc = new Counter(); for (const [lab] of game) gc.add(lab);
      cls.forEach((c, k) => {
        const none = [NONE_ATK, NONE_DEF].includes(siteOf(c));
        const sameSite = !!last && siteOf(last[0]) === siteOf(c);
        const oppSite = !!olast && siteOf(olast[0]) === siteOf(c) && !none;
        const pg = game.length ? (gc.get(c) + a * M.p_rec[c]) / (game.length + a) : M.p_rec[c];
        const f = {
          last_same: +(!!last && last[0] === c), last_same_won: +(!!last && last[0] === c && last[1] === true),
          last_site_same: +sameSite, last_op_same: +(!!last && side === "defender" && hasOp(last[0]) === hasOp(c)),
          game_share: Math.log(pg), streak2_same: +(!!last2 && last[0] === c && last2[0] === c),
          opp_last_site: +oppSite, opp_last_site_won: +(oppSite && olast[1] === true),
          last_lost_site_same: +(sameSite && last[1] === false),
        };
        for (const [n, v] of Object.entries(f)) X[k][col(n)] = v;
      });
    }
    const w = M.w, T = M.T;
    const s = X.map((row) => row.reduce((acc, v, j) => acc + v * w[j], 0) / T);
    const mx = Math.max(...s), e = s.map((v) => Math.exp(v - mx)), z = e.reduce((x, y) => x + y, 0);
    const probs = e.map((v) => v / z);
    const order = probs.map((p, i) => [p, i]).sort((A, B) => B[0] - A[0] || A[1] - B[1]).map((x) => x[1]);
    const top = order[0];
    const mean = names.map((_, j) => probs.reduce((acc, p, k) => acc + p * X[k][j], 0));
    const groups = new Map();
    names.forEach((n, j) => { const g = M.groups[n]; groups.set(g, (groups.get(g) || 0) + w[j] * (X[top][j] - mean[j]) / T); });
    return {
      mode, T, n_team: M.n_team,
      classes: order.map((i) => ({ label: cls[i], p: pyRound(probs[i], 4), pct: pyRound(100 * probs[i]),
                                   baseline_pct: pyRound(100 * M.base[i]), season_k: M.season_k[i] })),
      why: [...groups.entries()].sort((A, B) => Math.abs(B[1]) - Math.abs(A[1])).map(([g, v]) => ({ group: g, logit: pyRound(v, 3) })),
    };
  }
  function trust(card, mode, p) {
    if (!card) return null;
    const m = ((card.modes[mode] || {}).models || {})["v2 calibrated"];
    if (!m) return null;
    const i = Math.min(9, Math.trunc(p * 10));
    const b = m.reliability.find((x) => x.bin === `${10 * i}-${10 * i + 10}%`);
    return { bin: `${10 * i}-${10 * i + 10}%`, said: b ? b.said : null, hit: b ? b.hit : null, n: b ? b.n : 0,
             reliability: m.reliability, ece: m.ece };
  }
  function timeoutRead(tm, card, body) {
    const side = body.side || "defender", econ = body.economy || null;
    const S = tm.sides[side];
    if (!S) throw new Error("side must be attacker or defender");
    const parse = (seq, allowed, who) => (seq || []).slice(0, 24).map((x) => {
      if (!x || !allowed.includes(x.call) || typeof x.won !== "boolean") throw new Error(`${who}: each round needs call in ${allowed} and won true/false`);
      return [x.call, x.won];
    });
    const g = parse(body.game, S.classes_mine, "game"), og = parse(body.opp_game, S.classes_theirs, "opp_game");
    const prev = g.length ? (g[g.length - 1][1] ? "won" : "lost") : null;
    const read = predict(tm, side, econ, prev, g, og);
    if (!read.classes.length) return { read, branches: [], sites: [] };
    const top = read.classes[0];
    const branches = [true, false].map((won) => {
      const nxt = predict(tm, side, econ, won ? "won" : "lost", g.concat([[top.label, won]]), og);
      return { if: `they ${won ? "win" : "lose"} this round on ${top.label}`, won, classes: nxt.classes.slice(0, 3),
               changed: nxt.classes[0].label !== top.label };
    });
    const sites = tm.sites.map(({ site, x, y }) => {
      const tot = pySum(read.classes.filter((c) => siteOf(c.label) === site).map((c) => c.p));
      const op = pySum(read.classes.filter((c) => siteOf(c.label) === site && hasOp(c.label)).map((c) => c.p));
      return { site, x, y, p: pyRound(tot, 4), pct: pyRound(100 * tot), op_pct: pyRound(100 * op) };
    });
    const none = pySum(read.classes.filter((c) => [NONE_ATK, NONE_DEF].includes(siteOf(c.label))).map((c) => c.p));
    let holdout = null;
    if (card && card.modes[read.mode]) {
      holdout = {};
      for (const [k, v] of Object.entries(card.modes[read.mode].models))
        holdout[k] = { top1: v.top1, top1_ci95: v.top1_ci95, logloss: v.logloss, brier: v.brier, ece: v.ece, n: v.n };
    }
    return { team: tm.team_name, map: tm.map, side, economy: econ,
             game: g.map(([c, w]) => ({ call: c, won: w })), opp_game: og.map(([c, w]) => ({ call: c, won: w })),
             classes_mine: S.classes_mine, classes_theirs: S.classes_theirs,
             read, branches, sites, none_pct: pyRound(100 * none), trust: trust(card, read.mode, top.p), holdout,
             card_pending: card === null };
  }

  /* ---------------- static API (browser) ---------------- */
  // Canonical key of a request: sorted non-empty params. scripts/export_static_demo.py writes the same keys.
  function canon(params) {
    return Object.keys(params).filter((k) => params[k] !== "" && params[k] !== null && params[k] !== undefined)
      .sort().map((k) => `${k}=${params[k]}`).join("&");
  }
  const DEMO_REASON = "static demo: Claude agent off (no API key)";

  function installStaticApi(base) {
    const cache = new Map();
    const load = (path) => {
      if (!cache.has(path)) cache.set(path, fetch.call(window, new URL(path, base)).then((r) => {
        if (!r.ok) throw new Error(`static demo: ${path} missing`);
        return r.json();
      }));
      return cache.get(path);
    };
    const safe = (s) => String(s).replace(/[^\w.-]/g, "_");
    const grid = async (endpoint, params, team) => {
      const table = await load(`api/${endpoint}/${safe(team)}.json`);
      const hit = table[canon(params)];
      if (hit === undefined) throw new Error("this combination is not precomputed in the static demo; run ./run.sh --demo locally for every option");
      return hit;
    };
    const handlers = {
      "/api/meta": () => load("api/meta.json"),
      "/api/igl/card": () => load("api/igl-card.json"),
      "/api/silhouette": async (p) => { const all = await load("api/silhouette.json"); if (!all[p.map]) throw new Error("unknown map"); return all[p.map]; },
      "/api/roster": (p) => grid("roster", p, p.team),
      "/api/operator": (p) => grid("operator", p, p.team),
      "/api/insights": (p) => grid("insights", p, p.team),
      "/api/brief": (p) => grid("brief", p, p.team),
      "/api/igl/options": (p) => grid("igl-options", p, p.team),
      "/api/utility": async (p) => utility(await load("api/casts.json"), p),
      "/api/igl/ask": async (p, body) => {
        const opts = await grid("igl-options", { team: body.team, map: body.map }, body.team);
        const question = String(body.question || "").trim().slice(0, 400);
        const chosen = {};
        for (const k of SCN_KEYS) if (body[k] !== null && body[k] !== undefined && body[k] !== "") chosen[k] = body[k];
        const scen = mergeScenario(chosen, heuristicScenario(question, opts.sites));
        const table = await load(`api/ask/${safe(body.team)}__${safe(body.map)}.json`);
        const res = table[scenarioKey(scen)];
        if (!res) throw new Error("scenario not precomputed");
        return { question, ...res, engine: "deterministic", reason: DEMO_REASON, cached: false, cost_usd: 0 };
      },
      "/api/igl/timeout": async (p, body) => {
        const tm = await load(`api/timeout/${safe(body.team)}__${safe(body.map)}.json`);
        const card = await load("api/igl-card.json");
        return timeoutRead(tm, card.pending ? null : card, body);
      },
    };
    const realFetch = window.fetch;
    window.fetch = async function (input, init) {
      const u = new URL(typeof input === "string" ? input : input.url || String(input), location.href);
      const h = u.origin === location.origin ? handlers[u.pathname] : null;
      if (!h) return realFetch.apply(this, arguments);
      const params = Object.fromEntries(u.searchParams.entries());
      let body = {};
      try { body = init && init.body ? JSON.parse(init.body) : {}; } catch (e) { body = {}; }
      try {
        let res = await h(params, body);
        if (u.pathname === "/api/brief") res = { ...res, reason: DEMO_REASON };
        return new Response(JSON.stringify(res), { status: 200, headers: { "Content-Type": "application/json" } });
      } catch (e) {
        return new Response(JSON.stringify({ error: e.message }), { status: 400, headers: { "Content-Type": "application/json" } });
      }
    };
  }

  return { pyRound, pySum, floorDiv, utility, heuristicScenario, mergeScenario, scenarioKey, timeoutRead, canon,
           installStaticApi, DEMO_REASON };
});
