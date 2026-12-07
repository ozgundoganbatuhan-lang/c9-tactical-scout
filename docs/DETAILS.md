# C9 Tactical Scout: details

The judge-facing summary is the [README](../README.md). This page keeps the full feature table, the war-room models
and their honest evaluation, the run options, how to get the official data, the methodology, the test list and the
code layout.

## Features

| Brief asks for | What Tactical Scout does |
|---|---|
| Utility placement & ability analysis | Heatmap of cast positions (precise caster position + aim from the official ability supplement), density zones ranked by **share of rounds** with a cast, priority on placeable sentinel utility, then recon, smokes, stall, flashes |
| Operator / sniper profiler | Op possession rate per side, who holds it, holder hand-offs and pick-ups, Op duel map (kills and lost duels), duel timing (0-20s / 20-40s / 40s+), **aggressive vs passive** stance against a league baseline, round win rate with vs without Op |
| Dynamic filtering | Opponent team, map, side, player, agent, utility class, ability, round-time window, event, last N maps, only-vs-Cloud9 |
| Coach-friendly visuals | Heat gradients, zone codes with a readable location ("Pd1 (Site 2, back)"), "k/n rounds" and %, timing histograms, hover tooltips, printable report |
| Evidence behind tendencies | Every card shows k/n, the 90% Wilson interval, the league baseline for the same zone and a confidence level. Under 12 observations a card shows counts ("4/8 duels"), never a percentage, and is tagged *small sample* |
| Ranking by what is unusual | Cards are ordered by **deviation from the league baseline**, not by raw frequency. Patterns every team shows (a buy-phase Viper wall) are hidden and listed separately with the numbers that justify hiding them |
| Is it still true? | Every round-rate card compares the team's latest third of maps (at least 2) with the maps before, using a **map-level permutation test**: *still holding*, *less often lately* or *more often lately*, with both counts and p. Shown on the card, in the brief ("CHANGED LATELY") and in the printable report; never used to re-rank. On real data 68 of 405 testable cards are flagged (17%, vs about 10% by chance), so a flag means "check the latest VOD" |
| Anti-strat for Cloud9 (next level) | Each card ends with a counter-plan; for trap setups and Op angles it names **which Cloud9 players actually bring the right tool on that map**, with the verb the tool earns: "scan it with mitch (Sova Recon Bolt) before committing, then break it with OXY (Raze Blast Pack)" |
| Self-scouting (next level) | One click switches to Cloud9's own matches and flags predictable habits |
| Opponent IGL simulator (next level) | **War room** tab. *Before the match*: predicts the opponent's next round (site, setup, Operator) from map, side, buy and last-round result and answers coach what-ifs through a Claude agent with three tools. *Timeout*: a calibrated in-match model reads their next call from the game so far and beats every baseline on unseen rounds (46.8% vs 41.2% top-1; see below) |

Map backgrounds are **learned from the data** (density of every recorded position), plant zones are learned from spike plants and spawns from round-start positions. No Riot map art is used.

## Opponent IGL simulator (war room)

![War room: predicted next round with odds, utility arcs and the cited rounds](docs/screenshots/09-war-room.png)

The **War room** tab predicts what the scouted team does next round and lets the coach ask what-if questions: "They're on an eco after losing pistol, what do they do?", "If we stack Site 2 early, where does their Operator go?".

**1. A data model first** (`scout/igl.py`, no LLM). Every (game, round, team) becomes one row: map, side, economy bucket (pistol / eco < 7.5k team loadout / half-buy / full-buy >= 17.5k, read at barrier drop), the previous-round result, where the *other* team put most of its early utility (first 20 s), and what the team then did: the site it planted on attack (or no plant), the site of its sentinel setup on defense (or no setup), and whether it bought an Operator. Prediction is a hierarchical back-off with Dirichlet smoothing:

```
league (other teams, same map + side) -> league + economy -> team (map + side)
  -> team + economy -> team + economy + previous round -> ... + "we stack Site N"
p_level(c) = (k_level(c) + 6 * p_parent(c)) / (n_level + 6)
```

A context seen 40 times speaks for itself; a context seen 3 times mostly repeats its parent. Every answer carries k/n at the most specific level, the whole back-off ladder with each level's n, a 90% interval, the naive "most frequent play" baseline, and the ids of the rounds behind it. Under 12 matching rounds it is flagged *thin sample*. The prior strength (6 pseudo-rounds) was fixed before the back-test and not tuned on it.

**2. A Claude agent on top** (`scout/igl_agent.py`). Claude Haiku (`claude-haiku-5-5`) does the cheap step: it turns the coach's words into the model's context variables (one structured-output call, a regex parser is the fallback). Claude Opus (`claude-opus-5-5`, adaptive thinking, effort medium) then answers through three tools: `query_model` (probabilities + levels), `get_examples` (the actual past rounds behind a claim) and `compare_to_league` (same context for every other team). The system prompt requires the probability, k/n and 1-3 round ids on every claim and an explicit "thin sample" when n < 12. Round ids in the answer are checked against the data: a real id becomes a link to its row in the table, an id that does not exist is shown in red.

* Clicking chips (side, buy, last round, "we stack", what to predict) is instant and free: the deterministic model answers and the map animates. Typed questions and presets also go to the agent.
* Cost cap: at most **10 model turns per question**; every call's tokens and dollar cost are appended to `.cache/igl_agent/costs.jsonl`. A typical question is 2 turns, 3 tool calls, about **$0.04-0.05** (Opus) + $0.0003 (Haiku). Answers are cached on disk by (question, team, map, scenario, data fingerprint): a repeated question costs $0.
* Without a key, or on any API error, the coach gets the deterministic answer from the same model, and the UI says why.
* What Claude sees: the question, model outputs (probabilities, counts, levels) and coordinate-free round summaries (date, opponent name, round number, score, side, buy, play, result). Never positions, raw events or files.
* Scope: economy and the previous round are only *conditioning variables* here. This is not the economy Operator view, the patch filter or the per-round order view; those three remain separate tasks (`docs/JETBRAINS_WORKFLOW.md`).
* The map draws the predicted setup: site glow and odds (k/n) at each learned plant zone, dashed utility arcs from the spawn to the zones the team used in matching rounds (share of rounds), and the Operator spots. When the exact context is thin, the geometry is drawn from the most specific level with >= 8 rounds and the evidence line names that level.

**3. Back-test of v1 (kept for the record).** `python -m scout.igl` holds out the last 20% of each team's rounds and scores the back-off model above against the team's most frequent play. Official GRID data, three teams with the most maps: pooled top-1 **36.8% vs 36.8%**, top-3 87.6% vs 88.8% (n = 747), and the top pick was over-confident (picks it gave 40-60% hit 24-39%). It tied the naive baseline, so we rebuilt the predictor.

### 4. Model v2: what actually predicts the next call (`scout/igl_ml.py`)

The target is the same ("setup": attack = site planted or no plant; defense = setup site with or without an Operator). What changed:

* **Online features, past only.** One chronological pass builds, for every round and every candidate play, 12 features from information that existed before the round: league and team frequency on the map and side, a **time-decayed** team frequency, team and league frequency **on this buy**, after a **win or loss**, **against this opponent**, and buy/score interactions (full buy -> Operator, eco -> no setup, trailing by 3+). The **in-match** set adds 9 features from earlier rounds of the same game: exact repeat of the last call, repeat after a win, same site, same Operator decision, the two-round streak, the call they made most this game, same site after a loss, and where *we* went last round. The **pre-match** set freezes all history at the start of the series (what a coach has the night before). A test rebuilds the features on a truncated history and checks that no round's features change: nothing from the future leaks in.
* **Conditional logit** over the candidate plays (Newton's method, L2 penalty, numpy). Interpretable: one weight per feature.
* **Honest protocol.** Global chronological split by map: the **last 20% of rounds** (2,432 rounds, 57 maps, 2025-08-17 to 2026-09-02) are the hold-out. Smoothing, time half-life and L2 were chosen by **expanding-window time-series cross-validation on the training 80% only** (5 folds, CV log-loss; 18 combinations per mode). Temperature scaling was fitted on the out-of-fold predictions, also inside the training period. Baselines get the same information: the v1 static frequency, an **online** frequency that updates after every round, and in-match "repeat their last call". Top-1 differences carry a 95% **cluster bootstrap** interval over maps.
* **Also tried.** A gradient-boosted model (scikit-learn, same features) had a worse CV log-loss (1.098 vs 1.093 in-match, 1.215 vs 1.211 pre-match); a 50/50 ensemble with the logit was 0.5% better in CV log-loss and +0.1 pt top-1. Not shipped: it would add a heavy dependency for no measurable gain.

Hold-out results, official GRID data (2026-12-05; `python -m scout.igl_ml`):

| In-match (timeout read) | top-1 (95% CI) | top-3 | log-loss | Brier | ECE |
|---|---:|---:|---:|---:|---:|
| **v2, calibrated** | **46.8% (44.9-48.8)** | **92.6%** | **1.153** | **0.630** | 4.1 |
| v2, raw (T = 1) | 46.8% | 92.6% | 1.152 | 0.629 | 2.6 |
| Repeat their last call | 43.6% | 86.8% | 1.571 | 0.822 | 29.0 |
| Season habit, updated every round | 41.2% | 89.5% | 1.310 | 0.693 | 8.0 |
| v1 baseline (static frequency) | 37.6% | 86.1% | 1.465 | 0.727 | 6.5 |
| v1 back-off model | 37.7% | 87.0% | 1.388 | 0.722 | 9.2 |

| Pre-match (night before) | top-1 (95% CI) | top-3 | log-loss | Brier | ECE |
|---|---:|---:|---:|---:|---:|
| **v2, calibrated** | **38.8% (36.9-40.7)** | **88.8%** | **1.286** | **0.689** | 4.4 |
| Season habit, updated every series | 38.2% | 87.5% | 1.370 | 0.715 | 6.7 |
| v1 baseline (static frequency) | 37.6% | 86.1% | 1.465 | 0.727 | 6.5 |
| v1 back-off model | 37.7% | 87.0% | 1.388 | 0.722 | 9.2 |

What this says, plainly:

* **In-match, v2 beats every baseline**: +5.6 pts top-1 over the always-updated season habit (95% CI +3.6 to +7.6), +3.2 over "repeat their last call" (+1.4 to +5.1), +9.3 over v1's baseline. Its probabilities are better too (log-loss -12%, Brier -9% vs the season habit). Per team: G2 42.6% vs 33.2% (v1 baseline), Sentinels 45.9% vs 38.3%, MIBR 46.8% vs 40.4% (n = 47).
* **Pre-match, v2 ties on top-1** (+0.5 pts, CI -1.5 to +2.8) and only gives better-calibrated probabilities (log-loss -6%, ECE 4.4 vs 6.7). The night before a match, "what they usually do here, recently" is about as good as it gets with this data.
* **Calibration.** Reliability on the in-match hold-out: said 35.6% -> right 34.3% (594 rounds), 44.8% -> 37.0% (771), 54.6% -> 51.1% (411), 64.8% -> 67.5% (314), 74.6% -> 71.4% (189), 83.8% -> 81.7% (71). The 40-50% band is over-confident by about 8 points; the UI shows that band's real hit rate next to the read. The temperature chosen on training folds (T = 0.92, slightly sharper) did **not** help on the hold-out (ECE 2.6 raw vs 4.1 calibrated). We keep the pre-registered choice and report it rather than re-tuning on the hold-out.
* **How often the hold-out was looked at.** Four times: a first run with default parameters, the tuned run, a run after three features (Operator x full buy, no-setup x trailing, same site after a loss) were added because they lowered the **CV** log-loss (1.109 -> 1.094 in-match), and the final run after a bug fix in the pre-match history (the last round of each series reached it one series late; in-match numbers unchanged). No choice was made from hold-out numbers.

### 5. Timeout read (the war room's live mode)

![Timeout read: the game so far, their next call, why, what flips it, and how often reads like it came true](docs/screenshots/10-timeout-read.png)

The in-match signal is the one that held up on unseen rounds, so the war room now has a **Timeout** mode built on it. The coach adds their rounds on this side as they happen (call + won/lost, a click each) and, optionally, where we went last round. The read updates instantly:

* **Their next call** with calibrated odds, the season habit as a tick on each bar, and the map glowing by site with a gold ring for the Operator share.
* **Why**: the push toward the call from each feature group (this game so far, season habit, buy and score, our last round), straight from the model's weights, in log-odds.
* **And after this round**: the read if they win it and if they lose it, flagged when the call would change.
* **How much to trust it**: the reliability dot plot from the hold-out with the current band highlighted, e.g. "37% of reads in the 40-50% band came true (771 unseen rounds)". The honest back-test table is one click below.

All of it is deterministic and costs nothing to run. The model is refitted on all rounds at server start in a background thread (a few seconds) with the CV-chosen parameters; the saved back-test is read from `.cache/igl_eval.json` (git-ignored, regenerate with `python -m scout.igl_ml --write`).

**Why not a counter-plan simulator?** We built one first (`scout/counterplan.py`): our plan (where our early utility goes) against their predicted response, scored on past rounds with the same buy, with a nested Beta back-off and Monte-Carlo intervals. Then we checked whether its payoff table holds on the same unseen 20%: it does not. On full buys, "utility on their setup site while they hold an Operator" won +9.8 pts more than "away from it" in training and -3.9 pts on the hold-out; across all relations the table predicts round outcomes no better than a single base rate (Brier 0.251 vs 0.250). Team-level effects are no larger than noise (z-scores across 54 team-map cells have variance 0.99). A simulator would have shown confident win-rate deltas that are not there, so it is not in the UI. `python -m scout.counterplan` prints the check.

## Run it (one command)

```bash
./run.sh --demo     # judges: SYNTHETIC demo data, works offline, no data download, no API key
./run.sh            # real matches if the official GRID data is cloned next to this repo
```

Both commands create `.venv`, install `requirements.txt` and serve http://127.0.0.1:8765.

| Command | Data | What you see |
|---|---|---|
| `./run.sh --demo` | **Synthetic.** Fictional teams ("Opponent Alpha (synthetic)") on a fictional map, generated in the official GRID envelope schema with planted tendencies | Yellow "SYNTHETIC DEMO DATA" banner; numbers are not real matches |
| `./run.sh` with the data repo present | Official GRID VCT Americas 2025 + Game Changers NA 2026 feeds | "Official GRID data · 115 series · 286 maps" pill; the screenshots in this README |
| `./run.sh` without the data repo | Falls back to the synthetic demo and says so in the terminal | Same as `--demo` |

* If the official data repo is next to this project (see below), the first run ingests it (about 1-2 min for 115 series on 8 cores) and serves real matches.
* Without the data it serves a **clearly-labelled synthetic demo dataset** generated in the official GRID envelope schema (fictional teams, yellow banner), so anyone can try the UI.
* Options: `./run.sh --demo`, `./run.sh --reingest`, `./run.sh --event "Game Changers"`, `--port 9000`.
* Requirements: Python 3.10+. Optional: `ANTHROPIC_API_KEY` (or `~/.config/anthropic/key`) for the Claude-written brief and the war-room agent; both fall back to deterministic text without it.

## Get the official data

The data is public on GitHub but **licensed only to registered hackathon participants, only for the hackathon, and must never be committed to your project repo.**

```bash
cd ..            # clone NEXT TO this project, never inside it
git clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git
cd stl-hackathon-2026-grid-starter
git sparse-checkout set val val-ability-supplements meta     # ~1 GB; or pick event files only
```

The default path is `../stl-hackathon-2026-grid-starter`; override with `STL_DATA_DIR=/path`. Extracts go to `.cache/` (git-ignored).

Three guards keep the data out of git:

1. `.gitignore` covers `.cache/`, `*.zst`, `*.jsonl`, `*.parquet`, the data repo folder.
2. `tests/test_repo_hygiene.py` asks git which files it would track (`git ls-files --cached --others --exclude-standard`) and fails if any of them is GRID data.
3. `scripts/check_no_grid_data.py` is a pre-commit hook: it blocks a commit that stages data by extension, folder, file name, size (> 5 MB) or content (a GRID envelope saved under another name). Install it once after `git init`:

```bash
python3 scripts/check_no_grid_data.py --install     # writes .git/hooks/pre-commit
python3 scripts/check_no_grid_data.py --all         # check everything git would track, any time
```

## How it works (methodology)

1. **Ingest** (`scout/ingest.py`): stream each `events_{series}_grid.jsonl.zst` line by line, replay the state machine (games, rounds, rolled-back games, second feed sessions), and keep per round: sides, winner, win type, every player's loadout at barrier drop (Operator/Odin possession), and spawn positions. Ability casts are joined to the **ability supplement** on `grid_event_id` for precise position and aim (gap-exceeded casts use the nearest frame). Kills keep weapon, both positions and first-kill flag. Times are seconds since the barrier dropped (negative = buy phase). A 250 MB feed becomes ~300 KB.
2. **Map geometry from data** (`scout/store.py`): defender/attacker spawn = median round-start position; plant zones = k-means over every spike plant (3 on Haven/Lotus, 2 elsewhere); the background is the density of all observed positions; off-map samples are clipped to `map.bounds`.
3. **Zones** (`scout/analytics.py`): greedy density clustering (6.5 m radius for utility, 9 m for Operator duels). A zone's frequency is **rounds with at least one cast in it / rounds played on that side**, not raw cast counts, so a spammy agent cannot inflate it.
4. **Evidence**: every number carries numerator, denominator, maps and series, plus its 90% Wilson interval. Confidence uses the Wilson lower bound (high: n >= 30 and bound >= 35%; medium: n >= 12 and bound >= 20%). With fewer than 12 observations the card prints counts only ("4/8 duels") and an Operator zone can be at most *medium*.
4b. **Ranking by deviation** (`scout/insights.py`): for each zone the engine counts how often *other teams fielding the same agent* cast the same ability within the same 6.5 m zone on that map and side (falling back to "any team, same utility class" under 24 comparable rounds). Score = Wilson lower bound of the team's rate minus the league rate. A zone is hidden as *league-standard* when the league rate is >= 60% and the team is less than 10 points above it, or when the team is less than 5 points above the league at any rate. Hidden zones are returned in `suppressed` with both counts.
5. **Operator profiler**: possession from inventories at barrier drop; engagements = Op kills + duels the Op holder lost (+ Op damage); stance compares a defender's position along the spawn-to-spawn axis with the league distribution of defender kill positions on that map (>= 70th percentile = aggressive, <= 40th = passive).
6. **Anti-strat**: rule-based per tendency type and side, and it looks up which of *our* players used a counter tool on that map in the sample. `scout/taxonomy.py` groups the tools by what they do: *reveal* (Recon Bolt, Owl Drone, Haunt: "scan it"), *destroy* (Shock Bolt, Paint Shells, Blast Pack, Aftershock, FRAG/ment, Guided Salvo: "break it"), *disable* (ZERO/point: "suppress it"); for an Operator: *blind*, *smoke*, *stall*.
7. **Coach brief** (`scout/brief.py`): deterministic text by default; with a key, Claude Haiku (`claude-haiku-5-5`) rewrites the top cards. It receives only aggregate card text, never raw events, positions or files. Any API error falls back to the deterministic brief.

Landing locations: GRID gives the caster's position, not where a projectile lands. Placeable utility (trapwire, turret, alarm bot, razorvine...) is placed at the caster, so cast position is a good proxy; for thrown utility the UI shows the cast origin plus an optional aim-direction layer and says so in the legend.

## Tests

```bash
.venv/bin/python -m pytest -q
```

84 tests: replay of the official envelope schema (rounds, sides, loadouts, supplement join, buy-phase timing, rolled-back games), recovery of **planted ground truth** in the synthetic dataset (a trapwire spot set in 70% of defense rounds and an Operator angle used 80% early are found within 3-4 m and +/-15%), filters, insight cards, ranking by deviation (a structural smoke wall planted in every synthetic team must be hidden, the team-specific trapwire must rank first), scan vs destroy counter tools, counts instead of percentages under n = 12, Wilson intervals, brief fallback paths, HTTP API (including path traversal), repo data hygiene (what git would track), a real-data smoke test that runs when the GRID extracts exist locally, and 17 tests for the IGL simulator: the back-off model (a distribution, planted setup recovered, thin contexts back off and say so), the back-test, the three tools (validation, no coordinates leak, citations), the scenario parser, the cost formula, and the agent loop against a mocked client (tool results returned in one message, the 10-turn cap, bad tool input returned as an error, API failure falls back, answers cached and served at $0) plus the two HTTP endpoints; and 18 tests for model v2 and the timeout read: features rebuilt on a truncated history are identical (no look-ahead), a round's own outcome never enters its features, pre-match features stay frozen within a series and include every earlier series, the conditional logit recovers planted weights, log-loss/Brier/reliability on a hand-computed case, the cluster bootstrap, the evaluation scores a strictly later hold-out against every baseline, tuning only ever sees the training part, the saved back-test is invalidated when the data changes, the live read recovers the planted setup and moves with the game so far, input validation, the counter-plan simulator and its out-of-sample check, and the timeout endpoints over HTTP; and 6 tests for the trend check (too few maps or rounds, both directions, the exact permutation p-value, per-map counts adding up to every card's k/n, planted stationary tendencies holding, and a trapwire removed from the latest three maps being flagged and listed in the brief); and 2 for display: a feed's duplicate-name suffix ("MIBR (1)") is dropped only when unambiguous, and counts are pluralised; and 5 for the hosted static demo: the export has every view, is keyless and labelled, passes the GRID-data guard, matches the live API, and the browser ports of utility placement, the timeout read and the scenario parser give the Python engine's answers on 229 filter combinations and 84 game states (run under Node). No test calls the API.

## Project layout

```
scout/       ingest.py  store.py  analytics.py  insights.py  brief.py  server.py  synthetic.py  taxonomy.py
             igl.py (v1 back-off model + back-test)  igl_agent.py (Claude agent, tools, cost log)
             igl_ml.py (v2 model, honest evaluation, timeout read)  counterplan.py (payoff check, not in UI)
web/         index.html  app.js  styles.css      (vanilla JS + canvas, no build step)
tests/       pytest suite
scripts/     check_no_grid_data.py (pre-commit guard, --dir for the demo export), export_static_demo.py + check_demo_names.py (hosted demo)
docs/        screenshots, demo video script, JetBrains workflow notes
```
