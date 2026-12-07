"""Local web server: JSON API + the coach-facing single-page app. Standard library only."""
from __future__ import annotations

import html
import json
import mimetypes
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import analytics, brief, config, igl, igl_agent, igl_ml, insights
from .store import Store
from .taxonomy import CLASS_LABEL, pretty

WEB = config.ROOT / "web"


class App:
    def __init__(self, store: Store):
        self.store = store
        self.lock = threading.Lock()
        self.our_team = (store.team_id("Cloud9") or store.team_id("Cloud9 GC")
                         or next((t["id"] for t in store.teams() if "cloud9" in (t["name"] or "").lower()), None))

    # ---- API handlers return (status, payload) ----
    def meta(self, q):
        s = self.store
        return {
            "source": "synthetic" if s.synthetic else "grid",
            "series": len(s.series), "maps_played": len(s.games),
            "teams": s.teams(), "our_team": self.our_team,
            "cloud9_teams": [t for t in s.teams() if "cloud9" in (t["name"] or "").lower()],
            "maps": [{"name": m, "label": pretty(m), "bounds": g.bounds, "def_spawn": g.def_spawn,
                      "atk_spawn": g.atk_spawn, "plant_zones": g.plant_zones} for m, g in s.geo.items()],
            "classes": [{"id": c, "label": CLASS_LABEL[c]} for c in ("placeable", "recon", "smoke", "stall", "flash")],
            "events": sorted({x["_series"].get("event") for x in s.games if x["_series"].get("event")}),
        }

    def silhouette(self, q):
        m = (q.get("map") or [None])[0]
        g = self.store.geo.get(m)
        if not g:
            return 404, {"error": "unknown map"}
        return {"map": m, "bounds": g.bounds, **g.silhouette, "plant_zones": g.plant_zones,
                "def_spawn": g.def_spawn, "atk_spawn": g.atk_spawn}

    def _filters(self, q):
        f = analytics.Filters.from_query(q, self.store)
        if not f.team:
            raise ValueError("team is required")
        return f

    def utility(self, q):
        return analytics.utility(self.store, self._filters(q))

    def operator(self, q):
        out = analytics.operator(self.store, self._filters(q))
        out.pop("kills", None)
        return out

    def roster(self, q):
        return analytics.roster(self.store, self._filters(q))

    def insights(self, q):
        f = self._filters(q)
        if len(f.maps) != 1:
            raise ValueError("pick exactly one map for insight cards")
        mode = (q.get("mode") or ["opponent"])[0]
        our = (q.get("our") or [self.our_team])[0]
        return insights.build(self.store, f.team, f.maps[0], our, mode=mode, event=f.event, last_n=f.last_n)

    def brief(self, q, body):
        payload = self.insights(q)
        use_llm = (q.get("llm") or ["1"])[0] != "0"
        return {**brief.generate(payload, use_llm=use_llm), "cards": len(payload["cards"])}

    # ---- opponent IGL simulator (war room) ----
    def igl_options(self, q):
        team = self.store.team_id((q.get("team") or [None])[0])
        m = (q.get("map") or [None])[0]
        if not team or m not in self.store.geo:
            raise ValueError("team and map are required")
        model = igl.model_for(self.store)
        counts = {}
        for side in ("attacker", "defender"):
            rows = [r for r in model.by_ms.get((m, side), []) if r["team"] == team]
            counts[side] = {"rounds": len(rows),
                            "economy": {e: sum(1 for r in rows if r["econ"] == e) for e in igl.ECONS},
                            "previous_round": {p: sum(1 for r in rows if r["prev"] == p) for p in igl.PREVS}}
        return {"sites": igl_agent.Tools(self.store, team, m).sites, "counts": counts,
                "llm": bool(config.anthropic_key()), "models": [igl_agent.REASON_MODEL, igl_agent.CHEAP_MODEL],
                "max_turns": igl_agent.MAX_TURNS}

    def igl_ask(self, q, body):
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            raise ValueError("body must be JSON")
        team = self.store.team_id(data.get("team"))
        if not team:
            raise ValueError("team is required")
        chosen = {k: data.get(k) for k in ("side", "economy", "previous_round", "other_team_early_utility", "target")}
        return igl_agent.ask(self.store, team, data.get("map"), str(data.get("question") or ""), chosen,
                             use_llm=bool(data.get("llm", True)))

    def igl_timeout(self, q, body):
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            raise ValueError("body must be JSON")
        team = self.store.team_id(data.get("team"))
        if not team:
            raise ValueError("team is required")
        our = self.store.team_id(data.get("our")) if data.get("our") else self.our_team
        return igl_ml.timeout_read(self.store, team, data.get("map"), data.get("side") or "defender",
                                   data.get("economy") or None, our, data.get("game") or [], data.get("opp_game") or [])

    def igl_card(self, q):
        card = igl_ml.model_card(self.store, compute=False)
        if card is None:
            return {"pending": True}
        return {"pending": False, **card}

    def report(self, q):
        payload = self.insights(q)
        b = brief.deterministic(payload)
        s = self.store
        smp = analytics.sample(s, self._filters(q))
        def ev(c):
            e = c["evidence"]
            txt = f"{e['k']}/{e['n']} {e.get('unit', 'rounds')} &middot; 90% CI {e['ci'][0]}-{e['ci'][1]}%"
            txt += " &middot; small sample" if c.get("small_sample") else ""
            return txt + (f" &middot; {html.escape(c['trend']['text'])}" if c.get("trend") else "")

        rows = "".join(
            f"<tr><td><span class='tag {c['confidence']}'>{c['confidence']}</span></td><td>{html.escape(c['side'])}</td>"
            f"<td><b>{html.escape(c['claim'])}</b><div class='d'>{html.escape(c.get('detail', ''))}</div>"
            f"<div class='d'>{ev(c)}</div>"
            f"<div class='c'>&rarr; {html.escape(c['counter'])}</div></td></tr>" for c in payload["cards"])
        src = "SYNTHETIC DEMO DATA, not real matches" if s.synthetic else "Official GRID esports data (Sky's The Limit 2026 hackathon release)"
        return ("<!doctype html><meta charset='utf-8'><title>Scouting report</title><style>"
                "body{font:14px/1.45 system-ui,sans-serif;margin:32px;color:#111}h1{margin:0 0 4px}"
                "table{border-collapse:collapse;width:100%}td{border-top:1px solid #ddd;padding:8px;vertical-align:top}"
                ".d{color:#555;font-size:12px}.c{color:#0a5;margin-top:4px}.tag{font-size:11px;padding:1px 6px;border-radius:8px;background:#eee}"
                ".high{background:#cfe9d9}.medium{background:#fbeec6}.low{background:#eee}pre{white-space:pre-wrap;background:#f6f6f6;padding:12px}"
                "</style>"
                f"<h1>{html.escape(payload['team_name'])} on {html.escape(pretty(payload['map']))}</h1>"
                f"<p>{'Self-scout' if payload['mode'] == 'self' else 'Opponent scouting report'} &middot; "
                f"{smp['series']} series, {smp['maps']} maps, {smp['rounds']} rounds &middot; {src}</p>"
                f"<pre>{html.escape(b)}</pre><p class='d'>Cards are ranked by deviation from the league baseline.</p>"
                f"<table>{rows}</table>"
                + ("<h3>Hidden as league-standard</h3><ul class='d'>"
                   + "".join(f"<li>{html.escape(x['reason'])}</li>" for x in payload.get("suppressed", []))
                   + "</ul>" if payload.get("suppressed") else ""))


ROUTES = {"/api/meta": "meta", "/api/silhouette": "silhouette", "/api/utility": "utility",
          "/api/operator": "operator", "/api/roster": "roster", "/api/insights": "insights",
          "/api/igl/options": "igl_options", "/api/igl/card": "igl_card"}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "C9TacticalScout/1.0"

        def log_message(self, fmt, *args):  # quieter console
            if "/api/" in (args[0] if args else ""):
                sys.stderr.write("[http] " + (fmt % args) + "\n")

        def _send(self, status, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else (json.dumps(body, default=_json_default).encode()
                                                          if ctype == "application/json" else body.encode())
            self.send_response(status)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/json")) else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _call(self, fn, *args):
            try:
                res = fn(*args)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception as exc:  # pragma: no cover - surfaced to the UI
                return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
            if isinstance(res, tuple):
                return self._send(*res)
            if isinstance(res, str):
                return self._send(200, res, "text/html")
            return self._send(200, res)

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ROUTES:
                return self._call(getattr(app, ROUTES[u.path]), q)
            if u.path == "/report":
                return self._call(app.report, q)
            if u.path == "/api/health":
                return self._send(200, {"ok": True})
            return self._static(u.path)

        def do_POST(self):
            u = urlparse(self.path)
            if u.path == "/api/brief":
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                return self._call(app.brief, parse_qs(u.query), body)
            if u.path in ("/api/igl/ask", "/api/igl/timeout"):
                n = min(int(self.headers.get("Content-Length") or 0), 16384)
                fn = app.igl_ask if u.path == "/api/igl/ask" else app.igl_timeout
                return self._call(fn, {}, self.rfile.read(n) if n else b"")
            return self._send(404, {"error": "not found"})

        def _static(self, path):
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (WEB / rel).resolve()
            if WEB.resolve() not in target.parents or not target.is_file():
                return self._send(404, {"error": "not found"})
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            return self._send(200, target.read_bytes(), ctype)

    return Handler


def _json_default(o):
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError(type(o).__name__)


def serve(store: Store, host=config.HOST, port=config.PORT):
    app = App(store)
    # fit the v2 model and load (or reproduce) its back-test in the background, so the first
    # timeout read is instant and the model card fills in without blocking the UI
    threading.Thread(target=lambda: (igl_ml.live_model(store), igl_ml.model_card(store)), daemon=True).start()
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"\n  C9 Tactical Scout running at http://{host}:{port}\n"
          f"  data: {'SYNTHETIC DEMO' if store.synthetic else 'official GRID'} | {len(store.series)} series, "
          f"{len(store.games)} maps\n  Ctrl+C to stop\n", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
