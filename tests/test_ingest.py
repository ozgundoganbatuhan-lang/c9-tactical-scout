import json

from scout.ingest import replay_series, load_supplement


def test_replay_extracts_rounds_sides_loadouts(raw_data):
    feed = raw_data / "val" / "events_900001_grid.jsonl"
    out = replay_series(feed, raw_data / "val-ability-supplements" / "900001.jsonl")
    assert out["series_id"] == "900001"
    assert len(out["games"]) == 2
    g = out["games"][0]
    assert g["map"] == "proving-grounds"
    assert len(g["rounds"]) == 24
    r = g["rounds"][0]
    assert set(r["sides"].values()) == {"attacker", "defender"}
    assert len(r["loadout"]) == 10 and all("op" in v for v in r["loadout"].values())
    assert r["winner"] in g["teams"]


def test_ability_positions_come_from_supplement(raw_data):
    out = replay_series(raw_data / "val" / "events_900001_grid.jsonl",
                        raw_data / "val-ability-supplements" / "900001.jsonl")
    ab = out["games"][0]["abilities"]
    assert ab and all(a[8] == "ok" for a in ab)          # quality flag from the supplement
    supp = load_supplement(raw_data / "val-ability-supplements" / "900001.jsonl")
    assert len(supp) >= len(ab) // 2


def test_round_relative_time_includes_buy_phase(raw_data):
    out = replay_series(raw_data / "val" / "events_900001_grid.jsonl")
    ts = [a[1] for g in out["games"] for a in g["abilities"]]
    assert min(ts) < 0 < max(ts)                          # buy-phase casts are negative seconds


def test_operator_kills_keep_weapon(raw_data):
    out = replay_series(raw_data / "val" / "events_900001_grid.jsonl")
    weapons = {k[4] for g in out["games"] for k in g["kills"]}
    assert "operator" in weapons


def test_rolled_back_game_is_dropped(tmp_path, raw_data):
    lines = (raw_data / "val" / "events_900002_grid.jsonl").read_text().splitlines()
    first_game = next(e["target"]["id"] for l in lines for e in json.loads(l)["events"]
                      if e["type"] == "series-started-game")
    rollback = {"id": "x", "correlationId": "x", "occurredAt": "2026-02-01T00:00:00.000Z", "seriesId": "900002",
                "sequenceNumber": 99999, "events": [{"id": "rb", "type": "series-!started-game",
                                                      "actor": {"type": "series", "id": "900002"}, "action": "!started",
                                                      "target": {"type": "game", "id": first_game}}]}
    p = tmp_path / "feed.jsonl"
    p.write_text("\n".join(lines[:-1] + [json.dumps(rollback), lines[-1]]) + "\n")
    out = replay_series(p)
    assert first_game not in {g["game_id"] for g in out["games"]}
    assert len(out["games"]) == 1
