#!/usr/bin/env python3
"""Export the keyless, serverless judge demo: the web UI plus precomputed JSON, on SYNTHETIC data only.

    .venv/bin/python scripts/export_static_demo.py [--out dist/demo]

What goes in the folder:
  * index.html / app.js / styles.css from web/, with a fixed banner ("Demo on synthetic data ...");
  * static-demo.js: stands in for the Python API in the browser (see the header of that file);
  * api/*.json: every response the UI can ask for, computed here by the real Python engine on the
    synthetic dataset from scout/synthetic.py (the one `./run.sh --demo` uses). The timeout read ships the
    fitted model, the war room ships the deterministic answer for every scenario. No Claude call is made:
    the Anthropic key lookup is disabled for the whole run.

Nothing here reads the official GRID data: the dataset is generated from scratch in a temp folder.
Check the result with `python scripts/check_no_grid_data.py --dir dist/demo`.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scout import analytics, brief, config, igl, igl_agent, igl_ml  # noqa: E402
from scout.server import App  # noqa: E402
from scout.store import Store  # noqa: E402
from scout.synthetic import build_demo_cache  # noqa: E402
from scout.taxonomy import PLACED_AT_CASTER, UTILITY_CLASS  # noqa: E402

REPO_URL = "https://github.com/ozgundoganbatuhan-lang/c9-tactical-scout"
BANNER = "Demo on synthetic data. Real GRID results are in the README/video (licensed data, not published)."
BANNER_HTML = (f'<div id="synthetic-banner" class="banner demo-banner" role="status">{BANNER} '
               f'<a href="{REPO_URL}#proof-official-grid-data-2026-12-05" target="_blank" rel="noopener">README</a></div>')
DEMO_REASON = "static demo: Claude agent off (no API key)"


def canon(params: dict) -> str:
    """Same key as canon() in web/static-demo.js: sorted non-empty params."""
    return "&".join(f"{k}={params[k]}" for k in sorted(params) if params[k] not in ("", None))


def safe(s: str) -> str:
    return re.sub(r"[^\w.-]", "_", str(s))


def q_of(params: dict) -> dict:
    return {k: [str(v)] for k, v in params.items() if v not in ("", None)}


def jdump(obj) -> str:
    return json.dumps(obj, default=lambda o: list(o) if isinstance(o, (set, tuple)) else float(o), separators=(",", ":"))


def write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else jdump(obj))


# ------------------------------------------------------------------ timeout model export
def timeout_tables(store: Store, team: str, map_name: str, our: str) -> dict:
    """The fitted v2 model frozen for (team, map, our): per side, mode, economy and previous round the
    history features (they do not depend on the game so far); the browser adds the game features."""
    live = igl_ml.live_model(store)
    geo = store.geo[map_name]
    sides = {}
    for side in ("attacker", "defender"):
        other = "defender" if side == "attacker" else "attacker"
        cls = igl_ml.class_space(store, map_name, side)
        modes = {}
        for mode in igl_ml.MODES:
            p, fit = live.tuned[mode], live.fits[mode]
            h, names, lam = fit["hist"], igl_ml.FEATURES[mode], math.log(2) / p["half_life"]
            day = live.last_day
            # p_rec exactly as in igl_ml._context_X (needed for the in-match game_share feature)
            K, sk = len(cls), (map_name, side)
            lg_cnt = h.lg[sk] - h.team[(team, map_name, side)]
            lg_n = h.lg_n[sk] - h.team_n[(team, map_name, side)]
            p_lg = {c: (lg_cnt.get(c, 0) + 1.0) / (lg_n + K) for c in cls}
            dec, dn = Counter(), 0.0
            for d, lab in h.dated[(team, map_name, side)]:
                w = math.exp(-lam * max(0, day - d))
                dec[lab] += w
                dn += w
            p_rec = igl_ml._smooth(dec, dn, p_lg, p["alpha"])
            X, base = {}, None
            for econ, prev in itertools.product(igl.ECONS, igl.PREVS):
                ctx = {"team": team, "map": map_name, "side": side, "econ": econ, "prev": prev, "opp": our,
                       "day": day, "score": [0, 0]}
                m, base = igl_ml._context_X(h, cls, names, ctx, [], [], p["alpha"], lam)
                X[f"{econ}|{prev}"] = m.tolist()
            cnt = h.team[(team, map_name, side)]
            modes[mode] = {"names": names, "w": [float(v) for v in fit["w"]], "T": p["T"], "alpha": p["alpha"],
                           "groups": {n: igl_ml.FEATURE_GROUP[n] for n in names}, "p_rec": p_rec,
                           "base": [float(b) for b in base], "season_k": [int(cnt.get(c, 0)) for c in cls],
                           "n_team": int(h.team_n[(team, map_name, side)]), "X": X}
        sides[side] = {"classes_mine": cls, "classes_theirs": igl_ml.class_space(store, map_name, other), "modes": modes}
    return {"team": team, "team_name": store.team_names.get(team, team), "map": map_name,
            "sites": [{"site": geo.site_name(z["id"]), "x": z["x"], "y": z["y"]} for z in geo.plant_zones],
            "sides": sides}


def casts_table(store: Store) -> dict:
    """What the browser port of analytics.utility() needs: games, rounds per side, players, casts, geometry."""
    games = []
    for g in store.games:
        games.append({"game_id": g["game_id"], "number": g["number"], "map": g["map"], "teams": g["teams"],
                      "players": g["players"], "rounds": [{"n": r["n"], "sides": r.get("sides") or {}} for r in g["rounds"]],
                      "abilities": g["abilities"],
                      "_series": {k: g["_series"].get(k) for k in ("series_id", "date", "event")}})
    from scout.callouts import SITE_LETTERS
    return {"team_names": store.team_names, "utility_class": UTILITY_CLASS, "placed_at_caster": sorted(PLACED_AT_CASTER),
            "games": games,
            "geo": {m: {"plant_zones": g.plant_zones, "def_spawn": g.def_spawn, "atk_spawn": g.atk_spawn,
                        "site_letters": SITE_LETTERS.get(m) or {}} for m, g in store.geo.items()}}


# ------------------------------------------------------------------ export
def build_store(work: Path) -> Store:
    build_demo_cache(work, log=lambda *a, **k: None)
    store = Store(work)
    assert store.synthetic, "the static demo must be built from the synthetic dataset"
    igl_ml.model_card(store, compute=True)
    igl_ml.live_model(store)
    return store


def export(out: Path, store: Store, log=print) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():          # start clean, but keep the Vercel project link (.vercel/)
        if old.name != ".vercel":
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    config.anthropic_key = lambda: None      # no Claude call, ever: the demo is keyless
    app = App(store)
    api = out / "api"
    meta = app.meta({})
    meta["static_demo"] = True
    write(api / "meta.json", meta)
    write(api / "igl-card.json", app.igl_card({}))
    write(api / "silhouette.json", {m: app.silhouette({"map": [m]}) for m in store.geo})
    write(api / "casts.json", casts_table(store))

    teams = [t["id"] for t in meta["teams"]]
    our = meta["our_team"]
    maps = list(store.geo)
    events = [""] + meta["events"]
    counts = Counter()
    for team in teams:
        roster = {}
        for ev in events:
            p = {"team": team, "event": ev}
            roster[canon(p)] = app.roster(q_of(p))
        write(api / "roster" / f"{safe(team)}.json", roster)
        counts["roster"] += len(roster)

        op, ins, br, rep, opts = {}, {}, {}, {}, {}
        for m in maps:
            p = {"team": team, "map": m}
            opts[canon(p)] = app.igl_options(q_of(p))
            for ev, ln, vs in itertools.product(events, ("", "5", "10"), ("", our)):
                base = {"team": team, "map": m, "event": ev, "last_n": ln, "opponent": vs if team != our else ""}
                for side in ("", "defender", "attacker"):
                    p = {**base, "side": side}
                    op.setdefault(canon(p), app.operator(q_of(p)))
                for mode in ("opponent", "self"):
                    p = {**base, "mode": mode, "our": our}
                    k = canon(p)
                    if k in ins:
                        continue
                    payload = app.insights(q_of(p))
                    ins[k] = payload
                    b = brief.generate(payload, use_llm=False)
                    br[k] = {**b, "reason": DEMO_REASON, "cards": len(payload["cards"])}
            for mode in ("opponent", "self"):
                for o in (our, ""):
                    p = {"team": team, "map": m, "mode": mode, "our": o}
                    rep[canon(p)] = app.report(q_of(p))

            # war room, before the match: the deterministic answer for every scenario
            sites = igl_agent.Tools(store, team, m).sites
            ask = {}
            for side, econ, prev, other, target in itertools.product(
                    ("attacker", "defender"), (None,) + igl.ECONS, (None,) + igl.PREVS,
                    [None] + sites + [igl.SPREAD], igl.TARGETS):
                scen = {"side": side, "economy": econ, "previous_round": prev, "other_team_early_utility": other,
                        "target": target}
                res = igl_agent.ask(store, team, m, "", {k: v for k, v in scen.items() if v}, use_llm=False)
                assert res["engine"] == "deterministic" and res["cost_usd"] == 0
                res.pop("question")
                ask["|".join(v or "" for v in scen.values())] = res
            write(api / "ask" / f"{safe(team)}__{safe(m)}.json", ask)
            write(api / "timeout" / f"{safe(team)}__{safe(m)}.json", timeout_tables(store, team, m, our))
            counts["ask"] += len(ask)
        for name, table in (("operator", op), ("insights", ins), ("brief", br), ("igl-options", opts)):
            write(api / name / f"{safe(team)}.json", table)
            counts[name] += len(table)
        write(api / "report" / f"{safe(team)}.json", rep)
        counts["report"] += len(rep)

    # ---- the web app, with the banner and the static API in front of app.js
    web = ROOT / "web"
    html = (web / "index.html").read_text()
    html, n = re.subn(r'<div id="synthetic-banner"[^>]*>.*?</div>', BANNER_HTML, html, count=1, flags=re.S)
    assert n == 1, "banner slot not found in web/index.html"
    html = html.replace("<title>C9 Tactical Scout</title>", "<title>C9 Tactical Scout · synthetic demo</title>")
    html = html.replace('<script src="app.js"></script>',
                        '<script src="static-demo.js"></script>\n'
                        '<script>ScoutDemo.installStaticApi(new URL("./", location.href));</script>\n'
                        '<script src="app.js"></script>')
    html = html.replace("</head>", '<style>.demo-banner a{color:inherit;text-decoration:underline}</style>\n</head>')
    write(out / "index.html", html)
    app_js = (web / "app.js").read_text()
    # boot() prefers a real team by name when the official data is loaded; the demo has no real teams
    pref = "opps.find((t) => /MIBR/.test(t.name)) || opps[0]"
    assert pref in app_js
    write(out / "app.js", app_js.replace(pref, "opps[0]"))
    shutil.copy(web / "styles.css", out / "styles.css")
    shutil.copy(web / "static-demo.js", out / "static-demo.js")
    write(out / "report.html", REPORT_PAGE.replace("{BANNER_HTML}", BANNER_HTML))
    write(out / "vercel.json", {"cleanUrls": False, "trailingSlash": False,
                                "rewrites": [{"source": "/report", "destination": "/report.html"}],
                                "headers": [{"source": "/(.*)", "headers": [
                                    {"key": "X-Content-Type-Options", "value": "nosniff"},
                                    {"key": "Referrer-Policy", "value": "no-referrer"},
                                    {"key": "X-Robots-Tag", "value": "noindex"}]}]})
    write(out / ".vercelignore", ".env*\n.gitignore\n.vercel\n")
    write(out / "DEMO.txt", f"{BANNER}\nGenerated by scripts/export_static_demo.py from scout/synthetic.py. {REPO_URL}\n")
    log(f"static demo written to {out}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return dict(counts)


REPORT_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scouting report · synthetic demo</title>
<style>.banner{background:#3a2a00;color:#ffd77a;padding:8px 16px;font:600 14px system-ui,sans-serif;text-align:center}
.banner a{color:inherit}</style></head>
<body>{BANNER_HTML}<div id="report">Loading...</div>
<script>
(async () => {
  const p = Object.fromEntries(new URL(location.href).searchParams.entries());
  const key = Object.keys(p).filter((k) => p[k] !== "").sort().map((k) => `${k}=${p[k]}`).join("&");
  const el = document.getElementById("report");
  try {
    const r = await fetch(`api/report/${String(p.team || "").replace(/[^\\w.-]/g, "_")}.json`);
    const table = r.ok ? await r.json() : {};
    const html = table[key];
    if (!html) { el.textContent = "This report is not in the static demo."; return; }
    const doc = new DOMParser().parseFromString(html, "text/html");
    for (const s of doc.querySelectorAll("style")) document.head.append(s);
    el.replaceChildren(...doc.body.childNodes);
    document.title = doc.title + " · synthetic demo";
  } catch (e) { el.textContent = "Could not load the report: " + e.message; }
})();
</script></body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "dist" / "demo"))
    a = ap.parse_args(argv)
    os.environ.pop("ANTHROPIC_API_KEY", None)
    config.anthropic_key = lambda: None          # no Claude call, ever, from the export
    with tempfile.TemporaryDirectory() as tmp:
        store = build_store(Path(tmp) / "demo")
        export(Path(a.out).resolve(), store)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
