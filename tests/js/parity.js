// Runs the browser engine (web/static-demo.js) under Node for tests/test_static_export.py.
// usage: node parity.js <export dir> <cases.json>  -> prints {"utility": [...], "timeout": [...], "scenario": [...]}
const fs = require("fs");
const path = require("path");
const D = require(path.resolve(__dirname, "../../web/static-demo.js"));
const [dir, casesFile] = process.argv.slice(2);
const read = (p) => JSON.parse(fs.readFileSync(path.join(dir, p), "utf8"));
const cases = JSON.parse(fs.readFileSync(casesFile, "utf8"));
const casts = read("api/casts.json");
const card = read("api/igl-card.json");
const safe = (s) => String(s).replace(/[^\w.-]/g, "_");
const run = (fn) => { try { return fn(); } catch (e) { return { error: e.message }; } };
const out = {
  utility: cases.utility.map((q) => run(() => D.utility(casts, q))),
  timeout: cases.timeout.map((b) => run(() => D.timeoutRead(read(`api/timeout/${safe(b.team)}__${safe(b.map)}.json`), card.pending ? null : card, b))),
  scenario: cases.scenario.map(([q, sites]) => D.heuristicScenario(q, sites)),
  round: cases.round.map(([x, nd]) => D.pyRound(x, nd)),
  sum: cases.sum.map((xs) => D.pySum(xs)),
};
process.stdout.write(JSON.stringify(out));
