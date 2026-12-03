"""Adapter tests against the trimmed real fixtures in tests/fixtures/ (offline)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from footdata import schema
from footdata.adapters._kloppy import align_to_event
from footdata.adapters.base import MATCH_COLUMNS
from footdata.adapters.impect import ImpectAdapter
from footdata.adapters.statsbomb import StatsBombAdapter
from footdata.adapters.wyscout import WyscoutAdapter, unescape
from footdata.catalog import load_catalog
from footdata.errors import NotAvailableError

pytestmark = pytest.mark.usefixtures("fixture_sources")


def _shots(df: pd.DataFrame) -> dict[str, int]:
    shots = df[df["event_type"] == "SHOT"]
    return {str(k): int(v) for k, v in shots.groupby("team_name", observed=True).size().items()}


def _check_events(df: pd.DataFrame, source: str) -> None:
    schema.validate(df, "events")
    assert (df["source"] == source).all()
    for col in ("match_id", "event_id", "team_id", "player_id"):
        assert df[col].dropna().str.startswith(f"{source}:").all(), col
    # extra is valid JSON for every row
    for value in df["extra"].head(20):
        json.loads(value)


# -- StatsBomb ---------------------------------------------------------------------
@pytest.fixture
def statsbomb() -> StatsBombAdapter:
    return StatsBombAdapter(load_catalog().source("statsbomb"))


def test_statsbomb_list_matches(statsbomb: StatsBombAdapter) -> None:
    entry = load_catalog().resolve("statsbomb", "World Cup", 2018)
    df = statsbomb.list_matches(entry)
    assert list(df.columns) == list(MATCH_COLUMNS)
    row = df.iloc[0]
    assert (row["match_id"], row["home_team"], row["away_team"]) == (
        "statsbomb:7525",
        "Russia",
        "Saudi Arabia",
    )
    assert row["date"] == pd.Timestamp("2018-06-14")


def test_statsbomb_events(statsbomb: StatsBombAdapter) -> None:
    entry = load_catalog().resolve("statsbomb", "World Cup", 2018)
    df = statsbomb.load("events", entry, "7525")
    _check_events(df, "statsbomb")
    assert _shots(df) == {"Russia": 14, "Saudi Arabia": 6}
    goals = df[(df["event_type"] == "SHOT") & (df["outcome"] == "goal")]
    assert len(goals) == 5
    # attacking left to right: shots are taken in the right half
    assert (df.loc[df["event_type"] == "SHOT", "x"] > 52.5).all()


def test_statsbomb_freeze_frames(statsbomb: StatsBombAdapter) -> None:
    entry = load_catalog().resolve("statsbomb", "World Cup", 2022)
    ff = statsbomb.load("freeze_frames", entry, "3869685")
    schema.validate(ff, "freeze_frames")
    per_event = ff.groupby("event_id")["is_actor"].sum()
    assert len(per_event) > 0 and (per_event == 1).all()


def test_statsbomb_freeze_frames_not_offered_without_360(statsbomb: StatsBombAdapter) -> None:
    entry = load_catalog().resolve("statsbomb", "World Cup", 2018)
    with pytest.raises(NotAvailableError, match="freeze_frames"):
        statsbomb.load("freeze_frames", entry, "7525")


# -- Wyscout -----------------------------------------------------------------------
@pytest.fixture
def wyscout() -> WyscoutAdapter:
    return WyscoutAdapter(load_catalog().source("wyscout"))


def test_wyscout_list_matches(wyscout: WyscoutAdapter) -> None:
    entry = load_catalog().resolve("wyscout", "World Cup", 2018)
    df = wyscout.list_matches(entry)
    assert list(df.columns) == list(MATCH_COLUMNS)
    row = df.iloc[0]
    assert (row["match_id"], row["home_team"], row["away_team"]) == (
        "wyscout:2057954",
        "Russia",
        "Saudi Arabia",
    )
    assert row["date"] == pd.Timestamp("2018-06-14")


def test_wyscout_events(wyscout: WyscoutAdapter) -> None:
    entry = load_catalog().resolve("wyscout", "World Cup", 2018)
    df = wyscout.load("events", entry, "2057954")
    _check_events(df, "wyscout")
    # free-kick shots count as shots (Golovin's free-kick goal)
    assert _shots(df) == {"Russia": 12, "Saudi Arabia": 7}
    assert ((df["event_type"] == "SHOT") & (df["outcome"] == "goal")).sum() == 5
    assert set(df["period"].dropna()) == {1, 2}
    assert df["player_name"].notna().any()


def test_wyscout_has_no_freeze_frames(wyscout: WyscoutAdapter) -> None:
    entry = load_catalog().resolve("wyscout", "World Cup", 2018)
    with pytest.raises(NotAvailableError):
        wyscout.load("freeze_frames", entry, "2057954")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Atl\\u00e9tico Madrid", "Atlético Madrid"), ("Russia", "Russia"), (None, None)],
)
def test_wyscout_unescape(raw: str | None, expected: str | None) -> None:
    assert unescape(raw) == expected


# -- Impect ------------------------------------------------------------------------
@pytest.fixture
def impect() -> ImpectAdapter:
    return ImpectAdapter(load_catalog().source("impect"))


def test_impect_list_matches(impect: ImpectAdapter) -> None:
    entry = load_catalog().resolve("impect", "Bundesliga", "2023/24")
    df = impect.list_matches(entry)
    row = df.iloc[0]
    assert (row["match_id"], row["home_team"], row["away_team"]) == (
        "impect:122838",
        "SV Werder Bremen",
        "FC Bayern München",
    )


def test_impect_events(impect: ImpectAdapter) -> None:
    entry = load_catalog().resolve("impect", "Bundesliga", "2023/24")
    df = impect.load("events", entry, "122838")
    _check_events(df, "impect")
    assert _shots(df) == {"FC Bayern München": 24, "SV Werder Bremen": 6}
    # Impect shot end points are projected far beyond the goal line: dropped, kept in extra
    assert df.loc[df["event_type"] == "SHOT", "end_x"].isna().all()


def test_same_columns_and_dtypes_across_sources(
    statsbomb: StatsBombAdapter, wyscout: WyscoutAdapter, impect: ImpectAdapter
) -> None:
    cat = load_catalog()
    frames = [
        statsbomb.load("events", cat.resolve("statsbomb", "World Cup", 2018), "7525"),
        wyscout.load("events", cat.resolve("wyscout", "World Cup", 2018), "2057954"),
        impect.load("events", cat.resolve("impect", "Bundesliga", "2023/24"), "122838"),
    ]
    first = frames[0].dtypes.drop("source")
    for df in frames[1:]:
        pd.testing.assert_series_equal(df.dtypes.drop("source"), first)


# -- freeze-frame orientation --------------------------------------------------------
def _frame(actor_xy: tuple[float, float]) -> list[dict[str, object]]:
    return [
        {"is_actor": True, "x": actor_xy[0], "y": actor_xy[1]},
        {"is_actor": False, "x": 100.0, "y": 30.0},
    ]


def test_mirrored_freeze_frame_is_realigned() -> None:
    # Raw StatsBomb example: Dias's duel v Morocco (event at x=6.8, actor in 360 at x=98.2)
    rows = align_to_event(_frame((98.2, 34.3)), event_x=6.8, event_y=33.7)
    assert rows[0]["x"] == pytest.approx(6.8) and rows[0]["y"] == pytest.approx(33.7)
    assert rows[1]["x"] == pytest.approx(5.0) and rows[1]["y"] == pytest.approx(38.0)


def test_consistent_or_unclear_frames_unchanged() -> None:
    same = _frame((50.0, 30.0))
    assert align_to_event(same, 50.2, 30.1) == same
    unclear = _frame((70.0, 10.0))  # matches neither way: leave it
    assert align_to_event(unclear, 50.0, 30.0) == unclear
    assert align_to_event(same, None, None) == same


def test_kickoff_at_zero_seconds_keeps_its_timestamp(statsbomb: StatsBombAdapter) -> None:
    # regression: `if event.timestamp` treated timedelta(0) as missing
    entry = load_catalog().resolve("statsbomb", "World Cup", 2018)
    df = statsbomb.load("events", entry, "7525")
    starts = df[df["extra"].str.contains('"Starting XI"')]
    assert len(starts) == 2 and (starts["timestamp_s"] == 0.0).all()
