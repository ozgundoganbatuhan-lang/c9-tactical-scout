/* C9 Tactical Scout front end: vanilla JS + canvas, no build step. */
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const CLASS_COLOR = { placeable: "#ff6b78", recon: "#45bdff", smoke: "#b49cff", stall: "#f5c451", flash: "#f8fafc" };
const TB_COLOR = { "buy phase": "#8292a6", "0-20s": "#45bdff", "20-40s": "#f5c451", "40s+": "#c79bff" };
const FONT_UI = '"Avenir Next","Segoe UI Variable Text","Segoe UI",system-ui,sans-serif';
const FONT_MONO = 'ui-monospace,"SF Mono",Menlo,Consolas,monospace';
const PRETTY = (s) => (s || "?").replace("kay/o", "KAY/O").replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)");
const WIDE = window.matchMedia("(min-width: 1201px)"); // cards column scrolls on its own
const LINK_RADIUS = 800; // game units (cm): how close the pointer must be to a card's zone

const state = {
  meta: null, mode: "opponent", team: null, our: null, map: null, tab: "utility",
  side: "", cls: ["placeable"], player: "", agent: "", ability: "", t0: -30, t1: 100,
  event: "", lastn: "", vsUs: false, sil: null, util: null, op: null, cards: null, roster: null,
  activeZone: null, activeCard: null, linked: "", view: null,
  wr: { key: "", view: "ask", opts: null, res: null, busy: false, prog: 1, anim: 0, seq: 0,
        chosen: { side: "defender", economy: "", previous_round: "", other_team_early_utility: "", target: "setup" } },
  to: { key: "", side: "defender", economy: "full-buy", game: [], opp: null, pick: null, res: null, seq: 0, card: null, poll: 0 },
};

async function api(path, params = {}, opts = {}) {
  const u = new URL(path, location.origin);
  for (const [k, v] of Object.entries(params)) if (v !== "" && v !== null && v !== undefined) u.searchParams.set(k, Array.isArray(v) ? v.join(",") : v);
  const r = await fetch(u, opts);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

function scoutedTeam() { return state.mode === "self" ? state.our : state.team; }
function teamInfo(id) { return (state.meta?.teams || []).find((t) => t.id === id) || null; }
function baseParams() {
  return { team: scoutedTeam(), map: state.map, event: state.event, last_n: state.lastn,
           opponent: state.vsUs && state.mode === "opponent" ? state.our : "" };
}
function utilParams() {
  return { ...baseParams(), side: state.side, cls: state.cls, player: state.player, agent: state.agent,
           ability: state.ability, t0: state.t0 > -30 ? state.t0 : "", t1: state.t1 < 100 ? state.t1 : "" };
}
/* Toggle a set of buttons; keeps aria-pressed in step with the visual state. */
function setOn(buttons, pred) {
  for (const b of buttons) { const on = !!pred(b); b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }
}

/* ---------------- boot ---------------- */
async function boot() {
  const meta = await api("/api/meta");
  state.meta = meta;
  const src = $("#source");
  src.className = "pill " + meta.source;
  src.textContent = meta.source === "grid" ? `Official GRID data · ${meta.series} series · ${meta.maps_played} maps` : "SYNTHETIC demo data";
  $("#synthetic-banner").hidden = meta.source !== "synthetic";
  const c9 = meta.cloud9_teams.map((t) => t.id);
  state.our = meta.our_team;
  fillSelect($("#our"), meta.cloud9_teams.length ? meta.cloud9_teams : meta.teams, state.our, (t) => `${t.name} · ${t.maps} maps`);
  const opps = meta.teams.filter((t) => !c9.includes(t.id));
  const pref = opps.find((t) => /MIBR/.test(t.name)) || opps[0];
  state.team = pref && pref.id;
  fillSelect($("#team"), opps, state.team, (t) => `${t.name} · ${t.maps} maps`);
  for (const e of meta.events) $("#event").append(new Option(e, e));
  $("#classes").innerHTML = meta.classes.map((c) => `<button data-c="${c.id}" class="${state.cls.includes(c.id) ? "on" : ""}" aria-pressed="${state.cls.includes(c.id)}" style="--c:${CLASS_COLOR[c.id]}"><span class="dot"></span>${esc(c.label)}</button>`).join("");
  bindUI();
  await onTeamChange();
}

function fillSelect(sel, rows, value, label) {
  sel.innerHTML = "";
  for (const r of rows) sel.append(new Option(label(r), r.id, false, r.id === value));
}

function renderHero() {
  const t = teamInfo(scoutedTeam()), our = teamInfo(state.our);
  $("#hd-kicker").textContent = state.mode === "self" ? "Self-scout" : our ? `Opponent · scouted for ${our.name}` : "Opponent";
  $("#hd-team").textContent = t ? t.name : "No team";
  const ev = t?.events?.length || 0;
  $("#hd-facts").innerHTML = t ? `<span><b>${t.maps}</b> maps played</span><span><b>${t.series}</b> series</span><span><b>${ev}</b> event${ev === 1 ? "" : "s"}</span>` : "";
}

function renderMapPool(maps) {
  const max = Math.max(1, ...maps.map((m) => m.n));
  $("#maps").innerHTML = maps.map((m) => `<button data-map="${m.map}" class="${m.map === state.map ? "on" : ""}" aria-pressed="${m.map === state.map}" aria-label="${PRETTY(m.map)}, ${m.n} map${m.n === 1 ? "" : "s"} played">
    <span class="mp-bar" aria-hidden="true"><i style="height:${Math.max(8, Math.round((100 * m.n) / max))}%"></i></span>
    <span class="mp-name">${PRETTY(m.map)}</span><small>${m.n}</small></button>`).join("") || `<p class="pool-empty">No maps in this sample.</p>`;
  $$("#maps button").forEach((b) => b.onclick = () => {
    state.map = b.dataset.map; state.activeZone = null;
    setOn($$("#maps button"), (x) => x === b); refresh(true);
  });
}

async function onTeamChange() {
  const team = scoutedTeam();
  renderHero();
  const roster = await api("/api/roster", { team, event: state.event });
  state.roster = roster;
  const maps = roster.maps;
  if (!maps.find((m) => m.map === state.map)) state.map = maps.length ? (maps.find((m) => m.map === "icebox") || maps[0]).map : null;
  renderMapPool(maps);
  const p = $("#player"); p.innerHTML = '<option value="">All players</option>';
  roster.players.forEach((pl) => p.append(new Option(`${pl.name} (${pl.agents.slice(0, 2).map((a) => PRETTY(a.agent)).join(", ")})`, pl.id)));
  const agents = [...new Set(roster.players.flatMap((pl) => pl.agents.map((a) => a.agent)))];
  const a = $("#agent"); a.innerHTML = '<option value="">All agents</option>'; agents.forEach((x) => a.append(new Option(PRETTY(x), x)));
  const ab = $("#ability"); ab.innerHTML = '<option value="">All abilities</option>'; roster.abilities.forEach((x) => ab.append(new Option(`${x.name} (${x.n})`, x.id)));
  state.player = state.agent = state.ability = "";
  await refresh(true);
}

/* ---------------- UI bindings ---------------- */
function bindUI() {
  $$(".mode button").forEach((b) => b.onclick = () => {
    state.mode = b.dataset.mode; setOn($$(".mode button"), (x) => x === b);
    $("#team").closest("label").style.display = state.mode === "self" ? "none" : "";
    $("#team-label").textContent = "Opponent"; onTeamChange();
  });
  $("#team").onchange = (e) => { state.team = e.target.value; onTeamChange(); };
  $("#our").onchange = (e) => { state.our = e.target.value; if (state.mode === "self") onTeamChange(); else { renderHero(); refresh(true); } };
  $$("#side button").forEach((b) => b.onclick = () => { state.side = b.dataset.v; setOn($$("#side button"), (x) => x === b); refresh(); });
  $("#classes").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const c = b.dataset.c;
    state.cls = state.cls.includes(c) ? state.cls.filter((x) => x !== c) : [...state.cls, c];
    setOn([b], () => state.cls.includes(c)); refresh();
  };
  for (const id of ["player", "agent", "ability", "event", "lastn"]) $("#" + id).onchange = (e) => { state[id] = e.target.value; id === "event" ? onTeamChange() : refresh(id === "lastn"); };
  $("#vs-us").onchange = (e) => { state.vsUs = e.target.checked; refresh(true); };
  const t0 = $("#t0"), t1 = $("#t1");
  const onT = () => { let a = +t0.value, b = +t1.value; if (a > b) [a, b] = [b, a]; state.t0 = a; state.t1 = b; tLabel(); clearTimeout(onT.h); onT.h = setTimeout(refresh, 150); };
  t0.oninput = t1.oninput = onT;
  $$(".presets button").forEach((b) => b.onclick = () => { const [a, c] = b.dataset.t.split(",").map(Number); t0.value = a; t1.value = c; onT(); });
  tLabel();
  for (const id of ["l-heat", "l-zones", "l-aim", "l-geo"]) $("#" + id).onchange = draw;
  $$(".tabset button").forEach((b) => b.onclick = () => { state.tab = b.dataset.tab; setOn($$(".tabset button"), (x) => x === b); draw(); });
  $("#btn-brief").onclick = openBrief;
  $("#brief-print").onclick = () => window.print();
  const ft = $("#filters-toggle");
  ft.onclick = () => { const open = !$(".filters").classList.contains("open"); $(".filters").classList.toggle("open", open); ft.setAttribute("aria-expanded", open); };
  const cv = $("#map");
  cv.onmousemove = hover;
  cv.onmouseleave = () => { $("#tip").hidden = true; $("#coords").textContent = ""; setLinked([]); };
  cv.onclick = () => { const i = state.linked.split(",").filter(Boolean).map(Number)[0]; if (i != null) focusCard(i); };
  let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(draw, 80); });
  const top = $(".top"), setTop = () => document.documentElement.style.setProperty("--top-h", top.offsetHeight + "px");
  setTop(); if (window.ResizeObserver) new ResizeObserver(setTop).observe(top);
}
function tLabel() { const f = (v) => (v <= -30 ? "buy" : v + "s"); $("#tlabel").textContent = `${f(state.t0)} to ${state.t1 >= 100 ? "end" : state.t1 + "s"}`; }

/* ---------------- data refresh ---------------- */
async function refresh(full = false) {
  if (!state.map) return;
  try {
    const tasks = [api("/api/utility", utilParams()), api("/api/operator", { ...baseParams(), side: state.side })];
    if (full || !state.sil || state.sil.map !== state.map) tasks.push(api("/api/silhouette", { map: state.map }));
    const [util, op, sil] = await Promise.all(tasks);
    state.util = util; state.op = op; if (sil) { state.sil = sil; state.view = computeView(sil); }
  } catch (e) {
    const el = $("#empty"); el.hidden = false; el.textContent = `Could not load this view: ${e.message}. Check that the scout server is still running, then change a filter to retry.`;
    return;
  }
  $("#btn-report").href = `/report?team=${encodeURIComponent(scoutedTeam())}&map=${state.map}&mode=${state.mode}&our=${encodeURIComponent(state.our || "")}`;
  if (full) revealPlate();
  draw();
  if (full) loadCards();
}

function revealPlate() {
  const p = $("#plate"); p.classList.remove("reveal"); void p.offsetWidth; p.classList.add("reveal");
}

async function loadCards() {
  const box = $("#cards"); box.classList.add("skeleton");
  state.activeCard = null; state.linked = "";
  try {
    const r = await api("/api/insights", { ...baseParams(), mode: state.mode, our: state.our });
    state.cards = r;
    $("#cards-sub").textContent = `${r.team_name} · ${PRETTY(r.map)}`;
    box.innerHTML = (r.cards.length ? r.cards.map(cardHTML).join("") : `<p class="none">No tendency passes the evidence threshold on this map yet. Pick a map with more rounds, or widen the sample.</p>`) + suppressedHTML(r.suppressed);
    $$(".card").forEach((el, i) => {
      el.onclick = () => focusCard(i);
      el.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); focusCard(i); } };
      el.onmouseenter = el.onfocus = () => setLinked([i]);
      el.onmouseleave = el.onblur = () => setLinked([]);
    });
  } catch (e) { state.cards = null; box.innerHTML = `<p class="none">Could not load tendencies: ${esc(e.message)}</p>`; }
  box.classList.remove("skeleton");
  renderPins();
}

const SMALL_N = 12; // below this, counts ("4/8 duels") are shown instead of percentages

/* Wilson interval as a range bar: band = 90% CI, bright tick = observed rate, amber tick = league baseline. */
function rangeBar(e) {
  const pct = Math.max(0, Math.min(100, e.pct ?? 0));
  const ci = e.ci ? `<span class="rb-ci" style="left:${e.ci[0]}%;width:${Math.max(1.5, e.ci[1] - e.ci[0])}%"></span>` : "";
  const base = e.baseline ? `<span class="rb-base" style="left:${Math.min(100, e.baseline.pct)}%"></span>` : "";
  const label = `Observed ${Math.round(pct)}%` + (e.ci ? `, 90% confidence interval ${e.ci[0]} to ${e.ci[1]}%` : "") + (e.baseline ? `, league baseline ${Math.round(e.baseline.pct)}%` : "");
  return `<div class="rb" role="img" aria-label="${label}"><span class="rb-track"></span>${ci}${base}<span class="rb-pt" style="left:${pct}%"></span></div>
  <div class="rb-scale" aria-hidden="true"><span>0</span><span>50</span><span>100%</span></div>`;
}
function evidenceParts(c) {
  const e = c.evidence || {}, small = e.n < SMALL_N, unit = e.unit || "rounds";
  const big = small ? `${e.k}/${e.n}` : `${Math.round(e.pct ?? 0)}%`;
  const sub = c.kind === "op_zone" ? `${small ? "" : `${e.k}/${e.n} `}${unit} at ${e.window || "peak"}` : small ? unit : `${e.k}/${e.n} ${unit}`;
  const ci = e.ci ? `90% CI ${e.ci[0]}-${e.ci[1]}%` : "";
  return { e, small, unit, big, sub, ci };
}
function deltaBadge(e) {
  if (!e.baseline) return "";
  const l = Math.round(e.lift), up = l > 0;
  return `<span class="delta ${up ? "up" : l < 0 ? "down" : "flat"}" title="Difference from the league baseline, in percentage points"><i aria-hidden="true">${up ? "▲" : l < 0 ? "▼" : "■"}</i>${up ? "+" : ""}${l} pts vs league</span>`;
}
/* "Is it still true?": latest third of the maps vs the maps before, map-level permutation test (scout/insights.py trend). */
const TREND_LABEL = { holding: "still holding", fading: "less often lately", rising: "more often lately", thin: "trend: too few rounds", short: "trend: too few maps" };
function trendChip(t) {
  if (!t) return "";
  const icon = { holding: "✓", fading: "↓", rising: "↑" }[t.status] || "·";
  return `<span class="chip trend t-${t.status}" title="${esc(t.text)}"><i aria-hidden="true">${icon}</i> ${TREND_LABEL[t.status] || t.status}${t.recent ? ` · last ${t.recent.maps} maps ${t.recent.k}/${t.recent.n}` : ""}</span>`;
}
function cardHTML(c, i) {
  const { e, small, unit, big, sub, ci } = evidenceParts(c);
  const cls = c.cls ? `<span class="tag" style="color:${CLASS_COLOR[c.cls]}">${c.cls}</span>` : `<span class="tag op">operator</span>`;
  const chips = [`<span class="chip n" title="Sample size behind this claim">n = ${e.n} ${unit}</span>`];
  if (e.engagements != null) chips.push(`<span class="chip">${e.engagements} Op duels</span>`);
  if (e.maps != null) chips.push(`<span class="chip">${e.maps} map${e.maps === 1 ? "" : "s"}</span>`);
  if (e.series != null) chips.push(`<span class="chip">${e.series} series</span>`);
  if (c.small_sample) chips.push(`<span class="chip warn" title="Fewer than ${SMALL_N} observations: shown as counts, not percentages">small sample n=${e.n}</span>`);
  const tr = trendChip(c.trend);
  if (tr) chips.push(tr);
  const base = e.baseline ? `<p class="base">League baseline ${Math.round(e.baseline.pct)}% (${e.baseline.k}/${e.baseline.n} rounds, ${esc(e.baseline.scope)})</p>`
    : (c.kind === "op_zone" ? "" : `<p class="base">No league baseline for this zone</p>`);
  const zone = c.zone ? `<span class="zone-ref" aria-hidden="true">${esc(c.zone.label)}</span>` : "";
  return `<article class="card" tabindex="0" role="button" aria-pressed="false" data-i="${i}" style="--i:${Math.min(i, 9)}">
  <header class="c-top"><span class="rank" aria-label="Rank ${i + 1}">${i + 1}</span><span class="tag ${c.side}">${c.side === "defender" ? "defense" : "attack"}</span>${cls}${zone}
    <span class="conf ${c.confidence}"><span class="meter" aria-hidden="true"><i></i><i></i><i></i></span>${c.confidence} confidence</span></header>
  <p class="claim">${esc(c.claim)}</p><p class="detail">${esc(c.detail || "")}</p>
  <div class="proof">
    <div class="proof-num"><b>${big}</b><span>${esc(sub)}</span>${deltaBadge(e)}</div>
    <div class="proof-bar">${rangeBar(e)}<p class="base">${ci}${small ? " · wide interval, treat as a lead to check" : ""}</p>${base}</div>
  </div>
  <div class="chiprow">${chips.join("")}</div>${c.trend && ["fading", "rising"].includes(c.trend.status) ? `<p class="trend-note t-${c.trend.status}">${esc(c.trend.text)}</p>` : ""}
  <div class="counter"><b>${state.mode === "self" ? "Self-scout note" : "Counter-plan for us"}</b>${esc(c.counter)}</div></article>`;
}
function suppressedHTML(list) {
  if (!list || !list.length) return "";
  return `<details class="suppressed"><summary>${list.length} league-standard pattern${list.length > 1 ? "s" : ""} hidden</summary>
  <p>Cards are ranked by how far this team deviates from the league baseline. These patterns are what every team does, so they are not shown as tendencies:</p>
  <ul>${list.map((x) => `<li>${esc(x.reason)}</li>`).join("")}</ul></details>`;
}
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function focusCard(i) {
  const c = state.cards?.cards[i]; if (!c) return;
  const el = $$(".card")[i];
  state.activeCard = i;
  $$(".card").forEach((x) => { x.classList.toggle("active", x === el); x.setAttribute("aria-pressed", x === el); });
  state.side = c.side; setOn($$("#side button"), (x) => x.dataset.v === c.side);
  if (c.kind === "utility") {
    state.cls = [c.cls]; setOn($$("#classes button"), (b) => b.dataset.c === c.cls);
    state.tab = "utility";
  } else state.tab = "operator";
  setOn($$(".tabset button"), (x) => x.dataset.tab === state.tab);
  state.activeZone = c.zone ? c.zone.label : null;
  const behavior = REDUCED.matches ? "auto" : "smooth";
  if (WIDE.matches) el.scrollIntoView({ block: "nearest", behavior });
  else $("#plate").scrollIntoView({ block: "center", behavior }); // stacked layout: bring the map to the reader
  refresh();
}

/* ---------------- card <-> map linking ---------------- */
function cardOnMap(c) {
  if (!c.zone || state.tab === "warroom") return false;
  if (state.side && c.side !== state.side) return false;
  return state.tab === "operator" ? c.kind === "op_zone" : c.kind === "utility";
}
function renderPins() {
  const box = $("#pins"), cards = state.cards?.cards || [];
  if (!state.view || state.cards?.map !== state.map) { box.innerHTML = ""; return; }
  box.innerHTML = cards.map((c, i) => {
    if (!c.zone) return "";
    const [x, y] = toPx(c.zone.x, c.zone.y, 100);
    if (x < 0 || x > 100 || y < 0 || y > 100) return "";
    const on = cardOnMap(c);
    return `<button type="button" class="pin ${c.side}${on ? "" : " off"}${state.activeCard === i ? " active" : ""}" data-i="${i}" style="left:${x.toFixed(2)}%;top:${y.toFixed(2)}%" ${on ? "" : 'tabindex="-1"'} aria-label="Tendency ${i + 1}, zone ${esc(c.zone.label)}: ${esc(c.claim)}">${i + 1}</button>`;
  }).join("");
  $$("#pins .pin").forEach((p) => {
    const i = +p.dataset.i;
    p.onmouseenter = p.onfocus = () => { setLinked([i], true); pinTip(p, cards[i], i); };
    p.onmouseleave = p.onblur = () => { setLinked([]); $("#tip").hidden = true; };
    p.onclick = () => { focusCard(i); if (WIDE.matches) $$(".card")[i]?.focus({ preventScroll: true }); };
  });
  applyLinked();
}
function setLinked(idxs, fromMap = false) {
  const key = idxs.join(",");
  if (key === state.linked) return;
  state.linked = key; applyLinked();
  if (fromMap && idxs.length && WIDE.matches) $$(".card")[idxs[0]]?.scrollIntoView({ block: "nearest", behavior: REDUCED.matches ? "auto" : "smooth" });
}
function applyLinked() {
  const idxs = state.linked.split(",").filter(Boolean).map(Number);
  $$(".card").forEach((el, i) => el.classList.toggle("linked", idxs.includes(i)));
  $$("#pins .pin").forEach((p) => p.classList.toggle("hot", idxs.includes(+p.dataset.i)));
  $("#plate").classList.toggle("linking", idxs.length > 0);
}
function pinTip(pin, c, i) {
  const tip = $("#tip"), { big, sub } = evidenceParts(c);
  tip.innerHTML = `<b>#${i + 1} · Zone ${esc(c.zone.label)} (${esc(c.zone.where || "")})</b><br>${big} · ${esc(sub)} · ${c.confidence} confidence<br><span class="tip-dim">Select to open the card</span>`;
  tip.hidden = false;
  const wrap = $("#plate").getBoundingClientRect(), r = pin.getBoundingClientRect();
  placeTip(r.left + r.width / 2 - wrap.left, r.top + r.height / 2 - wrap.top, wrap);
}
function placeTip(x, y, wrap) {
  const tip = $("#tip"), w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.max(6, Math.min(x + 16, wrap.width - w - 6)) + "px";
  tip.style.top = (y + 16 + h > wrap.height ? Math.max(6, y - h - 12) : y + 16) + "px";
}

/* ---------------- geometry ---------------- */
function computeView(sil) {
  const xs = [], ys = [];
  const b = sil.bounds;
  for (const [ix, iy, n] of sil.cells) {
    const x = (ix + 0.5) * sil.cell, y = (iy + 0.5) * sil.cell;
    if (n > 1 && (!b || (x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]))) { xs.push(x); ys.push(y); }
  }
  xs.sort((a, b) => a - b); ys.sort((a, b) => a - b);
  const q = (arr, p) => arr[Math.max(0, Math.min(arr.length - 1, Math.floor(p * arr.length)))];
  let x0 = q(xs, 0.002), x1 = q(xs, 0.998), y0 = q(ys, 0.002), y1 = q(ys, 0.998);
  const w = x1 - x0, h = y1 - y0, s = Math.max(w, h) * 1.08;
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  return { x0: cx - s / 2, y0: cy - s / 2, s };
}
function toPx(x, y, W) { const v = state.view; return [((x - v.x0) / v.s) * W, W - ((y - v.y0) / v.s) * W]; }
function fromPx(px, py, W) { const v = state.view; return [v.x0 + (px / W) * v.s, v.y0 + ((W - py) / W) * v.s]; }

/* ---------------- drawing ---------------- */
function paint() {
  const cv = $("#map");
  const W = Math.round($("#plate").clientWidth * devicePixelRatio);
  if (W <= 0 || !state.view) return false;
  if (cv.width !== W) cv.width = cv.height = W;
  const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, W, W);
  drawSilhouette(ctx, W);
  const empty = $("#empty"); empty.hidden = true;
  if (state.tab === "utility") drawUtility(ctx, W);
  else if (state.tab === "operator") drawOperator(ctx, W);
  else if (state.tab === "warroom") drawWarroom(ctx, W);
  else drawTimingOverlay(ctx, W);
  if ($("#l-geo").checked) drawGeo(ctx, W);
  return true;
}
function draw() {
  const cv = $("#map");
  if (!paint()) return;
  $("#plate").classList.toggle("wr-mode", state.tab === "warroom");
  const view = { utility: "Utility placement", operator: "Operator profiler", timing: "Timing", warroom: state.wr.view === "timeout" ? "War room · timeout read" : "War room · predicted next round" }[state.tab];
  const sideV = state.tab === "warroom" ? (state.wr.view === "timeout" ? state.to.side : state.wr.chosen.side) : state.side;
  const side = sideV === "defender" ? "Defense" : sideV === "attacker" ? "Attack" : "Both sides";
  $("#plate-map").textContent = PRETTY(state.map); $("#plate-view").textContent = `${view} · ${side}`;
  cv.setAttribute("aria-label", `${PRETTY(state.map)} map, ${view.toLowerCase()}, ${side.toLowerCase()}. Zones are listed as numbered buttons and in the panels below.`);
  renderBelow(); renderEvidence(); renderPins(); renderFilterCount(); renderWrPins();
}
function renderFilterCount() {
  const n = (state.side ? 1 : 0) + (state.player ? 1 : 0) + (state.agent ? 1 : 0) + (state.ability ? 1 : 0) + (state.event ? 1 : 0) + (state.lastn ? 1 : 0)
    + (state.vsUs ? 1 : 0) + (state.t0 > -30 || state.t1 < 100 ? 1 : 0);
  $("#filters-count").textContent = n ? `${n} active` : "";
}

const PL = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// The map background is a density grid of every recorded position. Drawn cell by cell it looks
// like pixel art, so the cells go to an offscreen canvas first and are blurred by about half a
// cell when copied: the floor plan reads as a smooth silhouette, the data underneath is the same.
function drawSilhouette(ctx, W) {
  const s = state.sil; if (!s) return;
  const cellPx = (s.cell / state.view.s) * W + 0.6;
  const off = document.createElement("canvas"); off.width = off.height = W;
  const o = off.getContext("2d");
  let max = 1; for (const c of s.cells) max = Math.max(max, c[2]);
  for (const [ix, iy, n] of s.cells) {
    const [px, py] = toPx(ix * s.cell, (iy + 1) * s.cell, W);
    const a = 0.09 + 0.30 * Math.min(1, Math.log1p(n) / Math.log1p(max * 0.25));
    o.fillStyle = `rgba(132,162,205,${a.toFixed(3)})`;
    o.fillRect(px, py, cellPx, cellPx);
  }
  ctx.save();
  ctx.filter = `blur(${Math.max(1, cellPx * 0.45).toFixed(1)}px)`;
  ctx.drawImage(off, 0, 0);
  ctx.restore();
}

const RAMP = (() => {
  const stops = [[0, [27, 58, 138]], [0.3, [22, 163, 217]], [0.55, [94, 242, 194]], [0.78, [255, 224, 102]], [1, [255, 93, 60]]];
  const out = [];
  for (let i = 0; i < 256; i++) {
    const t = i / 255; let j = 0; while (j < stops.length - 2 && t > stops[j + 1][0]) j++;
    const [ta, ca] = stops[j], [tb, cb] = stops[j + 1], u = (t - ta) / (tb - ta);
    out.push(ca.map((v, k) => Math.round(v + (cb[k] - v) * u)));
  }
  return out;
})();

function heat(ctx, W, pts, radiusCm = 520) {
  if (!pts.length) return;
  const off = document.createElement("canvas"); off.width = off.height = W;
  const o = off.getContext("2d");
  const r = Math.max(6, (radiusCm / state.view.s) * W);
  const alpha = Math.min(0.3, Math.max(0.04, 2.2 / Math.sqrt(pts.length)));
  for (const p of pts) {
    const [x, y] = toPx(p.x, p.y, W);
    const g = o.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, `rgba(0,0,0,${alpha})`); g.addColorStop(1, "rgba(0,0,0,0)");
    o.fillStyle = g; o.fillRect(x - r, y - r, 2 * r, 2 * r);
  }
  const img = o.getImageData(0, 0, W, W), d = img.data;
  let max = 1; for (let i = 3; i < d.length; i += 4) if (d[i] > max) max = d[i];
  for (let i = 0; i < d.length; i += 4) {
    const a = d[i + 3]; if (!a) continue;
    const t = Math.min(255, Math.round(Math.pow(a / max, 0.8) * 255)), c = RAMP[t];
    d[i] = c[0]; d[i + 1] = c[1]; d[i + 2] = c[2]; d[i + 3] = Math.min(225, 30 + t * 0.9);
  }
  o.putImageData(img, 0, 0);
  ctx.drawImage(off, 0, 0);
}

function drawUtility(ctx, W) {
  const u = state.util; if (!u) return;
  if (!u.points.length) { const e = $("#empty"); e.hidden = false; e.textContent = "No utility matches these filters. Widen the time window or pick another class."; }
  if ($("#l-heat").checked) heat(ctx, W, u.points);
  const dpr = devicePixelRatio;
  if ($("#l-aim").checked) {
    ctx.lineWidth = 1 * dpr;
    for (const p of u.points) {
      if (!p.vx && !p.vy) continue;
      const [x, y] = toPx(p.x, p.y, W), [x2, y2] = toPx(p.x + p.vx * 450, p.y + p.vy * 450, W);
      ctx.strokeStyle = (CLASS_COLOR[p.cls] || "#fff") + "99"; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x2, y2); ctx.stroke();
    }
  }
  for (const p of u.points.length < 900 ? u.points : []) {
    const [x, y] = toPx(p.x, p.y, W); ctx.fillStyle = CLASS_COLOR[p.cls] || "#fff";
    ctx.globalAlpha = 0.85; ctx.beginPath(); ctx.arc(x, y, 1.8 * dpr, 0, 7); ctx.fill(); ctx.globalAlpha = 1;
  }
  if ($("#l-zones").checked) u.zones.filter((z, i) => i < 5 && (z.pct >= 8 || i === 0) || z.label === state.activeZone)
    .forEach((z, i) => zoneMarker(ctx, W, z, `${Math.round(z.pct)}%`, i < 3 ? `${z.rounds_with}/${z.rounds_total} rds` : ""));
  legend("utility");
}

/* Canvas text scale: device pixels, shrunk a little on small plates so labels do not pile up at 375 px. */
function uiScale() { return devicePixelRatio * Math.max(0.74, Math.min(1, $("#plate").clientWidth / 620)); }
function zoneMarker(ctx, W, z, big, small, color = "#45bdff") {
  const dpr = uiScale();
  if ($("#plate").clientWidth < 460) small = "";
  const [x, y] = toPx(z.x, z.y, W);
  const r = Math.max(14 * dpr, (650 / state.view.s) * W);
  const active = state.activeZone === z.label;
  ctx.save();
  if (active) { ctx.shadowColor = "#45bdff"; ctx.shadowBlur = 18 * dpr; }
  ctx.strokeStyle = active ? "#ffffff" : color; ctx.lineWidth = (active ? 2.6 : 1.4) * dpr;
  ctx.setLineDash(active ? [] : [5 * dpr, 4 * dpr]); ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.stroke();
  ctx.restore();
  const label = `${z.label}  ${big}`;
  ctx.font = `700 ${12 * dpr}px ${FONT_UI}`;
  const tw = ctx.measureText(label).width + 14 * dpr;
  const bx = Math.max(2 * dpr, Math.min(W - tw - 2 * dpr, x - tw / 2)), by = Math.max(2 * dpr, y - r - 27 * dpr);
  ctx.fillStyle = active ? "#ffffff" : "#06101bee"; roundRect(ctx, bx, by, tw, 21 * dpr, 5 * dpr); ctx.fill();
  ctx.strokeStyle = color; ctx.lineWidth = 1 * dpr; ctx.stroke();
  ctx.fillStyle = active ? "#06101b" : "#e8eef6"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(label, bx + tw / 2, by + 11 * dpr);
  if (small) {
    ctx.font = `600 ${10.5 * dpr}px ${FONT_MONO}`; ctx.lineWidth = 3 * dpr; ctx.strokeStyle = "#06101bcc";
    ctx.strokeText(small, x, y + r + 11 * dpr); ctx.fillStyle = "#d5dfeb"; ctx.fillText(small, x, y + r + 11 * dpr);
  }
}
function roundRect(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }

function drawOperator(ctx, W) {
  const op = state.op; if (!op) return;
  const dpr = devicePixelRatio;
  if ($("#l-heat").checked) heat(ctx, W, op.footprint || [], 450);
  if (!op.engagements.length) { const e = $("#empty"); e.hidden = false; e.textContent = "No Operator duels for this team, map and side in the sample."; }
  for (const k of op.engagements) {
    const [x, y] = toPx(k.x, k.y, W);
    const c = TB_COLOR[timeBucket(k.t)] || "#fff";
    ctx.beginPath(); ctx.arc(x, y, (k.kill ? 5 : 4.5) * dpr, 0, 7);
    if (k.kill) { ctx.fillStyle = c; ctx.fill(); } else { ctx.strokeStyle = c; ctx.lineWidth = 1.8 * dpr; ctx.stroke(); }
  }
  if ($("#l-zones").checked) for (const z of op.zones) {
    const tot = Object.values(z.timing).reduce((a, b) => a + b, 0) || 1;
    zoneMarker(ctx, W, z, tot < SMALL_N ? `${z.timing["0-20s"]}/${tot} at 0-20s` : `${Math.round((100 * z.timing["0-20s"]) / tot)}% 0-20s`, `${z.engagements} duels · ${z.top_player}`);
  }
  legend("operator");
}
function timeBucket(t) { if (t == null) return null; if (t < 0) return "buy phase"; if (t < 20) return "0-20s"; if (t < 40) return "20-40s"; return "40s+"; }

function drawTimingOverlay(ctx, W) {
  const u = state.util; if (!u) return;
  for (const p of u.points) {
    const [x, y] = toPx(p.x, p.y, W); ctx.fillStyle = TB_COLOR[timeBucket(p.t)] || "#fff";
    ctx.globalAlpha = 0.8; ctx.beginPath(); ctx.arc(x, y, 2.4 * devicePixelRatio, 0, 7); ctx.fill(); ctx.globalAlpha = 1;
  }
  legend("timing");
}

function drawGeo(ctx, W) {
  const s = state.sil, dpr = uiScale(); if (!s) return;
  ctx.font = `700 ${11 * dpr}px ${FONT_UI}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const z of s.plant_zones || []) {
    const [x, y] = toPx(z.x, z.y, W);
    ctx.save(); ctx.translate(x, y); ctx.rotate(Math.PI / 4);
    ctx.fillStyle = "#06101b99"; ctx.fillRect(-7 * dpr, -7 * dpr, 14 * dpr, 14 * dpr);
    ctx.strokeStyle = "#ffffffcc"; ctx.lineWidth = 1.5 * dpr; ctx.strokeRect(-7 * dpr, -7 * dpr, 14 * dpr, 14 * dpr); ctx.restore();
    ctx.fillStyle = "#ffffff"; ctx.fillText(z.id.replace("Plant zone ", ""), x, y);
  }
  const spawn = (p, txt, col) => { if (!p) return; const [x, y] = toPx(p[0], p[1], W); ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, 12 * dpr, 0, 7); ctx.fill(); ctx.fillStyle = "#06101b"; ctx.font = `800 ${9.5 * dpr}px ${FONT_UI}`; ctx.fillText(txt, x, y + 0.5 * dpr); };
  spawn(s.def_spawn, "DEF", "#2dd4bf"); spawn(s.atk_spawn, "ATK", "#ff8a3d");
}

function legend(kind) {
  const L = $("#legend");
  const pin = `<div class="lg"><span class="pin-key" aria-hidden="true">1</span>numbered pin = tendency card with the same rank</div>`;
  if (kind === "utility") L.innerHTML = `<div class="lg lg-ramp"><span>Cast density</span><span class="ramp-ends">rare</span><span class="bar" aria-hidden="true"></span><span class="ramp-ends">frequent</span></div>
    <div class="lg">Cast origin; placeable utility lands at the caster</div><div class="lg">Zone % = share of rounds with a cast in that zone</div><div class="lg">&#9671; numbered = plant zone (learned from spike plants)</div>${pin}`;
  else L.innerHTML = `<div class="lg"><span>${kind === "operator" ? "Operator duels" : "Utility casts"} by round time</span></div>` + Object.entries(TB_COLOR).slice(kind === "operator" ? 1 : 0).map(([k, c]) => `<div class="lg"><i style="background:${c}"></i>${k}</div>`).join("")
    + (kind === "operator" ? `<div class="lg"><i class="hollow"></i>hollow = Op holder died</div><div class="lg">Heat = Op holder footprint</div>${pin}` : "");
}

function renderEvidence() {
  if (state.tab === "warroom") return renderWrEvidence();
  const s = (state.tab === "operator" ? state.op : state.util)?.sample; if (!s) return;
  const dr = s.date_range ? `${s.date_range[0].slice(0, 10)} → ${s.date_range[1].slice(0, 10)}` : "";
  const extra = state.tab === "operator" ? `<b>${state.op.engagements.length}</b> Op duels` : `<b>${state.util.casts}</b> casts`;
  $("#evidence").innerHTML = `n = <b>${s.series}</b> series · <b>${s.maps}</b> maps · <b>${s.rounds}</b> rounds · ${extra}${dr ? ` <span class="dates">· ${dr}</span>` : ""}`;
}

function renderBelow() {
  const B = $("#below");
  if (state.tab === "warroom") return renderWarroomPanel(B);
  if (state.tab === "operator") {
    const o = state.op; if (!o) return;
    const rate = (s) => { const r = o.rate[s]; if (!r.rounds) return ""; return `<div class="stat"><h4>Op rounds on ${s === "defender" ? "defense" : "attack"}</h4><div class="big">${r.op}/${r.rounds}</div><div class="sub">${r.pct}% · win ${r.win_with ?? "-"}% with vs ${r.win_without ?? "-"}% without · Odin ${r.odin}</div></div>`; };
    const holders = o.holders.map((h) => hbar(`${h.player} · ${PRETTY(h.agent)}`, h.share, `${h.rounds} rds`)).join("") || '<div class="sub">No Op rounds</div>';
    const tot = Object.values(o.kill_timing).reduce((a, b) => a + b, 0) || 1;
    const timing = Object.entries(o.kill_timing).filter(([k]) => k !== "buy phase").map(([k, v]) => hbar(k, (100 * v) / tot, `${v} duels`, TB_COLOR[k])).join("");
    const st = o.stance || {}; const stt = Object.values(st).reduce((a, b) => a + b, 0) || 1;
    const stance = ["aggressive", "standard", "passive"].map((k) => hbar(k, (100 * (st[k] || 0)) / stt, `${st[k] || 0}`)).join("");
    B.innerHTML = `<div class="statgrid">${rate("defender")}${rate("attacker")}
      <div class="stat"><h4>Who holds the Op</h4>${holders}<div class="sub">${PL(o.shifts, "holder change")} · ${PL(o.pickups, "pick-up")} · ${PL(o.opening_deaths, "opening death")} with Op</div></div>
      <div class="stat"><h4>When Op duels happen</h4>${timing}</div>
      <div class="stat"><h4>Defense stance (vs league)</h4>${stance}<div class="sub">aggressive = further forward than 70% of league defender kills on this map</div></div></div>`;
  } else {
    const u = state.util; if (!u) return;
    const zones = u.zones.slice(0, 6).map((z) => hbar(`${z.label} (${z.where}) · ${PRETTY(z.top_ability)}`, z.pct, `${z.rounds_with}/${z.rounds_total}`)).join("") || '<div class="sub">Pick one map to see zones</div>';
    const by = u.by_player.slice(0, 5).map((p) => hbar(`${p.player} · ${PRETTY(p.agent)}`, (100 * p.casts) / (u.casts || 1), `${p.casts}`)).join("");
    B.innerHTML = `<div class="statgrid"><div class="stat"><h4>Zones (rounds with a cast)</h4>${zones}</div><div class="stat"><h4>Who casts it</h4>${by}</div><div class="stat"><h4>Round timing (5 s bins)</h4>${timingBars(u.timing)}</div></div>`;
  }
}
function hbar(lab, pct, num, color) { return `<div class="hbar"><span class="lab" title="${esc(lab)}">${esc(lab)}</span><span class="track"><span class="fill" style="display:block;width:${Math.max(0, Math.min(100, pct))}%;${color ? "background:" + color : ""}"></span></span><span class="num">${num}</span></div>`; }
function timingBars(t) {
  if (!t.length) return '<div class="sub">-</div>';
  const max = Math.max(...t.map((x) => x[1]));
  return `<svg viewBox="0 0 270 80" width="100%" height="80" role="img" aria-label="cast timing">${t.map(([s, n]) => { const x = ((s + 30) / 135) * 260 + 5, h = (n / max) * 62; return `<rect x="${x}" y="${68 - h}" width="8" height="${h}" rx="2" fill="${TB_COLOR[timeBucket(s)]}"><title>${s}s: ${n}</title></rect>`; }).join("")}<line x1="${(30 / 135) * 260 + 5}" y1="0" x2="${(30 / 135) * 260 + 5}" y2="70" stroke="#8292a6" stroke-dasharray="3 3"/><text x="${(30 / 135) * 260 + 8}" y="78" fill="#9aabbf" font-size="9">barrier drop</text></svg>`;
}

/* ---------------- tooltip + map -> card linking ---------------- */
function hover(e) {
  if (!state.view) return;
  const cv = $("#map"), rect = cv.getBoundingClientRect(), W = cv.width;
  const px = ((e.clientX - rect.left) / rect.width) * W, py = ((e.clientY - rect.top) / rect.height) * W;
  const [x, y] = fromPx(px, py, W);
  $("#coords").textContent = `x ${(x / 100).toFixed(0)} m · y ${(y / 100).toFixed(0)} m`;
  const cards = state.cards?.map === state.map ? state.cards.cards : [];
  const near = cards.map((c, i) => (cardOnMap(c) ? [Math.hypot(c.zone.x - x, c.zone.y - y), i] : null)).filter((d) => d && d[0] < LINK_RADIUS).sort((a, b) => a[0] - b[0]).map((d) => d[1]);
  setLinked(near, true);
  cv.style.cursor = near.length ? "pointer" : "crosshair";
  const zones = state.tab === "operator" ? state.op?.zones || [] : state.util?.zones || [];
  const z = zones.find((z) => Math.hypot(z.x - x, z.y - y) < LINK_RADIUS);
  const tip = $("#tip");
  if (!z) { tip.hidden = true; return; }
  const tt = Object.entries(z.timing).map(([k, v]) => `${k}: ${v}`).join(" · ");
  const link = near.length ? `<br><span class="tip-link">Tendency #${near.map((i) => i + 1).join(", #")} · click to open</span>` : "";
  tip.innerHTML = (state.tab === "operator"
    ? `<b>Zone ${z.label} (${esc(z.where)})</b><br>${z.engagements} Op duels (${z.kills} kills, ${z.first_kills} opening)<br>${esc(z.top_player)} ${z.player_share}% · stance ${z.stance || "n/a"}<br><span class="tip-dim">${tt}</span>`
    : `<b>Zone ${z.label} (${esc(z.where)})</b><br>${z.rounds_with}/${z.rounds_total} rounds (${z.pct}%) · ${z.casts} casts<br>${PRETTY(z.top_ability)} by ${esc(z.top_player)} (${PRETTY(z.top_agent)}) ${z.player_share}%<br><span class="tip-dim">${tt}${z.median_t != null ? " · median " + Math.round(z.median_t) + "s" : ""}</span>`) + link;
  tip.hidden = false;
  const wrap = $("#plate").getBoundingClientRect();
  placeTip(e.clientX - wrap.left, e.clientY - wrap.top, wrap);
}

/* ---------------- coach brief: a printable one-page scouting report ---------------- */
function briefHTML(text) {
  const out = []; let list = false, first = true;
  const close = () => { if (list) { out.push("</ul>"); list = false; } };
  for (const raw of String(text).split("\n")) {
    const line = raw.trim().replace(/\*\*/g, "");
    if (!line) { close(); continue; }
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    if (bullet) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${esc(bullet[1])}</li>`); first = false; continue; }
    close();
    const head = line.replace(/^#+\s*/, "").replace(/:$/, "");
    const isHead = (head.length < 48 && head === head.toUpperCase() && /[A-Z]/.test(head)) || /^[A-Z][A-Z -]+(\s*\(.*\))?$/.test(head) || (!first && /^#/.test(line));
    if (isHead) out.push(`<h3>${esc(head)}</h3>`);
    else if (first) out.push(`<p class="lead">${esc(head)}</p>`);
    else out.push(`<p>${esc(line)}</p>`);
    first = false;
  }
  close();
  return out.join("");
}
function briefRow(c, i) {
  const { e, big, sub, ci } = evidenceParts(c);
  return `<div class="ev-row"><span class="rank">${i + 1}</span>
    <div class="ev-claim"><p><b>${esc(c.claim)}</b></p><p class="ev-counter">${esc(c.counter)}</p></div>
    <div class="ev-proof"><p class="ev-num"><b>${big}</b> ${esc(sub)}</p>${rangeBar(e)}
      <p class="ev-meta">${[ci, e.baseline ? `league ${Math.round(e.baseline.pct)}% (${e.lift > 0 ? "+" : ""}${Math.round(e.lift)} pts)` : "", `${c.confidence} confidence`, c.small_sample ? "small sample" : "", c.trend && TREND_LABEL[c.trend.status] ? TREND_LABEL[c.trend.status] : ""].filter(Boolean).join(" · ")}</p></div></div>`;
}
async function openBrief() {
  const d = $("#brief"), cards = state.cards?.cards || [];
  const t = teamInfo(scoutedTeam()), our = teamInfo(state.our), s = state.util?.sample;
  $("#brief-text").innerHTML = `<p class="lead">Generating brief from the scouting cards...</p>`; $("#brief-engine").textContent = "";
  $("#brief-title").textContent = state.mode === "self" ? "Self-scout brief" : `Pre-match brief · ${PRETTY(state.map)}`;
  const synthetic = state.meta.source === "synthetic";
  $("#brief-meta").textContent = `${t ? t.name : ""}${state.mode === "opponent" && our ? ` · prepared for ${our.name}` : ""} · ${synthetic ? "SYNTHETIC DEMO DATA, not real matches" : "official GRID data"}`;
  $("#brief-facts").innerHTML = s ? [["Series", s.series], ["Maps", s.maps], ["Rounds", s.rounds], ["Sample", s.date_range ? `${s.date_range[0].slice(0, 10)} to ${s.date_range[1].slice(0, 10)}` : "-"]]
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("") : "";
  try { $("#brief-map").src = $("#map").toDataURL("image/png"); } catch (e) { $("#brief-map").removeAttribute("src"); }
  $("#brief-map").alt = `${PRETTY(state.map)} heatmap as currently filtered`;
  $("#brief-pins").innerHTML = $$("#pins .pin:not(.off)").map((p) => `<span class="pin ${p.classList.contains("attacker") ? "attacker" : "defender"}" style="left:${p.style.left};top:${p.style.top}">${p.textContent}</span>`).join("");
  $("#brief-cap").textContent = `${$("#plate-view").textContent}. Numbered pins match the evidence rows below.`;
  $("#brief-cards").innerHTML = cards.map(briefRow).join("") || `<p>No tendency passes the evidence threshold on this map.</p>`;
  if (!d.open) d.showModal();
  d.scrollTop = 0;
  try {
    const r = await api("/api/brief", { ...baseParams(), mode: state.mode, our: state.our }, { method: "POST" });
    $("#brief-text").innerHTML = briefHTML(r.text);
    $("#brief-engine").textContent = r.engine === "deterministic" ? `deterministic engine${r.reason ? " (" + r.reason + ")" : ""}` : `written by ${r.engine}`;
  } catch (e) { $("#brief-text").innerHTML = `<p class="lead">The brief could not be generated: ${esc(e.message)}. The evidence rows below are still valid.</p>`; }
}

/* ---------------- War room: opponent IGL simulator ----------------
   Chips and questions go to /api/igl/ask. The map animates the predicted setup (site odds,
   utility arcs from spawn, Operator spots); the answer, the odds and the cited rounds sit below. */
const WR_PRESETS = [
  { q: "They're on an eco after losing pistol. What do they do on attack?", c: { side: "attacker", economy: "eco", previous_round: "lost", target: "setup" } },
  { q: "If we stack Site 2 early, where does their Operator go on defense?", c: { side: "defender", other_team_early_utility: "Site 2", target: "operator" } },
  { q: "Full buy after a won round on defense: where is the setup?", c: { side: "defender", economy: "full-buy", previous_round: "won", target: "setup" } },
];
const WR_ECON = [["", "Any"], ["pistol", "Pistol"], ["eco", "Eco"], ["half-buy", "Half-buy"], ["full-buy", "Full buy"]];
const WR_PREV = [["", "Any"], ["won", "Won last"], ["lost", "Lost last"], ["first", "First of half"]];
const WR_EASE = (t) => 1 - Math.pow(1 - t, 3);

function wrKey() { return `${scoutedTeam()}|${state.map}`; }
function wrSideColor() { return state.wr.chosen.side === "attacker" ? "#ff8a3d" : "#2dd4bf"; }

function wrSwitch() {
  const v = state.wr.view;
  return `<div class="wr-switch" role="group" aria-label="War room mode">
    <button type="button" data-view="ask" aria-pressed="${v === "ask"}" class="${v === "ask" ? "on" : ""}"><b>Before the match</b><small>ask the IGL a what-if</small></button>
    <button type="button" data-view="timeout" aria-pressed="${v === "timeout"}" class="${v === "timeout" ? "on" : ""}"><b>Timeout</b><small>live read from the game so far</small></button></div>`;
}
function bindWrSwitch(B) {
  B.querySelector(".wr-switch").onclick = (e) => {
    const b = e.target.closest("button[data-view]"); if (!b || b.dataset.view === state.wr.view) return;
    state.wr.view = b.dataset.view; draw();
    if (state.wr.view === "timeout") toAsk(); else wrAnimate();
  };
}

function renderWarroomPanel(B) {
  const wr = state.wr;
  if (wr.view === "timeout") return renderTimeoutPanel(B);
  if (wr.key !== wrKey() || !B.querySelector(".wr-askv")) {
    const fresh = wr.key !== wrKey();
    wr.key = wrKey();
    if (fresh) { wr.res = null; wr.opts = null; wr.chosen.other_team_early_utility = ""; }
    B.innerHTML = `<section class="wr wr-askv" aria-label="War room: opponent IGL simulator">${wrSwitch()}
      <div class="wr-head">
        <div><p class="wr-kicker">Opponent IGL simulator</p><h3>What do they do next round?</h3></div>
        <p class="wr-how">A Bayesian back-off model over map, side, economy and the previous round predicts the play; ${"Claude"} answers with the model's numbers and the rounds behind them.</p>
      </div>
      <form class="wr-ask" id="wr-form" autocomplete="off">
        <label class="sr-only" for="wr-q">Ask the opponent IGL</label>
        <input id="wr-q" maxlength="400" placeholder="Ask like a coach: “They're on an eco after losing pistol, what do they do?”">
        <button class="primary wr-go" id="wr-go" type="submit"><span>Ask the IGL</span></button>
      </form>
      <div class="wr-presets" id="wr-presets">${WR_PRESETS.map((p, i) => `<button type="button" data-i="${i}">${esc(p.q)}</button>`).join("")}</div>
      <div class="wr-scn" id="wr-scn"></div>
      <div class="wr-grid">
        <article class="wr-answer" id="wr-answer" aria-live="polite"></article>
        <div class="wr-odds" id="wr-odds"></div>
      </div>
      <div class="wr-rounds" id="wr-rounds"></div>
    </section>`;
    bindWrSwitch(B);
    $("#wr-form").onsubmit = (e) => {
      e.preventDefault(); const q = $("#wr-q").value.trim(); if (!q) return;
      wr.chosen = { side: wr.chosen.side, economy: "", previous_round: "", other_team_early_utility: "", target: "" }; // the words drive the rest
      wrAsk(q);
    };
    $("#wr-presets").onclick = (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const p = WR_PRESETS[+b.dataset.i]; $("#wr-q").value = p.q;
      const sites = wr.opts?.sites || [];
      wr.chosen = { side: "defender", economy: "", previous_round: "", other_team_early_utility: "", target: "setup", ...p.c };
      if (wr.chosen.other_team_early_utility && !sites.includes(wr.chosen.other_team_early_utility)) wr.chosen.other_team_early_utility = "";
      wrAsk(p.q);
    };
    wrLoad(fresh);
  }
}

async function wrLoad(fresh) {
  const wr = state.wr;
  try {
    if (!wr.opts) wr.opts = await api("/api/igl/options", { team: scoutedTeam(), map: state.map });
  } catch (e) { $("#wr-answer").innerHTML = `<p class="wr-err">Could not load the simulator: ${esc(e.message)}</p>`; return; }
  wrRenderScenario();
  if (fresh || !wr.res) wrAsk("");
  else wrRenderResult();
}

function wrRenderScenario() {
  const wr = state.wr, c = wr.chosen, o = wr.opts; if (!o || !$("#wr-scn")) return;
  const cnt = o.counts[c.side] || { rounds: 0, economy: {}, previous_round: {} };
  const row = (label, key, items, counts) => `<div class="wr-row"><span class="wr-lab">${label}</span><div class="wr-seg" role="group" aria-label="${label}">${items.map(([v, t]) => {
    const n = v && counts ? counts[v] ?? 0 : null, on = (c[key] || "") === v;
    return `<button type="button" data-k="${key}" data-v="${v}" class="${on ? "on" : ""}${n === 0 ? " zero" : ""}" aria-pressed="${on}">${esc(t)}${n != null ? `<small>${n}</small>` : ""}</button>`;
  }).join("")}</div></div>`;
  $("#wr-scn").innerHTML =
    row("They play", "side", [["attacker", "Attack"], ["defender", "Defense"]], null)
    + row("Their buy", "economy", WR_ECON, cnt.economy)
    + row("Last round", "previous_round", WR_PREV, cnt.previous_round)
    + row("We stack", "other_team_early_utility", [["", "No info"], ...o.sites.map((s) => [s, s]), ["spread", "Spread"]], null)
    + row("Predict", "target", [["setup", c.side === "attacker" ? "Site hit" : "Setup + Op"], ["site", "Site only"], ["operator", "Operator"]], null)
    + `<p class="wr-n">${cnt.rounds} ${c.side === "attacker" ? "attack" : "defense"} rounds of this team on ${PRETTY(state.map)} · small numbers = rounds in that bucket</p>`;
  $("#wr-scn").onclick = (e) => {
    const b = e.target.closest("button[data-k]"); if (!b) return;
    wr.chosen[b.dataset.k] = b.dataset.v; wrRenderScenario(); wrAsk("");
  };
}

async function wrAsk(question) {
  const wr = state.wr, seq = ++wr.seq;
  const body = { team: scoutedTeam(), map: state.map, question, ...wr.chosen };
  // 1) instant: deterministic model, so the map animates right away
  try {
    const quick = await api("/api/igl/ask", {}, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...body, llm: false }) });
    if (seq !== wr.seq) return;
    wr.res = quick; wr.busy = !!(question && wr.opts?.llm);
    wrApplyScenario(quick.scenario); wrRenderResult(); wrAnimate();
  } catch (e) { $("#wr-answer").innerHTML = `<p class="wr-err">${esc(e.message)}</p>`; return; }
  if (!wr.busy) return;
  // 2) the agent: Claude reads the model through its tools and cites rounds
  try {
    const full = await api("/api/igl/ask", {}, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...body, ...wr.chosen }) });
    if (seq !== wr.seq) return;
    wr.res = full; wr.busy = false; wrRenderResult(); renderWrPins();
  } catch (e) { if (seq === wr.seq) { wr.busy = false; wrRenderResult(); } }
}
function wrApplyScenario(s) {
  const c = state.wr.chosen;
  for (const k of Object.keys(c)) c[k] = s[k] || "";
  wrRenderScenario();
}

function wrAnimate() {
  const wr = state.wr;
  cancelAnimationFrame(wr.anim);
  if (REDUCED.matches) { wr.prog = 1; draw(); return; }
  const t0 = performance.now(), dur = 1500;
  wr.prog = 0; draw();
  const step = (now) => {
    wr.prog = Math.min(1, (now - t0) / dur);
    paint();
    if (wr.prog < 1) wr.anim = requestAnimationFrame(step); else draw();
  };
  wr.anim = requestAnimationFrame(step);
}

/* map: site odds glow, utility arcs from spawn, Operator crosshairs */
function drawWarroom(ctx, W) {
  if (state.wr.view === "timeout") return drawTimeout(ctx, W);
  const sc = state.wr.res?.scene; const L = $("#legend");
  L.innerHTML = `<div class="lg"><i style="background:${wrSideColor()}"></i>site glow = probability of the predicted play</div>
    <div class="lg"><span class="lg-arc"></span>arc = utility from spawn (share of matching rounds)</div>
    <div class="lg"><span class="lg-op">+</span>Operator spot (duels in matching rounds)</div>`;
  if (!sc) return;
  const dpr = uiScale(), P = state.wr.prog, col = wrSideColor();
  // veil so the prediction reads first
  ctx.fillStyle = "rgba(5,9,15,.38)"; ctx.fillRect(0, 0, W, W);
  const sites = (sc.site.classes || []).filter((c) => c.x != null);
  const sp = Math.min(1, P / 0.45), e = WR_EASE(sp);
  for (const c of sites) {
    const [x, y] = toPx(c.x, c.y, W);
    const r = (1400 / state.view.s) * W * (0.35 + 0.9 * Math.sqrt(c.p)) * e;
    const g = ctx.createRadialGradient(x, y, 0, x, y, Math.max(1, r));
    g.addColorStop(0, col + Math.round(40 + 160 * c.p).toString(16).padStart(2, "0"));
    g.addColorStop(1, col + "00");
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, Math.max(1, r), 0, 7); ctx.fill();
    ctx.strokeStyle = col; ctx.globalAlpha = 0.35 + 0.65 * c.p; ctx.lineWidth = 1.5 * dpr;
    ctx.setLineDash([4 * dpr, 4 * dpr]); ctx.beginPath(); ctx.arc(x, y, Math.max(1, r * 0.62), -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * c.p * e); ctx.stroke();
    ctx.setLineDash([]); ctx.globalAlpha = 1;
  }
  // utility arcs, staggered
  const spawn = sc.spawn;
  (sc.utility || []).forEach((z, i) => {
    const local = Math.max(0, Math.min(1, (P - 0.18 - i * 0.1) / 0.45)); if (local <= 0) return;
    const [x1, y1] = toPx(z.x, z.y, W), c2 = CLASS_COLOR[z.cls] || "#fff";
    if (spawn) {
      const [x0, y0] = toPx(spawn[0], spawn[1], W);
      const mx = (x0 + x1) / 2, my = (y0 + y1) / 2, dx = x1 - x0, dy = y1 - y0, d = Math.hypot(dx, dy) || 1;
      const cx = mx - (dy / d) * d * 0.22, cy = my + (dx / d) * d * 0.22;
      const t = WR_EASE(local), n = 28;
      ctx.lineWidth = (1 + 2.2 * z.pct / 100) * dpr; ctx.strokeStyle = c2; ctx.globalAlpha = 0.25 + 0.6 * z.pct / 100;
      ctx.setLineDash([6 * dpr, 5 * dpr]); ctx.beginPath();
      for (let k = 0; k <= n * t; k++) { const u = k / n, a = (1 - u) * (1 - u), b = 2 * (1 - u) * u, cc = u * u; const px = a * x0 + b * cx + cc * x1, py = a * y0 + b * cy + cc * y1; k ? ctx.lineTo(px, py) : ctx.moveTo(px, py); }
      ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
      if (t < 1) return;
    }
    ctx.fillStyle = c2; ctx.beginPath(); ctx.arc(x1, y1, 5 * dpr, 0, 7); ctx.fill();
    ctx.strokeStyle = "#06101b"; ctx.lineWidth = 2 * dpr; ctx.stroke();
    const label = `${z.label} ${PRETTY(z.ability)} ${z.pct}%`;
    ctx.font = `700 ${11 * dpr}px ${FONT_UI}`; const tw = ctx.measureText(label).width + 12 * dpr;
    const bx = Math.max(2, Math.min(W - tw - 2, x1 + 8 * dpr)), by = y1 - 22 * dpr;
    ctx.fillStyle = "#06101be8"; roundRect(ctx, bx, by, tw, 18 * dpr, 5 * dpr); ctx.fill();
    ctx.strokeStyle = c2 + "aa"; ctx.lineWidth = 1 * dpr; ctx.stroke();
    ctx.fillStyle = "#e8eef6"; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillText(label, bx + 6 * dpr, by + 9.5 * dpr);
  });
  // Operator spots
  if (P > 0.7) (sc.op_zones || []).slice(0, 2).forEach((z) => {
    const [x, y] = toPx(z.x, z.y, W), r = 11 * dpr;
    ctx.strokeStyle = "#f5c451"; ctx.lineWidth = 2 * dpr; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x - r * 1.6, y); ctx.lineTo(x - r * 0.5, y); ctx.moveTo(x + r * 0.5, y); ctx.lineTo(x + r * 1.6, y);
    ctx.moveTo(x, y - r * 1.6); ctx.lineTo(x, y - r * 0.5); ctx.moveTo(x, y + r * 0.5); ctx.lineTo(x, y + r * 1.6); ctx.stroke();
    const label = `OP ${z.player} · ${z.duels} duels`;
    ctx.font = `700 ${10.5 * dpr}px ${FONT_MONO}`; const tw = ctx.measureText(label).width + 12 * dpr;
    const bx = Math.max(2, Math.min(W - tw - 2, x - tw / 2)), by = y + r * 1.8;
    ctx.fillStyle = "#1d1606ee"; roundRect(ctx, bx, by, tw, 18 * dpr, 5 * dpr); ctx.fill();
    ctx.fillStyle = "#f5c451"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(label, bx + tw / 2, by + 9.5 * dpr);
  });
}

/* crisp DOM labels for the site odds (they also carry k/n for screen readers) */
function renderWrPins() {
  const box = $("#wr-pins"); if (!box) return;
  if (state.tab === "warroom" && state.wr.view === "timeout") return renderToPins(box);
  const sc = state.wr.res?.scene;
  if (state.tab !== "warroom" || !sc || !state.view) { box.innerHTML = ""; box.dataset.html = ""; return; }
  const cls = sc.site.classes || [], top = cls[0];
  const side = state.wr.chosen.side;
  const pins = cls.filter((c) => c.x != null).map((c) => {
    const [x, y] = toPx(c.x, c.y, 100);
    return `<div class="wr-site ${side}${c === top ? " top" : ""}" style="left:${x.toFixed(2)}%;top:${y.toFixed(2)}%">
      <b>${c.pct}%</b><span>${esc(c.label)}</span><small>${c.k}/${c.n}</small></div>`;
  }).join("");
  const off = cls.filter((c) => c.x == null && (c.pct >= 1 || c === top)).map((c) => `<span class="${c === top ? "top" : ""}">${esc(c.label)} <b>${c.pct}%</b> <small>${c.k}/${c.n}</small></span>`).join("");
  const op = (sc.operator.classes || []).find((c) => c.label === "Operator");
  const html = pins + `<div class="wr-offmap">${off}${op ? `<span class="op">Operator <b>${op.pct}%</b> <small>${op.k}/${op.n}</small></span>` : ""}</div>`;
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; } // no re-animation on redraw
}

function renderWrEvidence() {
  if (state.wr.view === "timeout") return renderToEvidence();
  const r = state.wr.res;
  if (!r) { $("#evidence").innerHTML = ""; return; }
  const s = r.scene.site, d = r.scene.drawn_from;
  $("#evidence").innerHTML = `matching rounds <b>${s.n}</b> · confidence <b>${s.confidence}</b> · map drawn from <b>${d.n}</b> rds`;
}

function wrAnswerHTML(text) {
  const lines = String(text).split("\n").map((l) => l.trim().replace(/\*\*/g, "")).filter(Boolean);
  const ids = new Set(state.wr.res?.cited || []);
  const fmt = (t) => esc(t).replace(/\b[\w.]+-m\d+-r\d+\b/g, (m) => ids.has(m) ? `<a href="#wr-r-${m}" class="rid">${m}</a>` : `<span class="rid unknown" title="not a round in this data">${m}</span>`);
  let out = "", list = false;
  for (const l of lines) {
    const call = l.match(/^CALL:\s*(.*)$/i), counter = l.match(/^COUNTER:\s*(.*)$/i), b = l.match(/^[-*•]\s+(.*)$/);
    if (!b && list) { out += "</ul>"; list = false; }
    if (call) out += `<p class="wr-call"><span>Call</span>${fmt(call[1])}</p>`;
    else if (counter) out += `<p class="wr-counter"><span>Counter</span>${fmt(counter[1])}</p>`;
    else if (b) { if (!list) { out += "<ul>"; list = true; } out += `<li>${fmt(b[1])}</li>`; }
    else out += `<p>${fmt(l)}</p>`;
  }
  return out + (list ? "</ul>" : "");
}

function wrRenderResult() {
  const wr = state.wr, r = wr.res; if (!r || !$("#wr-answer")) return;
  const eng = r.engine === "deterministic"
    ? `<span class="wr-eng det">Model only${r.reason ? ` · ${esc(r.reason)}` : ""}</span>`
    : `<span class="wr-eng ai">${esc(r.engine.replace(/^claude-(\w+)-(\d+)-(\d+)$/, (m, f, a, b) => `Claude ${f[0].toUpperCase() + f.slice(1)} ${a}.${b}`))} · ${r.turns} tool turn${r.turns === 1 ? "" : "s"} · ${r.trace.length} tool calls · ${r.cached ? "cached, $0" : "$" + r.cost_usd.toFixed(3)}</span>`;
  const thinking = wr.busy ? `<div class="wr-think"><i></i><i></i><i></i><span>Claude is querying the model and pulling the rounds (max ${wr.opts?.max_turns || 10} tool turns)...</span></div>` : "";
  $("#wr-answer").innerHTML = `<header>${eng}${r.question ? `<q>${esc(r.question)}</q>` : ""}</header>${thinking}<div class="wr-text${wr.busy ? " dim" : ""}">${wrAnswerHTML(r.answer)}</div>`;
  // odds with interval bands + the back-off ladder
  const sc = r.scene, s = sc.site;
  const bar = (c, color) => `<div class="wr-bar"><span class="lab">${esc(c.label)}</span><span class="trk"><i class="ci" style="left:${c.ci[0]}%;width:${Math.max(1, c.ci[1] - c.ci[0])}%"></i><i class="pt" style="width:${c.pct}%;background:${color}"></i></span><span class="num"><b>${c.pct}%</b> ${c.k}/${c.n}</span></div>`;
  const col = wrSideColor();
  const ladder = s.levels.map((lv) => `<li class="${lv.n >= 12 ? "ok" : lv.n ? "thin" : "none"}"><span>${esc(lv.level)}</span><b>n=${lv.n}</b>${lv.top ? `<em>${esc(lv.top)} ${lv.k}/${lv.n}</em>` : "<em>no rounds</em>"}</li>`).join("");
  const nb = s.naive_baseline;
  $("#wr-odds").innerHTML = `<h4>${wr.chosen.side === "attacker" ? "Where they hit" : "Where the setup is"}</h4>${s.classes.slice(0, 4).map((c) => bar(c, col)).join("")}
    <h4>Operator</h4>${sc.operator.classes.filter((c) => c.label === "Operator").map((c) => bar(c, "#f5c451")).join("")}
    ${s.thin ? `<p class="wr-thin">Thin sample: ${s.n} matching round${s.n === 1 ? "" : "s"}. The odds lean on the broader levels below.</p>` : ""}
    <h4>How the model backs off <small>each level is the prior of the next</small></h4><ol class="wr-ladder">${ladder}</ol>
    ${nb ? `<p class="wr-nb">Naive baseline (their most frequent play here): <b>${esc(nb.label)}</b> ${nb.k}/${nb.n}</p>` : ""}`;
  const rows = r.examples || [];
  $("#wr-rounds").innerHTML = rows.length ? `<h4>Rounds behind this call <small>${r.cited.length ? `${r.cited.length} cited by the answer, then the most recent matching rounds` : "most recent matching rounds"}</small></h4>
    <div class="wr-table" role="table"><div class="wr-tr th" role="row"><span>Round</span><span>Date</span><span>Vs</span><span>Score</span><span>Buy</span><span>Last</span><span>Play</span><span>Op</span><span>Result</span></div>
    ${rows.map((x) => `<div class="wr-tr${r.cited.includes(x.id) ? " cited" : ""}" role="row" id="wr-r-${esc(x.id)}"><span class="mono">${esc(x.id)}</span><span>${esc(x.date)}</span><span>${esc(x.vs)}</span><span class="mono">${esc(x.score_before)}</span><span>${esc(x.economy || "?")}</span><span>${esc(x.previous_round)}</span><span><b>${esc(x.play)}</b></span><span>${x.operator ? esc(x.operator) : "-"}</span><span class="res ${x.result}">${esc(x.result)}</span></div>`).join("")}</div>`
    : `<p class="wr-n">No past round matches this exact context.</p>`;
  renderWrEvidence();
}


/* ---------------- War room: timeout read ----------------
   The coach rebuilds the game so far (their calls on this side, won or lost) and the v2 in-match
   model reads their next call: calibrated odds, why, what flips it if they win or lose this round,
   and how often reads at this confidence were right on the unseen 20% of rounds. */
const TO_ECON = [["pistol", "Pistol"], ["eco", "Eco"], ["half-buy", "Half-buy"], ["full-buy", "Full buy"]];
const TO_SHORT = (l) => String(l).replace(/Site (\d)/, "S$1").replace(" + Operator", " + Op").replace("no setup", "No setup").replace("no plant", "No plant");
const TO_GROUP_HELP = {
  "This game so far": "their calls and results earlier in this game",
  "Season habit": "what they usually do here (recent rounds weigh more)",
  "Buy and score": "their buy, the score and last round's result",
  "Our last round": "where we went last round and whether it worked",
};
function toKey() { return `${scoutedTeam()}|${state.map}`; }
function toSideColor() { return state.to.side === "attacker" ? "#ff8a3d" : "#2dd4bf"; }

function renderTimeoutPanel(B) {
  const to = state.to;
  if (to.key !== toKey()) { to.key = toKey(); to.game = []; to.opp = null; to.pick = null; to.res = null; }
  if (!B.querySelector(".wr-tov")) {
    B.innerHTML = `<section class="wr wr-tov" aria-label="War room: timeout read">${wrSwitch()}
      <div class="wr-head">
        <div><p class="wr-kicker">Timeout · in-match read</p><h3>Their next call, from the game so far</h3></div>
        <p class="wr-how" id="to-how">A calibrated model reads their season habits and everything that already happened in this game. Add their rounds on this side as they happen.</p>
      </div>
      <div class="to-grid">
        <div class="to-build" id="to-build"></div>
        <div class="to-read" id="to-read" aria-live="polite"></div>
      </div>
      <div class="to-card" id="to-card"></div>
    </section>`;
    bindWrSwitch(B);
    $("#to-build").onclick = toBuildClick;
    to.shown = null;
  }
  if (to.shown !== to.res || !to.res) { toRenderBuild(); toRenderRead(); toRenderCard(); to.shown = to.res; } // redraws (resize, hover) must not replay the animations
  if (!to.res) toAsk();
  if (!to.card) toLoadCard();
}

function toCalls(theirs) { const r = state.to.res; return (theirs ? r?.classes_theirs : r?.classes_mine) || []; }
function toRenderBuild() {
  const to = state.to, el = $("#to-build"); if (!el) return;
  const seg = (k, items, cur) => `<div class="wr-seg" role="group">${items.map(([v, t]) => `<button type="button" data-k="${k}" data-v="${v}" class="${cur === v ? "on" : ""}" aria-pressed="${cur === v}">${esc(t)}</button>`).join("")}</div>`;
  const chip = (x, i, kind) => `<li class="to-chip ${x.won ? "w" : "l"}"><span class="n">${kind === "opp" ? "us" : "R" + (i + 1)}</span><b>${esc(TO_SHORT(x.call))}</b><em>${x.won ? "won" : "lost"}</em><button type="button" data-del="${kind}" data-i="${i}" aria-label="Remove ${kind === "opp" ? "our last round" : "round " + (i + 1)}">&times;</button></li>`;
  const calls = toCalls(false), ours = toCalls(true);
  const pickRow = to.pick
    ? `<div class="to-result"><span>${esc(to.pick.kind === "opp" ? "We went" : "They played")} <b>${esc(to.pick.call)}</b> and</span>
        <button type="button" class="to-w" data-won="1">won</button><button type="button" class="to-l" data-won="0">lost</button>
        <button type="button" class="to-x" data-cancel="1" aria-label="Cancel">cancel</button></div>`
    : "";
  el.innerHTML = `
    <div class="wr-row"><span class="wr-lab">They play</span>${seg("side", [["attacker", "Attack"], ["defender", "Defense"]], to.side)}</div>
    <div class="wr-row"><span class="wr-lab">Their buy</span>${seg("economy", TO_ECON, to.economy)}</div>
    <div class="to-strip-h"><span>Their rounds on ${to.side === "attacker" ? "attack" : "defense"} this half</span>${to.game.length ? `<button type="button" class="to-clear" data-clear="1">clear</button>` : ""}</div>
    <ol class="to-strip">${to.game.map((x, i) => chip(x, i, "game")).join("") || `<li class="to-empty">No rounds yet: the read uses their season habits only.</li>`}</ol>
    <div class="to-add"><span class="to-add-l">Add their round</span><div class="to-calls">${calls.map((c) => `<button type="button" data-call="${esc(c)}" data-kind="game" class="${to.pick && to.pick.kind === "game" && to.pick.call === c ? "on" : ""}">${esc(TO_SHORT(c))}</button>`).join("")}</div></div>
    <div class="to-add"><span class="to-add-l">Our last round <small>optional</small></span>${to.opp ? `<ol class="to-strip">${chip(to.opp, 0, "opp")}</ol>` : `<div class="to-calls">${ours.map((c) => `<button type="button" data-call="${esc(c)}" data-kind="opp" class="${to.pick && to.pick.kind === "opp" && to.pick.call === c ? "on" : ""}">${esc(TO_SHORT(c))}</button>`).join("")}</div>`}</div>
    ${pickRow}
    <div class="to-presets"><span>Try</span>${toPresets().map((p, i) => `<button type="button" data-preset="${i}">${esc(p.label)}</button>`).join("")}</div>`;
}
function toPresets() {
  const calls = toCalls(false); if (!calls.length) return [];
  const def = state.to.side === "defender";
  const a = calls.find((c) => /Site 2/.test(c) && (!def || /Operator/.test(c))) || calls[0];
  const b = calls.find((c) => /Site 1/.test(c) && !/Operator/.test(c)) || calls[1] || calls[0];
  return [
    { label: `${TO_SHORT(a)} twice, lost both`, game: [{ call: b, won: true }, { call: a, won: false }, { call: a, won: false }] },
    { label: `${TO_SHORT(b)} three times, won all`, game: [{ call: b, won: true }, { call: b, won: true }, { call: b, won: true }] },
  ];
}
function toBuildClick(e) {
  const to = state.to, b = e.target.closest("button"); if (!b) return;
  if (b.dataset.k) { to[b.dataset.k] = b.dataset.v; if (b.dataset.k === "side") { to.game = []; to.opp = null; to.pick = null; to.res = null; draw(); } toAsk(); return; }
  if (b.dataset.call) { to.pick = { call: b.dataset.call, kind: b.dataset.kind }; toRenderBuild(); el$focus(".to-w"); return; }
  if (b.dataset.won != null && to.pick) {
    const x = { call: to.pick.call, won: b.dataset.won === "1" };
    if (to.pick.kind === "opp") to.opp = x; else to.game = [...to.game, x].slice(-12);
    to.pick = null; toAsk(); return;
  }
  if (b.dataset.cancel) { to.pick = null; toRenderBuild(); return; }
  if (b.dataset.del) { if (b.dataset.del === "opp") to.opp = null; else to.game = to.game.filter((_, i) => i !== +b.dataset.i); toAsk(); return; }
  if (b.dataset.clear) { to.game = []; to.opp = null; toAsk(); return; }
  if (b.dataset.preset != null) { const p = toPresets()[+b.dataset.preset]; to.game = p.game.slice(); to.pick = null; toAsk(); }
}
function el$focus(sel) { const el = $(sel); if (el) el.focus(); }

async function toAsk() {
  const to = state.to, seq = ++to.seq;
  const body = { team: scoutedTeam(), our: state.mode === "self" ? "" : state.our, map: state.map, side: to.side, economy: to.economy,
                 game: to.game, opp_game: to.opp ? [to.opp] : [] };
  try {
    const r = await api("/api/igl/timeout", {}, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (seq !== to.seq) return;
    const prevTop = to.res?.read?.classes?.[0]?.label;
    to.res = r; to.flip = prevTop && prevTop !== r.read.classes[0]?.label;
  } catch (e) { const el = $("#to-read"); if (el) el.innerHTML = `<p class="wr-err">${esc(e.message)}</p>`; return; }
  toRenderBuild(); toRenderRead(); to.shown = to.res; wrAnimate();
}

async function toLoadCard() {
  const to = state.to;
  try {
    const c = await api("/api/igl/card");
    if (c.pending) { clearTimeout(to.poll); to.poll = setTimeout(toLoadCard, 3000); return; }
    to.card = c; toRenderCard();
    if (to.res && !to.res.trust) toAsk();
  } catch (e) { /* the read still works without the card */ }
}

function toPct(v) { return v == null ? "-" : `${v}%`; }
function toRenderRead() {
  const el = $("#to-read"), r = state.to.res; if (!el) return;
  if (!r) { el.innerHTML = `<div class="to-skel"></div>`; return; }
  const rd = r.read, top = rd.classes[0]; if (!top) { el.innerHTML = `<p class="wr-n">No rounds on this map and side.</p>`; return; }
  const col = toSideColor(), t = r.trust;
  const mode = rd.mode === "inmatch" ? `<span class="to-mode live">in-match model · ${r.game.length + (r.opp_game.length ? 1 : 0)} round${r.game.length + r.opp_game.length === 1 ? "" : "s"} of this game</span>` : `<span class="to-mode">pre-match model · add rounds for the in-match read</span>`;
  const others = rd.classes.slice(0, 5).map((c, i) => `<div class="to-bar${i ? "" : " top"}"><span class="lab">${esc(c.label)}</span><span class="trk"><i class="pt" style="width:${c.pct}%;background:${col}"></i><i class="hb" style="left:${c.baseline_pct}%" title="season habit ${c.baseline_pct}%"></i></span><span class="num"><b>${c.pct}%</b> <small>habit ${c.baseline_pct}%</small></span></div>`).join("");
  const why = rd.why.filter((w) => Math.abs(w.logit) >= 0.02).slice(0, 4);
  const wmax = Math.max(0.5, ...why.map((w) => Math.abs(w.logit)));
  const whyHTML = why.map((w) => `<div class="to-why"><span class="lab">${esc(w.group)}<small>${esc(TO_GROUP_HELP[w.group] || "")}</small></span><span class="dv"><i class="${w.logit >= 0 ? "pos" : "neg"}" style="width:${(50 * Math.abs(w.logit)) / wmax}%"></i></span><span class="num">${w.logit >= 0 ? "+" : "−"}${Math.abs(w.logit).toFixed(2)}</span></div>`).join("");
  const br = r.branches.map((b) => { const c = b.classes[0]; return `<div class="to-branch ${b.won ? "w" : "l"}${b.changed ? " flip" : ""}"><span class="if">${b.won ? "If they win it" : "If they lose it"}</span><b>${esc(c.label)}</b><span class="p">${c.pct}%</span>${b.changed ? `<em>call changes</em>` : `<em>same call</em>`}<small>${b.classes.slice(1, 3).map((x) => `${esc(TO_SHORT(x.label))} ${x.pct}%`).join(" · ")}</small></div>`; }).join("");
  const rel = t ? toRelSVG(t) : "";
  const trust = t && t.n ? `<p class="to-trust"><b>${t.hit}%</b> of reads in the ${t.bin} band came true <small>they said ${t.said}% on average · ${t.n} unseen rounds (${rd.mode === "inmatch" ? "in-match" : "pre-match"} hold-out)</small></p>`
    : r.card_pending || !t ? `<p class="to-trust dim">Calibration check loading...</p>` : `<p class="to-trust dim">No unseen rounds at this confidence.</p>`;
  el.innerHTML = `${mode}
    <div class="to-call${state.to.flip ? " flipped" : ""}"><span class="k">Next ${state.to.side === "attacker" ? "attack" : "defense"}</span><b style="--c:${col}">${esc(top.label)}</b><span class="big" data-to="${top.pct}">${top.pct}<i>%</i></span></div>
    <div class="to-trustrow">${rel}${trust}</div>
    <div class="to-bars">${others}</div>
    <h4>Why this call <small>push toward ${esc(TO_SHORT(top.label))}, in log-odds</small></h4><div class="to-whys">${whyHTML || `<p class="wr-n">Their season habit alone.</p>`}</div>
    <h4>And after this round <small>if they play ${esc(TO_SHORT(top.label))}</small></h4><div class="to-branches">${br}</div>`;
  const big = el.querySelector(".big");
  if (big && !REDUCED.matches && !document.hidden) {
    const to = +big.dataset.to, t0 = performance.now();
    const step = (n) => { const k = Math.min(1, (n - t0) / 650); big.firstChild.nodeValue = Math.round(to * WR_EASE(k)); if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
    setTimeout(() => { big.firstChild.nodeValue = to; }, 800); // never leave a half-counted number
  }
}
function toRelSVG(t) {
  const W = 120, H = 64, bins = t.reliability || [];
  const pts = bins.map((b) => { const x = 6 + (b.said / 100) * (W - 12), y = H - 6 - (b.hit / 100) * (H - 12); const r = Math.max(1.6, Math.min(5, Math.sqrt(b.n) / 4)); return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" class="${b.bin === t.bin ? "cur" : ""}"><title>said ${b.said}% · right ${b.hit}% · ${b.n} rounds</title></circle>`; }).join("");
  return `<svg class="to-rel" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Reliability on unseen rounds: predicted vs observed"><line x1="6" y1="${H - 6}" x2="${W - 6}" y2="6" class="diag"/>${pts}</svg>`;
}

function toRenderCard() {
  const el = $("#to-card"), c = state.to.card; if (!el) return;
  if (!c) { el.innerHTML = `<p class="wr-n">Back-test loading (the model is scored on the last 20% of rounds, which it never saw)...</p>`; return; }
  const m = c.modes.inmatch, p = c.modes.prematch;
  const row = (name, v, cls = "") => `<tr class="${cls}"><th>${esc(name)}</th><td><b>${v.top1}%</b> <small>${v.top1_ci95[0]}-${v.top1_ci95[1]}</small></td><td>${v.top3}%</td><td>${v.logloss.toFixed(3)}</td><td>${v.brier.toFixed(3)}</td><td>${v.ece}</td></tr>`;
  const tbl = (r, keys) => `<table class="to-tbl"><thead><tr><th>${r.mode === "inmatch" ? "In-match (timeout)" : "Pre-match (night before)"}</th><th>top-1 <small>95% CI</small></th><th>top-3</th><th>log-loss</th><th>Brier</th><th>ECE</th></tr></thead><tbody>${keys.filter((k) => r.models[k]).map((k) => row(k, r.models[k], k.startsWith("v2 calibrated") ? "v2" : "")).join("")}</tbody></table>`;
  const d = (r, k) => { const x = r.v2_vs_baseline[k]; if (!x) return "-"; const word = x.ci95[0] > 0 ? "better" : x.ci95[1] < 0 ? "worse" : "a tie"; return `${x.diff_pts > 0 ? "+" : ""}${x.diff_pts} pts <small>(95% CI ${x.ci95[0]} to ${x.ci95[1]}, ${word})</small>`; };
  const keys = ["v2 calibrated", "repeat last call", "frequency, online", "frequency, static (v1 baseline)", "v1 back-off"];
  el.innerHTML = `<details class="to-det"${state.to.cardOpen ? " open" : ""}><summary><span class="wr-kicker">Honest back-test</span><b>In-match read: ${m.models["v2 calibrated"].top1}% top-1 on ${m.holdout.items} unseen rounds, vs ${m.models["frequency, online"].top1}% for their season habit and ${m.models["repeat last call"].top1}% for "same as last round"</b><small>v2 vs season habit ${d(m, "vs_online")} · vs repeat ${d(m, "vs_repeat")} · pre-match vs season habit: ${d(p, "vs_online")}</small></summary>
    <div class="to-tbls">${tbl(m, keys)}${tbl(p, keys)}</div>
    <p class="wr-n">Hold-out: the last 20% of rounds by date (${esc(m.holdout.from)} to ${esc(m.holdout.to)}, ${m.holdout.games} maps), scored once. Parameters chosen by time-series cross-validation on the first 80% only (alpha ${m.params.alpha}, half-life ${m.params.half_life} days, L2 ${m.params.l2}; temperature ${m.temperature} from out-of-fold predictions). Top-1 difference intervals: cluster bootstrap over maps. ECE in points. ${state.meta?.source === "synthetic" ? "Synthetic demo data: the generator plants season habits but no in-game patterns, so here the in-match model has nothing extra to find." : ""}</p></details>`;
  el.querySelector("details").ontoggle = (e) => { state.to.cardOpen = e.target.open; };
}

/* map: site glow = probability they set up / hit there; gold ring = Operator share */
function drawTimeout(ctx, W) {
  const r = state.to.res; const L = $("#legend");
  L.innerHTML = `<div class="lg"><i style="background:${toSideColor()}"></i>site glow = probability of their next call there</div><div class="lg"><span class="lg-op">+</span>gold ring = share of that with an Operator</div>`;
  if (!r) return;
  const dpr = uiScale(), P = state.wr.prog, col = toSideColor(), e = WR_EASE(Math.min(1, P / 0.6));
  ctx.fillStyle = "rgba(5,9,15,.42)"; ctx.fillRect(0, 0, W, W);
  for (const s of r.sites) {
    const [x, y] = toPx(s.x, s.y, W), p = s.p;
    const rad = (1400 / state.view.s) * W * (0.35 + 0.95 * Math.sqrt(p)) * e;
    const g = ctx.createRadialGradient(x, y, 0, x, y, Math.max(1, rad));
    g.addColorStop(0, col + Math.round(40 + 170 * p).toString(16).padStart(2, "0")); g.addColorStop(1, col + "00");
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, Math.max(1, rad), 0, 7); ctx.fill();
    ctx.lineWidth = 2 * dpr; ctx.strokeStyle = col; ctx.globalAlpha = 0.4 + 0.6 * p; ctx.setLineDash([4 * dpr, 4 * dpr]);
    ctx.beginPath(); ctx.arc(x, y, Math.max(1, rad * 0.62), -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * p * e); ctx.stroke(); ctx.setLineDash([]);
    if (s.op_pct > 0) { ctx.strokeStyle = "#f5c451"; ctx.globalAlpha = 0.9; ctx.lineWidth = 3 * dpr; ctx.beginPath(); ctx.arc(x, y, Math.max(1, rad * 0.74), -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * (s.op_pct / 100) * e); ctx.stroke(); }
    ctx.globalAlpha = 1;
  }
}
function renderToPins(box) {
  const r = state.to.res;
  if (!r || !state.view) { box.innerHTML = ""; box.dataset.html = ""; return; }
  const top = [...r.sites].sort((a, b) => b.p - a.p)[0];
  const side = state.to.side;
  const html = r.sites.map((s) => { const [x, y] = toPx(s.x, s.y, 100); return `<div class="wr-site ${side}${s === top ? " top" : ""}" style="left:${x.toFixed(2)}%;top:${y.toFixed(2)}%"><b>${s.pct}%</b><span>${esc(s.site)}</span><small>${s.op_pct ? `Op ${s.op_pct}%` : "no Op"}</small></div>`; }).join("")
    + `<div class="wr-offmap"><span>${side === "attacker" ? "No plant" : "No setup"} <b>${r.none_pct}%</b></span></div>`;
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; }
}
function renderToEvidence() {
  const r = state.to.res; if (!r) { $("#evidence").innerHTML = ""; return; }
  const t = r.trust;
  $("#evidence").innerHTML = `${r.read.mode === "inmatch" ? "in-match" : "pre-match"} model · their rounds here <b>${r.read.n_team}</b>${t && t.n ? ` · reads at ${t.bin} right <b>${t.hit}%</b> of ${t.n} unseen` : ""}`;
}


boot().catch((e) => { document.body.insertAdjacentHTML("afterbegin", `<div class="banner">Failed to load: ${esc(e.message)}</div>`); });
