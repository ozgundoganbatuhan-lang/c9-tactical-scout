# Project guidelines for AI coding agents (Junie / JetBrains Air)

- Never add GRID data (`*.zst`, `*.jsonl`, extracts, `meta/` copies) to this repo. Data lives in `../stl-hackathon-2026-grid-starter` (or `STL_DATA_DIR`); derived files go to `.cache/` (git-ignored).
- Every number shown to coaches must carry its evidence (k/n rounds, maps, series). Frequencies are per round, not per cast.
- Keep the LLM optional: the deterministic engine produces all numbers; `scout/brief.py` may only rewrite cards and must fall back on any error. Send only aggregate card text to the model.
- Run `.venv/bin/python -m pytest -q` before finishing a task; add tests for new analytics (use `scout/synthetic.py` with planted ground truth).
- Front end is vanilla JS + canvas in `web/`; no build step, no external CDNs.
- Dependencies: standard library, numpy, orjson, zstandard, anthropic, pytest. Do not add others.
- The war room (`scout/igl.py`, `scout/igl_ml.py`, `scout/igl_agent.py`, `scout/counterplan.py`, the war-room code in `web/app.js`) is out of scope unless a task says otherwise. Never tune `igl_ml` on its hold-out.
- The trend check (`trend()` in `scout/insights.py`, the `by_game` lists in `utility()` and `operator()`) is out of scope too: keep `by_game` intact when you edit those functions; it follows every filter on its own.
