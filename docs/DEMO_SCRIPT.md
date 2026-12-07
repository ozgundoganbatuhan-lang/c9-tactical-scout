# Demo video script (2:58 at most; 313 words, about 2:37 at a calm 120 words a minute)

Record at 1600x1000 or 1920x1080, real GRID data loaded (`./run.sh`, not `--demo`). Your own voice, no copyrighted
music, no Riot or Cloud9 logos. Upload to YouTube as **Public**. If you run long, cut a pause, not a number.

**The first 20 seconds carry the difference.** Every scouting entry shows what a team does. Ours also shows how sure to
be: the rounds behind each card, the league baseline, and whether the pattern still holds in the team's latest maps.
The MIBR Operator card at 1:00 is the proof on real data: 37/77 over the season, but 8/29 in the last three maps.

| Time | Screen | Voice-over |
|---|---|---|
| 0:00-0:20 | Title card "C9 Tactical Scout" (2 s), then the app on Icebox vs MIBR, cards column in view; point at the n, the league tick and the "still holding" chip of the top card | "Scouting tools tell you what a team does. This one also tells you how sure to be: every card shows the rounds behind it, how it compares with the league, and whether it still holds in their latest maps. All from the official GRID data." |
| 0:20-0:45 | Utility tab, Defense, Placeable. Hover zone Pd1; point at the league-baseline marker on the card | "MIBR on Icebox: seven maps, seventy-seven defense rounds. The map is drawn from the data. Cards are ranked by how far a team deviates from the league. Top card: a Killjoy turret at Pd1 in forty-three of seventy-seven rounds. Other Killjoy teams: twenty-seven percent." |
| 0:45-1:00 | Click the Pd1 card, show the counter-plan | "Each card ends with a plan for us, built from what Cloud9 actually brought: scan it with mitch's Recon Bolt, then break it with OXY's Blast Pack." |
| 1:00-1:30 | Operator tab. In the Tendencies column, point at the Op-rate card's orange "less often lately" line. Then the O3 zone card ("small sample n=8") | "The Operator profiler: MIBR has an Op in thirty-seven of seventy-seven defense rounds. But look: in their last three maps, only eight of twenty-nine. The season number hides a change, and the card says so. On zone O3, aspas takes four of eight duels in the first twenty seconds. Small sample, so it is marked as one." |
| 1:30-1:45 | Switch to Self-scout, Haven; open "league-standard patterns hidden" | "Same engine on ourselves: our turret at Pd1 on Haven, forty-seven of eighty-one rounds. Opponents can prepare for that. Our Viper wall is hidden: every team casts it." |
| 1:45-2:00 | War room (MIBR, Icebox), Before the match. Click the cached preset "If we stack Site 2 early, where does their Operator go on defense?" | "The war room plays their in-game leader. Before the match, Claude answers what-ifs through our model's tools, and cites the actual rounds." |
| 2:00-2:25 | Click Timeout, preset "S2 + Op twice, lost both"; point at the call, then the gold dot plot | "Mid-match, it reads them live. They held Site 2 with the Op and lost twice: the read is Site 2 plus Op again. On two thousand rounds it never saw, it was right forty-seven percent of the time, against forty-one for their season habit. And it tells you how often reads at this confidence came true." |
| 2:25-2:35 | Coach brief modal, then Printable report | "One click turns the cards into a pre-match brief." |
| 2:35-2:50 | JetBrains segment: PyCharm with a Junie diff and the green test run | Written and recorded only after the Junie work (one line in SUBMISSION.md, "Founder fills before submit"): name the three features Junie built and the test count after them. |
| 2:50-2:58 | End card: repo URL | "C9 Tactical Scout: less VOD scrubbing, more prep." |

Numbers were read from the engine on 2026-12-05 (VCT Americas 2025 + Game Changers NA 2026 extracts): MIBR Icebox
Pd1 43/77 (league 27%), Op 37/77 with "less often lately: last 3 maps 8/29, the 4 before 29/48 (p=0.06)", aspas O3
4/8 duels at 0-20 s, Cloud9 Haven Pd1 47/81 (other Killjoy teams 24/80). Re-check each one on screen before
recording: the script follows the screen. `docs/video/narration.txt` and `docs/video/subtitles.en.srt` carry the same
text; the subtitle timings are estimates, re-time them against your recorded voice.

The 2:35 segment has no subtitle yet: add it from your own words once the three Junie tasks in `docs/JUNIE_TASKS.md` are done.

Timeout shot: needs no API and no cache; the numbers come from `.cache/igl_eval.json` (run
`python -m scout.igl_ml --write` once if the evidence bar says the calibration check is loading).

War-room shot: ask the preset question once before recording so the answer is cached (`.cache/igl_agent/answers/`);
the recording then shows it instantly and costs $0. Without a key, skip the question and show the site odds only.

Tips: rehearse with a timer; slow mouse movements; browser zoom 110%.
