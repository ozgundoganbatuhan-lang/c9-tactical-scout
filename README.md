# C9 Tactical Scout

**Automated VALORANT scouting for coaches: where the opponent puts its utility, when, how often, where its Operator
plays, and what we do about it. Every claim shows the rounds behind it, the league baseline and whether it still holds
in the team's latest maps.**

Built for the *Cloud9 x JetBrains: Sky's The Limit Hackathon 2026*, **Category 1 (VAL/GC): VALORANT Tactical Scouting,
Utility Placement & Operator Profiler**. It combines both featured blueprints (Utility Placement & Ability Analysis
Engine + Operator Tendency & Sniper Profiler) and adds anti-strat counter-plans, self-scouting and an opponent IGL
simulator. MIT licence.

![Tour on the official GRID data: utility placement, Operator profiler, war room, timeout read (MIBR on Icebox)](docs/screenshots/00-tour.gif)

*The tour above is real: official GRID data (VCT Americas 2025 + Game Changers NA 2026, 115 series, 286 maps), MIBR
on Icebox. The 60-second test below uses **synthetic** data instead, because the GRID data may not be redistributed.*

## Why it matters

Before every match, coaches scrub VODs to answer two questions: *where does their sentinel set its trap?* and *where
and when does their Operator player sit?* Tactical Scout answers both from the official GRID match feeds, in seconds,
as sentences a coach can say out loud:

> "MIBR places sentinel setups at zone Pd1 (35 m from Site 2) in **43/77** defense rounds (56%) on Icebox. Mostly
> Turret by cortezia. League baseline in this zone: 116/428 rounds (27%, other teams with Killjoy): +29 points."

And whether it is still true: "MIBR has an Operator in 37/77 defense rounds on Icebox" is a season number. The card
adds **"Less often lately: last 3 maps 8/29 (28%), the 4 before 29/48 (60%) (p=0.06). Check their latest VOD."**

![Trend check on a real card](docs/screenshots/11-trend-check.png)

## Live demo (synthetic data, nothing to install)

**https://c9-tactical-scout.vercel.app**: the full UI (utility placement, Operator profiler, timing, war room with Timeout mode, trend check,
coach brief, printable report) running in the browser on the **synthetic** dataset of `./run.sh --demo`. Every page
carries the banner *"Demo on synthetic data. Real GRID results are in the README/video (licensed data, not
published)."* The GRID data and anything derived from it are not in the bundle; the real numbers are the ones in
**Proof** below. There is no server and no API key: utility filters and the Timeout read run in the browser as ports of
the Python engine (`web/static-demo.js`, checked against Python by `tests/test_static_export.py`), everything else is
precomputed by `scripts/export_static_demo.py`. The Claude agent is off there; war-room answers are labelled
*Model only · static demo: Claude agent off (no API key)*.

## Try it in 60 seconds (offline, no API key, nothing to download)

```bash
git clone https://github.com/ozgundoganbatuhan-lang/c9-tactical-scout && cd c9-tactical-scout
./run.sh --demo        # first run creates .venv; then open http://127.0.0.1:8765
```

1. Yellow **SYNTHETIC DEMO DATA** banner, opponent **Opponent Alpha (synthetic) · 8 maps**, map **Proving Grounds**,
   evidence bar `n = 4 series · 8 maps · 192 rounds · 237 casts`.
2. **Tendencies**, first card (*high confidence*): "Opponent Alpha (synthetic) places sentinel setups at zone Pd1
   (Site 2, back) in 75/96 defense rounds (78%)", 90% CI 70-84%, league baseline 6%, chip **"✓ still holding · last 3
   maps 31/36"**, counter-plan "Scan it with Vale (Sova Recon Bolt) before committing, then break it with Vale (Sova
   Shock Bolt)". At the bottom: "2 league-standard patterns hidden" (the buy-phase smoke wall every synthetic team casts).
3. **Coach brief** → "Pre-match brief · Proving Grounds", tag `deterministic engine (no API key)`, THREATS / GAME PLAN
   / WATCH-OUTS.
4. **War room → Timeout**: click their rounds as they happen; the read updates instantly, with how often reads at
   that confidence came true on unseen rounds.

Real matches: clone the official data repo next to this one and run `./run.sh` (see
[docs/DETAILS.md](docs/DETAILS.md#get-the-official-data)).

## Proof (official GRID data, 2026-12-05)

| Claim | Number |
| --- | --- |
| Tests | **84** pytest tests, no API call (`./run.sh --test`), incl. recovery of planted tendencies in a synthetic feed in the official schema |
| Evidence on every card | k/n rounds, 90% Wilson interval, league baseline for the same zone; under 12 observations counts only ("4/8 duels") |
| Ranking by what is unusual | MIBR's buy-phase Viper wall (76/77) is hidden because every Viper team casts it (426/428); the turret at Pd1 (43/77 vs 27% league) is the top card |
| Trend check | 405 testable cards, 68 flagged at p <= 0.10 (17% vs about 10% by chance): a flag means "check the latest VOD", never a re-rank |
| Timeout read (in-match model) | right **46.8%** of the time on 2,432 later rounds never used for fitting, vs **41.2%** for the always-updated season habit (+5.6 pts, 95% CI +3.6 to +7.6) and 43.6% for "repeat their last call" |
| What did not work, reported | the first next-round model tied the naive baseline (36.8% vs 36.8%); pre-match, v2 only ties the season habit; a counter-plan simulator did not replicate on the hold-out and was not shipped |

## How it works

1. **Ingest** (`scout/ingest.py`) streams each GRID `.jsonl.zst` feed, replays the state machine (rounds, sides,
   rolled-back games) and keeps per round the loadouts at barrier drop, spawn positions, ability casts joined to the
   official ability supplement (precise position and aim), kills and plants. A 250 MB feed becomes ~300 KB.
2. **Map geometry from data**: spawns from round-start positions, plant zones from k-means over spike plants, the map
   silhouette from the density of every recorded position. No Riot map art.
3. **Zones and evidence**: density clustering of casts; a zone's frequency is *rounds with a cast / rounds on that
   side*, so a spammy agent cannot inflate it. Confidence comes from the Wilson lower bound.
4. **Ranking by deviation** from the league baseline: other teams fielding the same agent, same ability, same zone.
5. **Operator profiler**: possession per side, holders and hand-offs, duel zones and timing, aggressive vs passive
   stance against the league's distribution on that map, win rate with vs without the Op.
6. **Anti-strat**: each card ends with a counter-plan that names which Cloud9 players actually brought the right tool
   on that map ("scan it with mitch (Sova Recon Bolt), then break it with OXY (Raze Blast Pack)").
7. **War room**: a conditional-logit model with past-only features reads the opponent's next call from the game so
   far (Timeout), and an optional Claude agent answers pre-match what-ifs through three tools, citing real round ids.
   Without an API key everything falls back to deterministic text.

Full methodology, the model evaluation protocol and the feature table: [docs/DETAILS.md](docs/DETAILS.md).

## Honest limits

* **JetBrains:** no JetBrains tool has been used yet. The three features reserved for Junie (patch filter, Operator buy
  economy, round order view) are deliberately not built; `docs/JUNIE_TASKS.md` has the exact prompts and tests.
* The 60-second test runs on synthetic data; real numbers need the official GRID data, which is licensed to registered
  participants and is never committed here (`.gitignore`, `tests/test_repo_hygiene.py` and the
  `scripts/check_no_grid_data.py` pre-commit hook all guard it).
* GRID gives the caster's position, not where a projectile lands: placeable utility is placed at the caster, thrown
  utility shows the cast origin plus an optional aim layer.
* Sites are numbered ("Site 2, back"), not lettered: the feed has no callout names. VCT Americas 2025 movement is
  sampled at 1 Hz, so its positions are less precise.
* The league baseline is the dataset on disk, not all of professional VALORANT.
* The trend check splits maps by date only; it cannot tell a real change from a different opponent pool or patch.
* Pre-match, the next-round model only ties the season habit; the UI says so. No coach has used it in a real prep yet.
* Coordinates are drawn in GRID's frame; orientation may differ from the in-game minimap.

## Details

* [docs/DETAILS.md](docs/DETAILS.md): features, war room (v1 back-off model, v2 model and its hold-out tables, timeout
  read), run options, getting the official data, methodology, test list, layout.
* [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md): the video script. [AI_SHOWCASE.md](AI_SHOWCASE.md): the AI workflow story.
* Hosted demo: rebuild with `.venv/bin/python scripts/export_static_demo.py`, check with
  `python3 scripts/check_no_grid_data.py --dir dist/demo` and `.venv/bin/python scripts/check_demo_names.py dist/demo`
  (real team/player names from the local GRID extracts must not appear), then `cd dist/demo && npx vercel --prod --yes`.
* Screenshots in `docs/screenshots/` were retaken on 2026-12-05 from the current build: `01`-`05`, `07` (375 px phone),
  `08` (printable report), `09`-`11` on the official GRID data, `06` in synthetic demo mode.

Code: MIT (see `LICENSE`). The GRID data is not included and remains under its own license. VALORANT is a trademark of
Riot Games, Inc. This project is not endorsed by Riot Games or Cloud9.
