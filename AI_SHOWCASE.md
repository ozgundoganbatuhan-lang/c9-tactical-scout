# AI-Powered Workflow Story: two coding agents, one rulebook, and the checks that said no

> Entry for the **Best AI-Powered Workflow Story** bonus. Sections marked **[FOUNDER]** describe the JetBrains work
> and stay empty until it has really happened (`docs/JUNIE_TASKS.md`). Everything else below already happened and is
> checkable in this repository. Do not submit this page with a **[FOUNDER]** marker left in it.

## In one paragraph
C9 Tactical Scout was built by two AI coding agents with different jobs. **Claude Code** (terminal) built the engine
and wrote the rulebook: `.junie/guidelines.md` (what an agent may never do here) and `docs/JUNIE_TASKS.md` (three
features as exact prompts, each with acceptance tests written *before* the code exists). **Junie in PyCharm** then
built those three features against that rulebook **[FOUNDER: one sentence on how it went]**. The human decided what
counts as evidence, reviewed every diff, and rejected work that looked good but failed a check. The story is not "AI
wrote it fast". It is that each agent was boxed in by tests it could not edit, and several times the tests said no.

## Who did what

| Part | Tool | Status |
|---|---|---|
| GRID ingest, utility and Operator analytics, UI, league-baseline ranking, Wilson intervals, data guard | Claude Code | done, 2026-12-03/04 |
| War room: IGL back-off model, Claude agent with 3 tools, v2 next-round model, timeout read | Claude Code | done, 2026-12-04/05 |
| "Is it still true?" trend check on every round-rate card | Claude Code | done, 2026-12-05 |
| Rulebook for the second agent: `.junie/guidelines.md`, `docs/JUNIE_TASKS.md` (prompts + acceptance tests) | Claude Code, reviewed by the founder | done, 2026-12-05 |
| Patch filter (store, filters, API, UI, synthetic data, 5 tests) | Junie in PyCharm | **[FOUNDER]** |
| Operator buy economy (domain thresholds chosen by the founder, 5 tests) | Junie in PyCharm | **[FOUNDER]** |
| Round order view (new endpoint and tab, 6 tests) | Junie in PyCharm | **[FOUNDER]** |
| Debugging / profiling in the IDE | PyCharm | **[FOUNDER, optional]** |
| Evidence definitions, accepting or rejecting every diff | the founder | throughout |

## The workflow
1. **Rules before code.** `.junie/guidelines.md` holds the non-negotiables any agent must follow: no GRID data in the
   repo (a pre-commit guard enforces it), k/n on every number, the LLM never produces a number, run pytest before
   finishing, the war room and the trend check are out of scope.
2. **Prompts with their own tests.** Each Junie task names the files, the functions and the tests by name, with the
   exact counts the synthetic data must produce ("patch 11.00 returns 4 games, 96 rounds"). Before handing them over,
   every name and count in the prompts was checked against the code; that check found three holes in the first draft of
   the prompts (a CSV column the ingest needs, a test fixture that lives in another file, an existing field the new code
   would have overwritten). They were fixed in the prompts, not left for Junie to discover.
3. **Plan, diff, test, decide.** Junie plans in PyCharm, the founder screenshots the plan, reads the diff, runs the
   acceptance checks, then the suite. A diff that loosens an existing test is rejected, whoever wrote it.

## Moments where a check overruled the AI (already happened)
1. **Frequency is not insight.** The first ranking put a Viper wall cast in 99% of rounds on top of every report.
   Every Viper casts it. Comparing each zone with what *other* teams do there (league baseline) moved it to a "hidden as
   league-standard" list with both counts (76/77 vs 426/428), and the real tendency (a turret at 43/77 vs 27% league)
   to the top.
2. **A model that tied the baseline.** The first next-round predictor scored 36.8% top-1 on a chronological hold-out:
   exactly the naive "most frequent play". We reported the tie, rebuilt it with past-only features, time-series CV and a
   hold-out touched once, and it now beats the season habit in-match (46.8% vs 41.2%, +5.6 pts, 95% CI 3.6 to 7.6)
   while only tying it before the match, and the UI says so.
3. **A feature that did not replicate.** A counter-plan simulator needed win-rate payoffs ("utility on their Op site
   wins +9.8 pts"). On unseen rounds the effect was -3.9 pts, no better than a base rate. It was not shipped.
4. **The wrong unit of evidence.** The trend check first used a round-level z-test and flagged about 30% of real cards
   as changed. Rounds inside one map are not independent (same opponent, same plan), so the test was redone at the map
   level, as a permutation test over which maps count as "recent". It now flags 68 of 405 testable cards (17%; chance
   alone would give about 10%), so the UI shows a flag as "check their latest VOD", not as a fact, and does not use it
   to re-rank cards.

## Junie moments [FOUNDER]
For each task, one short paragraph: the prompt (link to `docs/JUNIE_TASKS.md`), what Junie's plan proposed, what you
changed or rejected in its diff and why (one sentence), and the green run.
1. Patch filter: **[FOUNDER]**
2. Operator buy economy: **[FOUNDER]** (include the thresholds you chose and why)
3. Round order view: **[FOUNDER]** (include the opener you read out on real data)

## What we would not delegate
* What counts as evidence: per-round denominators, the league baseline definition, when a sample is "small".
* Accepting a model: hold-out rules were fixed before looking, and a tie is reported as a tie.
* Checking a claim against the raw feed before it goes on screen.

## Numbers
| | |
|---|---|
| Tests | 25 (scaffold) → 36 → 53 → 71 → 77 (trend check) → 79 (display fixes) → **84** (hosted static demo + parity with Python) → **[FOUNDER: count after the three Junie tasks; the task specs add 16 tests, so 100 is expected]** |
| Claude API spend during development | about $0.09 (war-room agent); the engine, the v2 model and the trend check use no LLM |
| Hold-out rounds the timeout read never saw | 2,432 |

## Evidence
* Repository history: one commit per stage, Junie commits named "(Junie in PyCharm, reviewed by …)" **[FOUNDER]**.
* `.junie/guidelines.md`, and `.idea/` without `workspace.xml`, committed once they hold real work **[FOUNDER]**.
* Screenshots: Junie plan, reviewed diff and green run for each task **[FOUNDER]**.
