"""One entry point: `python -m scout` (or ./run.sh).

1. If extracts from the official GRID data exist in .cache/derived -> serve them.
2. Else if the official data repo is found (STL_DATA_DIR or ../stl-hackathon-2026-grid-starter)
   -> ingest it once, then serve.
3. Else -> build a clearly-labelled SYNTHETIC demo dataset and serve that.
"""
from __future__ import annotations

import argparse

from . import config
from .ingest import ingest
from .server import serve
from .store import Store
from .synthetic import DEMO_VERSION, build_demo_cache


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scout", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="force the synthetic demo dataset")
    ap.add_argument("--reingest", action="store_true", help="re-run ingest over the local GRID data first")
    ap.add_argument("--event", default=None, help="only ingest series whose event contains this text")
    ap.add_argument("--host", default=config.HOST)
    ap.add_argument("--port", type=int, default=config.PORT)
    a = ap.parse_args(argv)

    derived = config.CACHE_DIR / "derived"
    if a.demo:
        demo = config.CACHE_DIR / "demo"
        stamp = demo / "DEMO_VERSION"
        fresh = stamp.exists() and stamp.read_text().strip() == DEMO_VERSION
        if not fresh or not (demo / "derived").exists() or not any((demo / "derived").glob("*.json")):
            print("Building the SYNTHETIC demo dataset (fictional teams, not real matches)...")
            build_demo_cache(demo)
        store = Store(demo)
    else:
        have_data = (config.DATA_DIR / "val" / "series.csv").exists()
        if have_data and (a.reingest or not derived.exists() or not any(derived.glob("*.json"))):
            ingest(config.DATA_DIR, config.CACHE_DIR, a.event, force=a.reingest)
        if derived.exists() and any(derived.glob("*.json")):
            store = Store(config.CACHE_DIR)
        else:
            print(f"Official GRID data not found at {config.DATA_DIR}; serving the SYNTHETIC demo dataset.\n"
                  "See README > 'Get the official data' to use real matches.")
            return main(["--demo", "--host", a.host, "--port", str(a.port)])
    serve(store, a.host, a.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
