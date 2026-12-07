# Junie tasks: exact steps for the founder

Three features are deliberately **not built** so that you build them yourself in **PyCharm with Junie**. The hackathon requires the project to be "built or significantly updated using at least one JetBrains tool", and "how thoroughly and skillfully does the project use JetBrains tools?" is one of the five judging criteria. Claude Code must not write these three; do not ask it to.

| # | Feature | Branch | New tests | Suite after |
|---|---|---|---:|---:|
| 1 | Patch filter | `junie/patch-filter` | 5 | 84 |
| 2 | Economy context for Operator buys | `junie/op-economy` | 5 | 89 |
| 3 | Per-round utility order view ("Round order" tab) | `junie/round-order` | 6 | 95 |

Starting point: **84 tests** (`./run.sh --test`). Every prompt below was checked against the code on 5 Dec 2026: file names, functions, fixtures, synthetic ids and the expected counts exist as written. If a count differs on your machine, stop and compare before letting Junie continue.

Plan about 60-90 minutes per task including review. Do them in this order: each one is smaller to review than the next.

Background and acceptance rationale: `docs/JETBRAINS_WORKFLOW.md`. The prompts below are the same text, copied here so this page is all you need.

---

## Step 0: once, before the first task (about 30 min)

1. Join the hackathon on Devpost (cloud9.devpost.com) if you have not. Wait for the JetBrains trial codes by email (All Products Pack + AI Ultimate; up to 5 business days). A student licence does **not** activate the AI Ultimate code: use the hackathon code.
2. Install **PyCharm** (Professional), sign in with the JetBrains account that holds the code.
3. Enable **Junie**: Settings > Plugins > Marketplace > "Junie" > Install, restart; then open the Junie tool window (right sidebar). Sign in if asked.
4. In a terminal, in the project folder:
   ```bash
   cd c9-tactical-scout        # the folder you cloned
   git init                                   # only if `git status` says "not a git repository"
   python3 scripts/check_no_grid_data.py --install   # data guard runs on every commit
   git add -A && git commit -m "Baseline before Junie work (Claude Code)"
   ```
   Check `git status` shows no `.cache/`, `*.zst` or `*.jsonl` files before that commit. The guard also blocks them.
5. **File > Open** the folder in PyCharm. Settings > Project > Python Interpreter > Add > Existing > `.venv/bin/python`.
6. Add a run configuration: Run > Edit Configurations > + > Python tests > pytest, target `tests/`, working directory = project root. Run it. Expect **84 passed**. Screenshot the green run (evidence #1).
7. Open Junie and ask it: `Read .junie/guidelines.md and summarise the project rules.` It must mention: no GRID data in the repo, k/n on every number, run pytest before finishing, and that the trend check is out of scope. Screenshot (evidence #2). If it does not see the file, check Junie's settings for "guidelines" and point it at `.junie/guidelines.md`.

## For every task: the same loop

1. `git switch -c <branch>` (names in the table above). In PyCharm, check the branch name in the status bar.
2. In the Junie window, choose the mode that **plans and edits** (not "Ask"), paste the prompt **exactly**, send.
3. When Junie shows its plan: **screenshot it** (evidence). Read it. If the plan touches `scout/igl.py`, `scout/igl_ml.py`, `scout/igl_agent.py`, `scout/counterplan.py` or the war-room code in `web/app.js`, reply: `Do not change the war room or the IGL model files; they are out of scope.` and let it re-plan.
4. Let it work. When it says it is done, open **Git > Commit** (or the Junie diff view) and review every file. Write down in a notes file anything you change or reject, with one sentence why. This is the most valuable part of the workflow story.
5. Run the acceptance checks for the task (below), then the whole suite from your run configuration.
6. If something fails, paste the failing test output into Junie: `This test fails: <output>. Fix the code, not the test, unless the test contradicts the prompt.` Never accept a diff that loosens an existing test's tolerance.
7. Commit: `git commit -am "<Feature> (Junie in PyCharm, reviewed by <your name>)"`. Merge into main: `git switch main && git merge --no-ff <branch>`.
8. Save the evidence: prompt (this page), plan screenshot, reviewed diff (screenshot or `git show --stat`), green test run screenshot, your one-sentence correction.

---

## Task 1: patch filter (branch `junie/patch-filter`)

Paste into Junie:

```
Add a "patch" filter end to end. Follow .junie/guidelines.md.

1. scout/synthetic.py, build_dataset(): also write meta/games.csv with columns
   title,game_id,patch,session_valid. title is "val" on every row (scout/ingest.py _patches()
   ignores rows without it). Game ids are "<series_id>-g1" and "<series_id>-g2".
   Series 900001-900003 are patch "11.00", series 900004-900006 are patch "11.01".
   session_valid is "True". Bump DEMO_VERSION.
2. scout/store.py, Store.games_for(): add a keyword argument patch: str | None = None.
   When set, keep only games whose g["_patch"] equals it. Add Store.patches_for(team)
   returning the sorted list of distinct non-empty patches in that team's games.
3. scout/analytics.py: add patch: str | None = None to the Filters dataclass, read it in
   Filters.from_query (query key "patch"), and pass f.patch to every store.games_for(...)
   call in sample(), utility(), operator() and roster().
4. scout/insights.py, build(): accept patch=None and pass it into every Filters(...) it
   creates. scout/server.py App.insights(): pass f.patch.
5. scout/server.py App.roster(): add "patches": store.patches_for(team) to the response
   (compute it WITHOUT applying the patch filter, so the dropdown never empties itself).
6. web/index.html: in the "Sample" section add <select id="patch"> with first option
   "All patches". web/app.js: add patch to state, fill the select from roster.patches in
   onTeamChange(), send it in baseParams(), and refresh(true) on change.
7. The evidence bar must show the patch when one is selected, e.g. "· patch 11.00".
8. Do not change the league baseline functions: the baseline stays league-wide.
9. Do not change the trend check (trend() in scout/insights.py, the "by_game" lists in
   utility() and operator()): it reads the filtered games, so it follows the patch filter
   on its own.

Write tests in tests/test_patch_filter.py. Use the `store` fixture from tests/conftest.py.
The `base` fixture (a live server URL) and the `get()` helper are defined in
tests/test_server.py, not in conftest.py: copy both into the new file.
- test_games_for_filters_by_patch: store.games_for("t-alpha", patch="11.00") returns 4 games,
  patch="11.01" returns 4 games, patch=None returns 8, patch="99.99" returns [].
- test_patches_for_team: store.patches_for("t-alpha") == ["11.00", "11.01"].
- test_utility_sample_shrinks_with_patch: utility(Filters(team="t-alpha",
  maps=["proving-grounds"], patch="11.00"))["sample"] has maps == 4 and rounds == 96.
- test_patch_filter_over_http: GET /api/utility?team=t-alpha&map=proving-grounds&patch=11.01
  returns sample.maps == 4; GET /api/roster?team=t-alpha&patch=11.01 still lists both patches.
- test_insights_accept_patch: insights.build(..., patch="11.00") returns cards whose
  evidence n never exceeds 48 for side-specific round cards.

Run .venv/bin/python -m pytest -q. All existing 84 tests must still pass.
```

Acceptance checks (you, not Junie):

- [ ] `.venv/bin/python -m pytest -q tests/test_patch_filter.py` → 5 passed.
- [ ] Full suite → **89 passed** (including `tests/test_trend.py`, untouched).
- [ ] `./run.sh --demo`, open http://127.0.0.1:8765: the Sample section has a patch dropdown "All patches / 11.00 / 11.01"; choosing 11.00 changes the evidence bar from `8 maps · 192 rounds` to `4 maps · 96 rounds · patch 11.00`.
- [ ] `./run.sh` (real data): MIBR shows real patch values; choosing one changes the card counts.
- [ ] `python3 scripts/check_no_grid_data.py --all` passes (Junie must not have copied `games.csv` from the data repo).

## Task 2: economy context for Operator buys (branch `junie/op-economy`)

Before pasting, decide the buy thresholds with your coach. The prompt uses eco < 10,000 <= force < 20,000 <= full (team total at barrier drop). Change the numbers in the prompt if you want others; the tests in the prompt assume these.

Paste into Junie:

```
Add economy context to the Operator profiler. Follow .junie/guidelines.md.

Definitions (put them in scout/analytics.py as constants with a comment):
  team loadout value of a round = sum of loadout[pid]["value"] over that team's players
  BUY_TYPES: "eco" < 10000 <= "force" < 20000 <= "full"
  A round where any value is missing is "unknown" and is excluded from the percentages
  but counted and reported.

1. scout/analytics.py: add buy_type(round, game, team) -> "eco" | "force" | "full" | "unknown".
2. In operator() (keep its existing "by_game" key and the lines that fill it): return a new key "economy":
     {"eco":   {"rounds": n, "op": k, "pct": ..., "ci": [lo, hi]},
      "force": {...}, "full": {...}, "unknown": {"rounds": n}}
   computed over the same rounds as "rate" (respect f.side). pct is None when rounds == 0.
   Use ci_pct() for the interval. Also return "op_non_full": the number of Op rounds bought
   on an eco or force round.
3. scout/insights.py, op_rate cards: append one sentence to `detail`, using rate_text() so
   that small samples show counts: "Op by buy type: full 61/70 rounds (87%), force 3/14
   rounds (21%), eco 0/12 rounds (0%)." If op_non_full >= 3 add to the counter-plan:
   "They force the Op on broken buys (k rounds): do not assume a rifle round after they lose."
4. web/app.js renderBelow(), operator tab: add a stat block "Op by buy type" with one hbar
   per buy type showing k/n (and % only when n >= 12).
5. scout/synthetic.py: make loadoutValue realistic so the tests have something to find:
   800 per player in pistol rounds (1 and 13), 1500 per player in rounds 2 and 14, 4500 per
   player in every other round, same for both teams. The existing rule "no Operator in
   rounds 1 and 13" stays; also forbid the Operator in rounds 2 and 14, but still call
   rng.random() for those rounds and discard the result, so the random stream and the
   planted ground truth in TRUTH are unchanged elsewhere. Bump DEMO_VERSION.

Tests in tests/test_op_economy.py:
- test_buy_type_thresholds: 5 players x 800 -> "eco"; 5 x 2500 -> "force"; 5 x 4500 -> "full";
  a missing value -> "unknown".
- test_economy_buckets_partition_rounds: for operator(store, Filters(team="t-alpha",
  maps=["proving-grounds"], side="defender")), sum of rounds over eco/force/full/unknown ==
  rate["defender"]["rounds"], and sum of op over eco/force/full == rate["defender"]["op"].
- test_no_op_on_eco_in_synthetic: for t-alpha over both sides, economy["eco"]["op"] == 0 and
  economy["eco"]["rounds"] == 32 (rounds 1, 2, 13, 14 on 8 maps), economy["force"]["rounds"] == 0,
  economy["full"]["rounds"] == 160.
- test_op_rate_card_mentions_buy_types: the defender op_rate card detail contains
  "Op by buy type" and every "k/n" in that sentence has k <= n.
- test_small_bucket_shows_counts: with last_n=1 the buy-type sentence contains no "%" for a
  bucket with fewer than 12 rounds.

Run the full suite. test_operator_profiler_recovers_spot_and_timing must still pass.
```

Acceptance checks:

- [ ] `tests/test_op_economy.py` → 5 passed. Full suite → **94 passed**.
- [ ] `tests/test_analytics.py::test_operator_profiler_recovers_spot_and_timing` still passes with its original tolerances.
- [ ] `tests/test_igl.py` and `tests/test_igl_ml.py` still pass. This task changes the synthetic buy values (rounds 2 and 14 become half-buys), which the war-room models read. If one of them fails, paste the output into Junie with: `The synthetic economy change broke this IGL test. Explain why before changing anything.` Accept a test change only if the old assertion depended on every synthetic round being a full buy; write that down.
- [ ] Demo: Operator tab shows "Op by buy type"; the eco row reads `0/…`.
- [ ] Real data, MIBR on Icebox: the three buckets add up to the 77 defense rounds shown in "Op rounds on defense". Check one force-buy Op round by hand in the raw feed and note its series id and round (the manual check you can document).
- [ ] The brief still falls back without a key (`tests/test_insights_brief.py`).

## Task 3: per-round utility order view (branch `junie/round-order`)

Paste into Junie:

```
Add a per-round utility order view. Follow .junie/guidelines.md.

1. scout/analytics.py: add sequence(store, f: Filters) -> dict. Requires exactly one map and
   a side (raise ValueError otherwise). For each round of f.team on that map and side:
     {"game_id", "round", "won": round["winner"] == f.team, "date": game["_series"]["date"],
      "casts": [{"t", "ability", "cls", "player", "agent"} ...]}   sorted by t ascending,
   only casts by f.team, excluding utility_class == "other", honouring f.t0/f.t1, f.player,
   f.agent, f.cls like utility() does.
   Also return:
     "openers": the most common ordered tuple of the first 3 abilities cast at t >= 0,
        as [{"pattern": ["haunt", "toxic-screen", "paint-shells"], "k": rounds, "n": rounds
        with at least 3 such casts, "ci": ci_pct(k, n), "won": rounds won}], top 5.
     "first_cast": per utility class, the median t of the first cast of that class in a
        round and the number of rounds it is based on.
     "sample": sample(store, f).
2. scout/server.py: route /api/sequence -> App.sequence. 400 when no single map or no side.
3. web/index.html: add a tab button "Round order" after "Timing", written like the others
   (<button data-tab="order" aria-pressed="false">Round order</button>). web/app.js: when that tab
   is active, replace the #below panel with one row per round (newest first, max 40):
   a 0-100 s time axis, one dot per cast coloured with CLASS_COLOR, a title tooltip
   "12s Haunt (Lynx)", a W/L marker, and above the rows the top 3 openers as
   "Haunt > Toxic Screen > Paint Shells in 9/31 rounds (29%, 90% CI 18-44%)". When n < 12
   show the counts only, with no percentage (reuse SMALL_N). If no side is selected show the hint
   "Pick Defense or Attack to see the round order." and do not call the API.
4. Keep the canvas map as it is on this tab (draw the timing overlay).

Tests in tests/test_sequence.py:
- test_sequence_requires_map_and_side: ValueError without side; HTTP 400 for
  /api/sequence?team=t-alpha&map=proving-grounds.
- test_casts_sorted_and_owned: every round's casts are sorted by t and every player in them
  belongs to t-alpha.
- test_round_count_matches_sample: len(rounds) == sample["rounds"] == 96 for
  team=t-alpha, map=proving-grounds, side=defender.
- test_openers_are_consistent: for each opener, 0 < k <= n <= 96, len(pattern) == 3, and
  ci[0] <= round(100*k/n) <= ci[1].
- test_time_window_applies: with t0=0, t1=20 every cast has 0 <= t <= 20.
- test_sequence_over_http: GET /api/sequence?...&side=defender returns 200 and "openers".

Run the full suite.
```

Acceptance checks:

- [ ] `tests/test_sequence.py` → 6 passed. Full suite → **100 passed**.
- [ ] Demo: the "Round order" tab lists 40 rows for Opponent Alpha on defense; hovering a dot shows time, ability and player; with "Both" selected the hint appears and the browser network tab shows no `/api/sequence` call.
- [ ] The War room tab still works in both modes (Before the match, Timeout): Junie adds a tab next to it and must not break it.
- [ ] Real data: MIBR, Icebox, Attack. Read the top opener out loud. If it starts with a buy-phase ability, the `t >= 0` rule was not applied: reject.
- [ ] No new dependency in `requirements.txt`, no CDN link in `web/`.

---

## After the three tasks (about 45 min)

1. Run the full suite in PyCharm: **100 passed**. Screenshot.
2. `AI_SHOWCASE.md`: fill the JetBrains rows of the timeline (one per task: prompt, plan, what you corrected, tests added) and the "three moments".
3. `SUBMISSION.md`: fill "Tooling explanation" (PyCharm: what you did in the IDE; Junie: the three features, tests added, what you changed in its diffs), add the JetBrains tags to "Built with", update the test count in "How we built it" and "Validation" from 84 to the real number.
4. `README.md`: test count in "Tests" (84 → real number) and the three features in the Features table.
5. `docs/DEMO_SCRIPT.md` and `docs/video/narration.txt`: replace the bracketed JetBrains line with what you really used.
6. Commit `.idea/` (without `workspace.xml`) and `.junie/`.
7. State the split plainly everywhere: "Initial version, war room, timeout read and trend check: Claude Code. Patch filter, Op buy economy, round order view: Junie in PyCharm, reviewed by me."

## If Junie gets stuck

* It edits tests to make them pass: reject, say `Do not edit existing tests. Fix the implementation.`
* It adds a library: reject, say `No new dependencies. Standard library and numpy only.`
* It asks for GRID files: never paste or copy data into the repo. Point it at the synthetic dataset (`scout/synthetic.py`).
* It runs out of context on Task 3: split it. First prompt items 1-2 plus the tests, commit, then items 3-4 in a second prompt.
