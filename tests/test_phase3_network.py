"""Phase 3 against the real sources.

Run with: uv run pytest -m network tests/test_phase3_network.py
"""

from __future__ import annotations

import importlib.util

import pytest

import footdata as fd
from footdata import schema

pytestmark = pytest.mark.network


def test_openfootball_world_cup_2022_matches_statsbomb() -> None:
    of = fd.matches("openfootball", "World Cup", "2022").replace({"USA": "United States"})
    sb = fd.matches("statsbomb", "World Cup", "2022")
    merged = of.merge(sb, on=["home_team", "away_team"], suffixes=("_of", "_sb"))
    assert len(merged) == 64
    assert (merged["home_score_of"] == merged["home_score_sb"]).all()
    assert (merged["away_score_of"] == merged["away_score_sb"]).all()
    assert of["home_penalties"].notna().sum() == 5  # 5 shootouts in Qatar


def test_footballdata_premier_league_2017_18() -> None:
    m = fd.matches("footballdata", "EPL", "2017/18")
    assert len(m) == 380 and m["home_score"].notna().all()
    ts = fd.load("footballdata", "EPL", "2017/18", kind="team_stats", match_ids="all")
    assert len(ts) == 760 and ts["shots"].notna().all()
    odds = fd.load("footballdata", "EPL", "2017/18", kind="odds", match_ids=m["match_id"][:5])
    assert {"1x2", "over_under", "asian_handicap"} <= set(odds["market"].astype(str))


@pytest.mark.skipif(
    importlib.util.find_spec("soccerdata") is None, reason="needs footdata[scrapers]"
)
def test_understat_la_liga_2015_16_one_match() -> None:
    try:
        m = fd.matches("understat", "La Liga", "2015/16")
    except fd.FootdataError as exc:
        if "returned a page instead of data" in str(exc):
            pytest.skip("Understat is down (maintenance page)")
        raise
    assert len(m) == 380
    sh = fd.load("understat", "La Liga", "2015/16", kind="shots", match_ids=m["match_id"][:1])
    assert list(sh.columns) == list(schema.SHOT_COLUMNS)
    assert sh["xg"].notna().all() and sh["x"].between(0, 105).all()
