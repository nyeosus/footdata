"""PFF FC World Cup 2022 on the real download (skipped unless FOOTDATA_PFF_PATH is set).

FOOTDATA_PFF_PATH="~/Downloads/FIFA World Cup 2022" uv run pytest -m pff
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import footdata as fd
from footdata import cache, schema

ROOT = os.environ.get("FOOTDATA_PFF_PATH")
pytestmark = [
    pytest.mark.pff,
    pytest.mark.skipif(not ROOT, reason="set FOOTDATA_PFF_PATH to the PFF download"),
]
ARGS = ("pff", "World Cup", "2022")
MEXICO_POLAND = "3818"  # complete in the first download part (metadata, roster, tracking)


@pytest.fixture(autouse=True)
def real_pff(monkeypatch: pytest.MonkeyPatch) -> None:
    cache.set_cache_dir(None)  # reuse the real cache: a full match takes minutes to parse
    monkeypatch.setenv("FOOTDATA_PFF_PATH", str(Path(str(ROOT)).expanduser()))


def test_matches_have_team_ids() -> None:
    m = fd.matches(*ARGS)
    row = m[m["match_id"] == f"pff:{MEXICO_POLAND}"].iloc[0]
    assert (row["home_team"], row["away_team"]) == ("Mexico", "Poland")
    assert row["home_team_id"].startswith("pff:")


def test_full_match_tracking_validates_and_joins_lineups() -> None:
    tr = fd.load(*ARGS, kind="tracking", match_ids=[MEXICO_POLAND], progress=False)
    schema.validate(tr, "tracking")
    assert tr["frame"].nunique() > 170_000  # ~30 fps over ~100 minutes
    players = tr[tr["entity"] == "player"]
    assert players.groupby("frame").size().median() == 22
    lu = fd.load(*ARGS, kind="lineups", match_ids=[MEXICO_POLAND])
    assert set(players["player_id"]) <= set(lu["player_id"])
    assert lu[lu["is_starter"]].groupby("side", observed=True).size().tolist() == [11, 11]
    ball = tr[tr["entity"] == "ball"]
    # broadcast tracking: the ball is usually located while in play
    assert ball.loc[ball["ball_state"] == "alive", "x"].notna().mean() > 0.9


def test_derived_metadata_equals_real_metadata_where_both_exist() -> None:
    import json

    from footdata.adapters.pff import PffAdapter, derive_metadata

    root = Path(str(ROOT)).expanduser()
    checked = 0
    for meta_file in sorted((root / "Metadata").glob("*.json")):
        game = meta_file.stem
        events = root / "Event Data" / f"{game}.json"
        tracking = root / "Tracking Data" / f"{game}.jsonl.bz2"
        if not (events.exists() and tracking.exists()):
            continue
        real = json.loads(meta_file.read_text())
        real = real[0] if isinstance(real, list) else real
        derived = derive_metadata(game, events, tracking)[0]
        assert derived["fps"] == real["fps"]
        assert derived["homeTeam"]["id"] == str(real["homeTeam"]["id"])
        assert derived["awayTeam"]["id"] == str(real["awayTeam"]["id"])
        assert derived["homeTeamStartLeft"] == real["homeTeamStartLeft"]
        pitch = real["stadium"]["pitches"][0]
        assert derived["stadium"]["pitches"][0] == {
            "length": pitch["length"],
            "width": pitch["width"],
        }
        checked += 1
    assert PffAdapter.key == "pff" and checked >= 1


MOROCCO_PORTUGAL = "10512"  # no Metadata file in the download: derived from Event Data


def test_morocco_portugal_loads_with_derived_metadata() -> None:
    m = fd.matches(*ARGS).set_index("match_id").loc[f"pff:{MOROCCO_PORTUGAL}"]
    assert (m["home_team"], m["away_team"]) == ("Morocco", "Portugal")
    lu = fd.load(*ARGS, kind="lineups", match_ids=[MOROCCO_PORTUGAL])
    starters = lu[lu["is_starter"]]
    assert starters.groupby("side", observed=True).size().tolist() == [11, 11]
    tr = fd.load(
        *ARGS,
        kind="tracking",
        match_ids=[MOROCCO_PORTUGAL],
        period=1,
        start_s=2480,
        end_s=2510,
        progress=False,
    )
    schema.validate(tr, "tracking")
    assert set(tr.loc[tr["entity"] == "player", "player_id"]) <= set(lu["player_id"])


def test_derived_roster_equals_real_roster_where_both_exist() -> None:
    """Every game with a Rosters file and event data: ids, shirts, teams, starters agree."""
    import json

    from footdata.adapters.pff import _version_rank, derive_roster

    root = Path(str(ROOT)).expanduser()
    checked = 0
    for roster_file in sorted((root / "Rosters").glob("*.json")):
        game = roster_file.stem
        hits = list(root.rglob(f"Event Data/**/{game}.json"))
        if not hits:
            continue
        events = min(hits, key=lambda p: _version_rank(p, root))
        real = {p["player"]["id"]: p for p in json.loads(roster_file.read_text())}
        derived = derive_roster(game, events)
        assert len(derived) >= 22, game
        for p in derived:
            r = real[p["player"]["id"]]  # every derived player is in the real roster
            assert p["shirtNumber"] == r["shirtNumber"], game
            assert p["team"]["id"] == r["team"]["id"], game
            assert p["started"] == r["started"], game
            assert p["player"]["nickname"], game
        assert sum(p["started"] for p in derived) == 22, game
        checked += 1
    assert checked >= 1


MOROCCO_CROATIA = "3820"  # tracking but no Rosters file in the download: derived


def test_morocco_croatia_loads_with_derived_roster() -> None:
    lu = fd.load(*ARGS, kind="lineups", match_ids=[MOROCCO_CROATIA])
    morocco = lu[(lu["team_name"] == "Morocco") & lu["is_starter"]]
    assert {"Bono", "Achraf Hakimi", "Sofyan Amrabat", "Youssef En-Nesyri"} <= set(
        morocco["player_name"]
    )
    assert len(morocco) == 11
    tr = fd.load(
        *ARGS,
        kind="tracking",
        match_ids=[MOROCCO_CROATIA],
        period=1,
        start_s=600,
        end_s=630,
        progress=False,
    )
    schema.validate(tr, "tracking")
    players = tr[tr["entity"] == "player"]
    assert players["player_name"].notna().all()
    assert set(players["player_id"]) <= set(lu["player_id"])
