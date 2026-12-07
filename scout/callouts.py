"""Optional official site letters for the plant zones learned from the data.

The GRID feed has no site names: plant events carry only a position. Plant zones are therefore
numbered ("Site 1", "Site 2", sorted by x coordinate). Once a human has checked a map against the
in-game minimap, add its letters here and every card, tooltip and report says "B site" instead
of "Site 2". Leave a map out rather than guess.

Example (NOT verified, do not copy blindly):
    SITE_LETTERS = {"icebox": {"1": "B", "2": "A"}}
"""
from __future__ import annotations

SITE_LETTERS: dict[str, dict[str, str]] = {}
