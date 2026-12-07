"""Smoke test against the official GRID extracts, if they exist locally (skipped in CI / for judges)."""
import pytest

from scout import config, insights
from scout.store import Store

pytestmark = pytest.mark.skipif(not any((config.CACHE_DIR / "derived").glob("*.json")),
                                reason="official GRID data not ingested locally")


@pytest.fixture(scope="module")
def real():
    return Store(config.CACHE_DIR)


def test_cloud9_present_and_maps_have_geometry(real):
    assert real.team_id("Cloud9")
    for name, geo in real.geo.items():
        assert geo.plant_zones, name


def test_real_insights_have_judge_style_evidence(real):
    r = insights.build(real, real.team_id("MIBR"), "icebox", real.team_id("Cloud9"))
    assert any(c["kind"] == "op_zone" for c in r["cards"])
    assert all(c["evidence"]["n"] >= 5 for c in r["cards"])
