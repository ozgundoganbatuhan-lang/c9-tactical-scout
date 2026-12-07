# Submit checklist: Cloud9 x JetBrains "Sky's The Limit" 2026

Deadline: **12 Jan 2027, 11:00 am Pacific (19:00 UTC)**. Read on 7 Dec 2026 from the sources below. If the organisers change a page, the Official Rules win.

Sources:
- Official Rules: https://cloud9.devpost.com/rules
- Overview (what to build / what to submit): https://cloud9.devpost.com/
- GRID data licence: `stl-hackathon-2026-grid-starter/LICENSE.md` (repo `cloud9esports/stl-hackathon-2026-grid-starter`), plus its README "License in plain words"
- Riot developer policies (referenced by the rules): https://developer.riotgames.com/policies/general

## What the rules say, point by point

| Topic | Rule (paraphrased, with section) | What it means for us |
|---|---|---|
| JetBrains tool | Rules §4 Project Requirements: build or *significantly update* a working project "using at least one JetBrains tool" (IDE, JetBrains Air or Junie). Stage One of judging is pass/fail on "reasonably applies the required JetBrains tools". | **Blocking.** Do the three Junie tasks in `docs/JUNIE_TASKS.md` in PyCharm. Without them the entry can fail Stage One. |
| JetBrains proof | Repo "must contain all source code ... we encourage committing your .idea, .junie or .air folder as supporting evidence". The text description must say which JetBrains tools were used and what each did. | Commit `.idea/` (not `workspace.xml`) and `.junie/` after the Junie work; fill the PyCharm/Junie lines in the description and the Tooling field. Keep screenshots of plan, reviewed diff and green run. |
| Judging criterion 1 | "How thoroughly and skillfully does the project use JetBrains tools?" (one of five, equally weighted). | Show Junie in the video (the 20 s slot) and in `AI_SHOWCASE.md`. |
| Video length | "should be less than three (3) minutes. Judges are not required to watch beyond three minutes." | Our cut: 2:17.5 with a 20 s placeholder. The founder's Junie shot must keep the total under 3:00. |
| Video content | Show the project functioning on its intended device; public on **YouTube**; link on the form. | Upload as **Public** (not Unlisted). |
| Trademarks / music | Video "must not include third party trademarks, or copyrighted music or other material unless the Entrant has permission". | No logos anywhere (maps are drawn from data, the app icon is our own). Team, player and game names appear only as plain text. No music. |
| AI / synthetic voice | Nothing in the rules forbids it, and nothing requires disclosure. | Allowed. We disclose it anyway: end card of the video + Devpost description ("Narration: synthetic voice, Google Cloud TTS"). |
| Language | Everything in English (or with an English translation). | Done: video, description, captions (`.srt`) in English. |
| Repo | Public GitHub/GitLab/Bitbucket, all code + instructions; open-source licence detectable in the About section. | MIT, public. Check the About box shows "MIT license". |
| Working project | Website: link to a working demo; otherwise a judge-accessible build. Free, unrestricted access until judging ends (3 Feb 2027). | https://c9-tactical-scout.vercel.app (synthetic, keyless) + `./run.sh --demo`. Keep the Vercel project alive until 3 Feb 2027. |
| New vs existing | Must be new or significantly updated after 17 Nov 2026. | New (first commit Dec 2026). |
| Methodology write-up | Required field: short approach + how the tool solves the category problem. | Text ready in `~/Desktop/C9-Devpost-FINAL.md`. |
| Bonus "Best AI-Powered Workflow Story" | Optional. A direct URL to a write-up, blog, social post, short video, or a repo file such as `AI_SHOWCASE.md`, "detailing your team's experience using JetBrains IDEs, AI Coding Agent Junie, or JetBrains Air". Judged on "how clearly and completely they show the team's use of" those tools. | Only JetBrains tools count as eligible tools. `AI_SHOWCASE.md` needs the founder's real Junie story (the `[FOUNDER]` gaps). Claude Code may be mentioned for honesty but is not what is judged. |
| GRID data | Optional for every category. Licence §3(a): no redistribution of the data "or any part or derivative"; §4(b): you **may show your Project, including results, statistics, charts and other outputs derived from the Data**, to judges and organisers and in Hackathon demos; only small excerpts in the submission. README: "Your code, charts, screenshots and aggregate results are fine to commit." §7: no right to use any team/player/league **name, logo or trademark**. §3(c)/§6: no use after the Hackathon Period. | The video may show aggregate GRID results from the local app (we do: back-test table, one trend card), labelled on screen. Never commit `.cache/`, `*.zst`, `*.jsonl`, extracts. The hosted demo stays synthetic. Names appear only as data labels, never as branding. |
| Riot policies | Projects that use or draw on Riot titles must comply with Riot's developer policies; original names/art (stated for games). | No Riot art, logos or UI recreation; map shapes are learned from positions. |
| Eligibility | Individuals of age of majority; residents of Brazil, Quebec, Russia, Crimea, Cuba, Iran, North Korea and sanctioned countries excluded; JetBrains/GRID/Cloud9/Devpost staff excluded. | Founder confirms. |
| AI Ultimate code | Student licences do not activate it; needs an IDE licence, All Products Pack or trial. | Use the hackathon All Products Pack code first, then AI Ultimate. |

## Devpost form fields (from the "What to submit" list)

- [ ] Project name, tagline (elevator pitch)
- [ ] Category: **Category 1 (VAL/GC)**
- [ ] Text description (features + which JetBrains tools did what)
- [ ] Methodology write-up
- [ ] Code repository URL: https://github.com/ozgundoganbatuhan-lang/c9-tactical-scout
- [ ] Working project URL: https://c9-tactical-scout.vercel.app
- [ ] Demo video (YouTube, Public)
- [ ] Testing instructions
- [ ] Built with
- [ ] Image gallery (order and captions in `~/Desktop/C9-Devpost-FINAL.md`)
- [ ] Bonus prize link: `AI_SHOWCASE.md` on GitHub
- [ ] Rules / terms checkbox (founder only)

## Founder steps, in order

1. [ ] **Junie work** (60-90 min per task): `docs/JUNIE_TASKS.md`. Save plan, diff, green-run screenshots; note one correction per task.
2. [ ] Commit `.idea/` (minus personal files) and `.junie/`; `python3 scripts/check_no_grid_data.py` passes; push.
3. [ ] Fill the `[FOUNDER]` gaps in `AI_SHOWCASE.md` and in `~/Desktop/C9-Devpost-FINAL.md` (AI Workflow Story, Tooling, Built with: add `pycharm`, `junie`).
4. [ ] **Video**: the 20 s placeholder in `docs/video/final/c9-v1.mp4` runs **1:52.1-2:12.1** (silent on purpose). Record a 20 s clip of PyCharm + Junie (plan, reviewed diff, green run) with your own voice, 1600x900, as `junie.mp4`, then swap it in (FF = the imageio ffmpeg path):
   ```bash
   cd docs/video/final
   $FF -i c9-v1.mp4 -t 112.1 -c copy a.mp4 && $FF -ss 132.1 -i c9-v1.mp4 -c copy c.mp4
   $FF -i junie.mp4 -vf "scale=1600:900,fps=30,format=yuv420p" -c:v libx264 -crf 18 -c:a aac -ar 48000 -ac 1 b.mp4
   printf "file a.mp4\nfile b.mp4\nfile c.mp4\n" > l.txt && $FF -f concat -i l.txt -c:v libx264 -crf 18 -c:a aac c9-final.mp4
   ```
   Keep the total < 3:00 (now 2:17.5, so up to ~60 s of Junie footage fits). Replace the `[FOUNDER]` cue in `c9-v1.srt` and shift later cues if the slot length changes.
5. [ ] Upload to YouTube as **Public**; title, description and chapters are in `~/Desktop/C9-Devpost-FINAL.md`; upload `c9-v1.srt` as English captions.
6. [ ] Fill the Devpost form from `~/Desktop/C9-Devpost-FINAL.md`; upload gallery images; paste the video link; bonus link.
7. [ ] Tick the rules box and submit **before 11 Jan** (one day of slack). Re-open the public page once to check the video plays.

## Already done (Claude Code)

- Public repo, MIT, 84 tests, hosted synthetic demo, GRID data guard (`scripts/check_no_grid_data.py`).
- Video v1 (narrated, synthetic voice, disclosed) with the Junie slot marked; `.srt`; ≤ 9.5 MB browser-upload copy.
- Devpost text with honest numbers, judge brief `docs/C9-Judge-Brief.pdf`.
