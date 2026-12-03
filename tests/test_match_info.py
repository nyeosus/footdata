"""Richer fd.matches() (team ids, scores) and kind='lineups', on the offline fixtures."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

import footdata as fd
from footdata.adapters.base import MATCH_COLUMNS
from footdata.adapters.wyscout import match_scores

pytestmark = pytest.mark.usefixtures("fixture_sources")
FIXTURES = Path(__file__).parent / "fixtures"

SOURCES = {
    "statsbomb": (("statsbomb", "World Cup", "2018"), "7525"),
    "wyscout": (("wyscout", "World Cup", "2018"), "2057954"),
    "impect": (("impect", "Bundesliga", "2023/24"), "122838"),
    "idsse": (("idsse", "Bundesliga", "2022/23"), "J03WMX"),
}


# -- matches -----------------------------------------------------------------------------
@pytest.mark.parametrize("source", list(SOURCES))
def test_match_team_ids_join_events(source: str) -> None:
    args, mid = SOURCES[source]
    m = fd.matches(*args)
    assert list(m.columns) == list(MATCH_COLUMNS)
    row = m[m["match_id"] == f"{source}:{mid}"].iloc[0]
    ev = fd.load(*args, match_ids=[mid])
    assert {row["home_team_id"], row["away_team_id"]} == set(ev["team_id"].dropna())


def test_statsbomb_score_matches_events() -> None:
    args, mid = SOURCES["statsbomb"]
    row = fd.matches(*args).iloc[0]
    assert (row["home_score"], row["away_score"]) == (5, 0)  # Russia 5-0 Saudi Arabia
    ev = fd.load(*args, match_ids=[mid])
    play = ev[(ev["event_type"] == "SHOT") & (ev["period"] < 5)]

    def goals(team: str, opp: str) -> int:
        own = ((play["team_id"] == team) & (play["outcome"] == "goal")).sum()
        gifted = ((play["team_id"] == opp) & (play["outcome"] == "own_goal")).sum()
        return int(own + gifted)

    h, a = row["home_team_id"], row["away_team_id"]
    assert (goals(h, a), goals(a, h)) == (row["home_score"], row["away_score"])
    assert pd.isna(row["home_penalties"])  # not in StatsBomb's match file


def test_wyscout_fixture_scores() -> None:
    row = fd.matches(*SOURCES["wyscout"][0]).iloc[0]
    assert (row["home_score"], row["away_score"]) == (5, 0)
    assert pd.isna(row["home_penalties"]) and pd.isna(row["away_penalties"])


def _wy(duration: str, home: tuple[int, int, int], away: tuple[int, int, int]) -> dict:
    team = lambda side, s: {"side": side, "score": s[0], "scoreET": s[1], "scoreP": s[2]}  # noqa: E731
    return {"duration": duration, "teamsData": {"1": team("home", home), "2": team("away", away)}}


@pytest.mark.parametrize(
    ("match", "expected"),
    [
        # Croatia-England 2018: 1-1 after 90, 2-1 after extra time
        (_wy("ExtraTime", (1, 2, 0), (1, 1, 0)), (2, 1, None, None)),
        # Spain-Russia 2018: 1-1 after extra time, Russia win the shootout 4-3
        (_wy("Penalties", (1, 1, 3), (1, 1, 4)), (1, 1, 3, 4)),
        # regular time: scoreET is 0 and must be ignored
        (_wy("Regular", (5, 0, 0), (0, 0, 0)), (5, 0, None, None)),
    ],
)
def test_wyscout_score_rule(match: dict, expected: tuple) -> None:
    s = match_scores(match)
    got = (s["home_score"], s["away_score"], s["home_penalties"], s["away_penalties"])
    assert got == expected


def test_idsse_catalog_score_matches_fixture_xml() -> None:
    xml = (
        FIXTURES / "idsse" / "DFL_02_01_matchinformation_DFL-COM-000001_DFL-MAT-J03WMX.xml"
    ).read_text()
    home, away = map(int, re.search(r'Result="(\d+):(\d+)"', xml).groups())  # type: ignore[union-attr]
    row = fd.matches(*SOURCES["idsse"][0]).query("match_id == 'idsse:J03WMX'").iloc[0]
    assert (row["home_score"], row["away_score"]) == (home, away) == (1, 2)
    assert row["home_team_id"] == "idsse:" + re.search(r'HomeTeamId="([^"]+)"', xml).group(1)  # type: ignore[union-attr]


def test_sources_without_scores_give_na() -> None:
    for args in (
        SOURCES["impect"][0],
        ("pff", "World Cup", "2022"),
        ("metrica", "Metrica", "sample"),
    ):
        m = fd.matches(*args)
        assert m["home_score"].isna().all() and m["home_team_id"].notna().all()


# -- lineups -----------------------------------------------------------------------------
LINEUP_SOURCES = {**SOURCES, "pff": (("pff", "World Cup", "2022"), "99001")}


def _lineups(source: str) -> pd.DataFrame:
    args, mid = LINEUP_SOURCES[source]
    return fd.load(*args, kind="lineups", match_ids=[mid])


@pytest.mark.parametrize("source", list(LINEUP_SOURCES))
def test_lineups_schema_and_starters(source: str) -> None:
    from footdata import schema

    lu = _lineups(source)
    schema.validate(lu, "lineups")
    assert lu[lu["is_starter"]].groupby("side", observed=True).size().to_dict() == {
        "home": 11,
        "away": 11,
    }
    assert (lu[lu["is_starter"]]["position_group"] == "GK").sum() == 2
    assert lu["player_id"].is_unique


@pytest.mark.parametrize("source", list(SOURCES))
def test_lineup_players_join_events(source: str) -> None:
    args, mid = SOURCES[source]
    ev = fd.load(*args, match_ids=[mid])
    assert set(ev["player_id"].dropna()) <= set(_lineups(source)["player_id"])


def test_pff_lineups_join_tracking() -> None:
    args, mid = LINEUP_SOURCES["pff"]
    tr = fd.load(*args, kind="tracking", match_ids=[mid])
    assert set(tr["player_id"].dropna()) <= set(_lineups("pff")["player_id"])


def test_lineups_identical_columns_and_dtypes() -> None:
    frames = [_lineups(s) for s in LINEUP_SOURCES]
    first = frames[0].dtypes.drop("source")
    for df in frames[1:]:
        pd.testing.assert_series_equal(df.dtypes.drop("source"), first)


def test_metrica_has_no_lineups() -> None:
    with pytest.raises(fd.NotAvailableError, match="lineups"):
        fd.load("metrica", "Metrica", "sample", kind="lineups", match_ids=["1"])


@pytest.mark.parametrize(
    ("func", "label", "group"),
    [
        ("statsbomb_group", "Left Wing Back", "DEF"),
        ("statsbomb_group", "Left Wing", "FWD"),
        ("statsbomb_group", "Center Defensive Midfield", "MID"),
        ("statsbomb_group", "Goalkeeper", "GK"),
        ("impect_group", "RIGHT_WINGBACK_DEFENDER", "DEF"),
        ("impect_group", "ATTACKING_MIDFIELD", "MID"),
        ("impect_group", "CENTER_FORWARD", "FWD"),
        ("dfl_group", "TW", "GK"),
        ("dfl_group", "IVL", "DEF"),
        ("dfl_group", "DML", "MID"),
        ("dfl_group", "STZ", "FWD"),
        ("dfl_group", None, None),
    ],
)
def test_position_groups(func: str, label: str | None, group: str | None) -> None:
    from footdata.adapters import idsse, impect, statsbomb

    mapper = {"statsbomb_group": statsbomb, "impect_group": impect, "dfl_group": idsse}[func]
    assert getattr(mapper, func)(label) == group
