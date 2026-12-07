# JetBrains tools: what the rules require, and the three Junie tasks that make it true

## What the rules require

* **Eligibility (Stage One, pass/fail):** the project must be *built or significantly updated using at least one JetBrains tool*: a JetBrains IDE (PyCharm, IntelliJ IDEA, WebStorm, ...), **JetBrains Air** (app, IDE plugin, web or CLI) or **AI coding agent Junie**. Other editors may be used alongside.
* **Judging:** "Technological Implementation: how thoroughly and skillfully does the project use JetBrains tools?" is one of five equally weighted criteria.
* **Submission:** a "Tooling explanation" field (which JetBrains tools, what each did). The rules *encourage* committing the `.idea`, `.junie` or `.air` folder as evidence.
* **Bonus "Best AI-Powered Workflow Story" ($1,000):** a direct URL to a short case study (e.g. `AI_SHOWCASE.md` in the repo, blog, LinkedIn/X post) or a short video showing how JetBrains IDEs / Junie / Air powered the build.

Re-read https://cloud9.devpost.com/rules before submitting; the wording above is a summary.

## Current state (2026-12-05)

Step-by-step version with the exact prompts: `docs/JUNIE_TASKS.md`.

Everything in this repo was written with Claude Code (Anthropic) in a terminal. **No JetBrains tool has been used yet.** There is no `.idea/` folder. `.junie/guidelines.md` is a rules file for Junie, written by Claude Code. Nothing in the README, the submission text or the video may claim JetBrains use until the work below is done.

Three features are deliberately **not implemented** so that they can be real Junie work:

| # | Feature | Why it is a good Junie task |
|---|---|---|
| 1 | Patch filter | Touches every layer once (store, filters, API, UI, synthetic data, tests); small and easy to review |
| 2 | Economy context for Operator buys | Needs a domain decision (buy thresholds) that you make and Junie implements |
| 3 | Per-round utility order view | New endpoint + new tab; shows Junie planning a multi-file change |

## Setup, prompts and acceptance checks

They live in one place only, **`docs/JUNIE_TASKS.md`**, so that the text you paste into Junie cannot drift from the
checks you run afterwards. It has the setup (PyCharm, interpreter, pytest run configuration, Junie reading
`.junie/guidelines.md`), the same loop for every task, the three prompts exactly as they should be pasted, and the
expected test counts: **79** before the work, **84 / 89 / 95** after tasks 1 / 2 / 3. Each prompt was checked against
the code on 5 Dec 2026 (file names, functions, fixtures, synthetic ids, expected counts).

## Optional PyCharm work (no Junie needed)

* **Debugger:** breakpoint in `scout/ingest.py::replay_series` on a series with a rolled-back game; step through the partial-state merge; screenshot the variables pane.
* **Profiler:** profile `python -m scout --reingest --event "Game Changers"`; record the before/after time if you optimise anything.

## Evidence to keep (for the Tooling explanation and the bonus prize)

For each task: the prompt, Junie's plan, the reviewed diff, the green test run, and one sentence on what you corrected. Then:

* Fill `AI_SHOWCASE.md` (timeline and "three moments" are these three tasks).
* Fill "Tooling explanation" in `SUBMISSION.md` and add the JetBrains tags to "Built with".
* Write the 2:35 segment of `docs/DEMO_SCRIPT.md`, `docs/video/narration.txt` and the subtitles; show the PyCharm window with Junie's diff and the green test run in the video.
* Commit `.idea/` (without `workspace.xml`) and `.junie/`.
* State the split plainly: "Initial version: Claude Code. Patch filter, economy context, round order view: Junie in PyCharm, reviewed by me." Misrepresenting tool use risks disqualification.
