"""Phase 3 (stats & results): catalog ranges, shots, football-data, openfootball, Understat.

Offline: football-data and Understat use synthetic data, openfootball a CC0 excerpt.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.error
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import footdata as fd
from footdata import cache, schema
from footdata.adapters import get_adapter
from footdata.adapters.footballdata import season_code
from footdata.adapters.openfootball import final_score
from footdata.adapters.understat import UnderstatAdapter
from footdata.catalog import SeasonEntry, current_season, load_catalog, season_end, season_range
from footdata.ids import slug

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def phase3_sources() -> None:
    for source in (
        "statsbomb",
        "wyscout",
        "impect",
        "idsse",
        "metrica",
        "footballdata",
        "openfootball",
    ):
        cache.set_local_path(source, FIXTURES / source)


# -- catalog ---------------------------------------------------------------------------
def test_current_season_turns_over_in_july() -> None:
    assert current_season(True, dt.date(2026, 6, 30)) == "2025/26"
    assert current_season(True, dt.date(2026, 7, 1)) == "2026/27"
    assert current_season(False, dt.date(2026, 3, 1)) == "2026"


def test_season_range() -> None:
    assert season_range("1998/99", "2001/02") == ["1998/99", "1999/00", "2000/01", "2001/02"]
    assert season_range("2014/15", "current", dt.date(2016, 8, 1)) == [
        "2014/15",
        "2015/16",
        "2016/17",
    ]
    assert season_range("2018", "2020") == ["2018", "2019", "2020"]
    with pytest.raises(ValueError):
        season_range("2018", "2019/20")


def test_range_entries_and_live_season() -> None:
    entries = [
        e for e in load_catalog().source("footballdata").seasons if e.ids["division"] == "E0"
    ]
    assert entries[0].season == "1993/94"
    assert entries[-1].season == current_season(True)
    assert [e.is_live() for e in entries].count(True) == 1 and entries[-1].is_live()


def test_season_end_and_is_live() -> None:
    assert season_end("2017/18") == dt.date(2018, 7, 1)
    assert season_end("2026") == dt.date(2027, 1, 1)
    assert season_end("game-1") == dt.date.min
    entry = load_catalog().resolve("footballdata", "EPL", "2017/18")
    assert entry.is_live(dt.date(2018, 6, 30)) and not entry.is_live(dt.date(2018, 7, 1))


def test_source_aliases_and_available_filter() -> None:
    assert load_catalog().source("football-data.co.uk").key == "footballdata"
    df = fd.available("football-data")
    assert set(df["source"]) == {"footballdata"}
    assert {"understat", "footballdata", "openfootball"} <= set(fd.available()["source"])


def test_events_imply_shots() -> None:
    entry = load_catalog().resolve("statsbomb", "World Cup", "2018")
    assert entry.kinds[:2] == ("events", "shots")


# -- shots from event sources ----------------------------------------------------------
@pytest.mark.usefixtures("phase3_sources")
def test_shots_identical_columns_and_dtypes_across_sources() -> None:
    cases = [
        ("statsbomb", "World Cup", "2018", "statsbomb:7525"),
        ("wyscout", "World Cup", "2018", "wyscout:2057954"),
        ("impect", "Bundesliga", "2023/24", "impect:122838"),
        ("idsse", "Bundesliga", "2022/23", "idsse:J03WMX"),
    ]
    frames = {
        src: fd.load(src, comp, season, kind="shots", match_ids=[mid])
        for src, comp, season, mid in cases
    }
    reference = frames["statsbomb"].dtypes.astype(str)
    for src, df in frames.items():
        assert list(df.columns) == list(schema.SHOT_COLUMNS), src
        assert (df.dtypes.astype(str) == reference).all(), src
        assert len(df) > 0 and df["period"].dropna().lt(5).all()
        assert df.attrs["kind"] == "shots"
    sb = frames["statsbomb"]
    assert sb["xg"].notna().all() and sb["body_part"].notna().all()
    # Russia 5-0 Saudi Arabia: 14 Russian shots, 5 goals (fixture facts)
    assert (sb["outcome"] == "goal").sum() == 5
    assert frames["idsse"]["xg"].notna().all()  # DFL ships its own xG
    assert frames["wyscout"]["xg"].isna().all()
    assert set(frames["wyscout"]["body_part"].dropna()) <= {"left_foot", "right_foot", "head"}


@pytest.mark.usefixtures("phase3_sources")
def test_shots_match_events() -> None:
    ev = fd.load("statsbomb", "World Cup", "2018", match_ids=["statsbomb:7525"])
    sh = fd.load("statsbomb", "World Cup", "2018", kind="shots", match_ids=["statsbomb:7525"])
    assert len(sh) == (ev["event_type"] == "SHOT").sum()
    assert set(sh["shot_id"]) <= set(ev["event_id"])
    assert (
        sh["minute"] == (sh["timestamp_s"] // 60).astype("Int64") + sh["period"].map({1: 0, 2: 45})
    ).all()


def test_shots_validation_rejects_pass_outcomes() -> None:
    df = schema.empty("shots")
    df = pd.concat(
        [df, pd.DataFrame({"match_id": ["x"], "outcome": ["complete"]})], ignore_index=True
    )
    with pytest.raises(fd.SchemaError, match="not a shot outcome"):
        schema.validate(schema.conform(df, "shots", source="x"), "shots")


# -- football-data ---------------------------------------------------------------------
def test_slug_and_season_code() -> None:
    assert slug("Nott'm Forest") == "nott-m-forest"
    assert slug("Nürnberg") == "nurnberg"
    assert slug("Kasımpaşa") == "kasimpasa" and slug("Bodø/Glimt") == "bodo-glimt"
    assert slug("Fortuna Düsseldorf") == "fortuna-dusseldorf" and slug("Lauß") == "lauss"
    assert season_code("2015/16") == "1516" and season_code("1999/00") == "9900"


@pytest.mark.usefixtures("phase3_sources")
def test_footballdata_matches_and_team_stats() -> None:
    m = fd.matches("football-data", "EPL", "2017/18")
    assert m["match_id"].tolist()[0] == "footballdata:E0-20170805-northbridge-eastmoor"
    assert m[["home_score", "away_score"]].iloc[0].tolist() == [3, 2]
    ts = fd.load("football-data", "EPL", "2017/18", kind="team_stats", match_ids="all")
    assert list(ts.columns) == list(schema.TEAM_STATS_COLUMNS)
    home = ts[ts["team_name"] == "Northbridge"].iloc[0]
    assert (home["side"], home["shots"], home["shots_on_target"], home["goals_ht"]) == (
        "home",
        21,
        9,
        1,
    )
    assert json.loads(home["extra"])["referee"] == "A Referee"
    assert ts["xg"].isna().all()  # this season's file has no xG columns
    assert ts.attrs["licence"].startswith("football-data.co.uk terms")


@pytest.mark.usefixtures("phase3_sources")
def test_footballdata_odds_long_format() -> None:
    ids = ["footballdata:E0-20170805-northbridge-eastmoor"]
    od = fd.load("football-data", "EPL", "2017/18", kind="odds", match_ids=ids)
    assert list(od.columns) == list(schema.ODDS_COLUMNS)
    pin = od[(od["bookmaker"] == "pinnacle") & (od["market"] == "1x2")]
    assert sorted(pin["is_closing"].tolist()) == [False] * 3 + [True] * 3
    assert pin.loc[pin["is_closing"] & (pin["selection"] == "away"), "odds"].item() == 6.80
    ou = od[od["market"] == "over_under"]
    assert set(ou["line"]) == {2.5} and set(ou["selection"]) == {"over", "under"}
    ah = od[od["market"] == "asian_handicap"]
    assert set(ah["line"]) == {-1.25} and ah["bookmaker"].eq("betbrain maximum").all()


@pytest.mark.usefixtures("phase3_sources")
@pytest.mark.parametrize(("season", "closing"), [("2012/13", False), ("2024", True)])
def test_footballdata_extra_league_single_file(season: str, closing: bool) -> None:
    """Other countries keep every season in new/{CODE}.csv (none catalogued yet)."""
    from footdata.adapters.footballdata import FootballDataAdapter

    ids = {"division": "TST", "extra_league": True}
    entry = SeasonEntry("footballdata", "Test League", season, ("odds",), 0, "", ids)
    adapter = FootballDataAdapter(load_catalog().source("footballdata"))
    m = adapter.list_matches(entry)
    assert len(m) == 1 and m["season"].item() == season
    odds = adapter.load_season("odds", entry)
    assert len(odds) == 3 and (odds["is_closing"] == closing).all()
    assert set(odds["market"]) == {"1x2"}


@pytest.mark.usefixtures("phase3_sources")
def test_footballdata_old_file_two_digit_years_and_latin1() -> None:
    m = fd.matches("footballdata", "Bundesliga", "1993/94")
    assert m["date"].dt.year.tolist() == [1993, 1993]
    assert "Südstadt" in m["home_team"].tolist()
    ts = fd.load("footballdata", "Bundesliga", "1993/94", kind="team_stats", match_ids="all")
    assert ts["shots"].isna().all() and ts["goals"].notna().all()


@pytest.mark.usefixtures("phase3_sources")
def test_season_level_load_rules(isolated_cache: Path) -> None:
    with pytest.raises(fd.FootdataError, match="match_ids='all'"):
        fd.load("footballdata", "EPL", "2017/18", kind="odds")
    with pytest.raises(fd.FootdataError, match="Not in footballdata"):
        fd.load("footballdata", "EPL", "2017/18", kind="odds", match_ids=["E0-20000101-a-b"])
    one = fd.load(
        "footballdata",
        "EPL",
        "2017/18",
        kind="team_stats",
        match_ids=["E0-20170805-northbridge-eastmoor"],
    )
    assert len(one) == 2
    cached = list((isolated_cache / "normalised").rglob("season-*.parquet"))
    assert len(cached) == 1  # the whole season, cached once


@pytest.mark.usefixtures("phase3_sources")
def test_current_season_is_not_cached(
    isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from footdata import _load_season

    adapter = get_adapter("footballdata")
    entry = load_catalog().resolve("footballdata", "EPL", "2017/18")
    monkeypatch.setattr(SeasonEntry, "is_live", lambda self, today=None: True)
    assert len(_load_season(adapter, entry, "team_stats")) == 6
    assert not list((isolated_cache / "normalised").rglob("season-*.parquet"))


# -- openfootball ----------------------------------------------------------------------
def test_final_score_forms() -> None:
    assert final_score({"ft": [2, 2], "et": [3, 3], "p": [4, 2]}) == ([3, 3], [4, 2])
    assert final_score({"ft": [1, 0]}) == ([1, 0], None)
    assert final_score([0, 0]) == ([0, 0], None)
    assert final_score(None) == (None, None)


@pytest.mark.usefixtures("phase3_sources")
def test_openfootball_world_cup_scores() -> None:
    m = fd.matches("openfootball", "World Cup", "2022").set_index("home_team")
    final = m.loc["Argentina"]
    assert (final["home_score"], final["away_score"]) == (3, 3)  # after extra time
    assert (final["home_penalties"], final["away_penalties"]) == (4, 2)
    assert (m.loc["England", "home_score"], m.loc["England", "away_score"]) == (0, 0)  # bare list
    assert pd.isna(m.loc["Qatar", "home_penalties"])


@pytest.mark.usefixtures("phase3_sources")
def test_openfootball_duplicates_and_calendar_year_folders(tmp_path: Path) -> None:
    """Synthetic files: a match listed twice (as in League Two 2025/26) and an MLS season."""

    def match(home: str, away: str, score: list[int] | None = None) -> dict[str, Any]:
        m: dict[str, Any] = {"date": "2025-03-01", "team1": home, "team2": away}
        return {**m, "score": {"ft": score}} if score else m

    files = {
        "football.json/master/2025/mls.json": [match("Alpha FC", "Beta SC", [2, 1])],
        "football.json/master/2025-26/en.4.json": [
            match("Gamma Town", "Delta City"),
            match("Gamma Town", "Delta City", [0, 3]),
            match("Delta City", "Gamma Town"),
            match("Delta City", "Gamma Town"),
        ],
    }
    for relpath, matches in files.items():
        (tmp_path / relpath).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relpath).write_text(json.dumps({"matches": matches}))
    cache.set_local_path("openfootball", tmp_path)
    mls = fd.matches("openfootball", "MLS", "2025")
    assert mls["match_id"].tolist() == ["openfootball:mls-20250301-alpha-fc-beta-sc"]
    l2 = fd.matches("openfootball", "League Two", "2025/26")
    assert len(l2) == 2  # one row per match
    scores = l2.set_index("home_team")["away_score"]
    assert scores["Gamma Town"] == 3 and pd.isna(scores["Delta City"])


def test_openfootball_offers_match_lists_only() -> None:
    with pytest.raises(fd.NotAvailableError, match="match lists only"):
        fd.load("openfootball", "World Cup", "2022", match_ids="all")


# -- cache freshness -------------------------------------------------------------------
def test_fetch_refreshes_stale_files(isolated_cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = isolated_cache / "raw" / "demo" / "f.txt"
    target.parent.mkdir(parents=True)
    target.write_text("old")
    old = time.time() - 3 * 86400
    os.utime(target, (old, old))
    monkeypatch.delenv(cache.OFFLINE_ENV)
    calls: list[str] = []

    def fake_download(url: str, path: Path) -> None:
        calls.append(url)
        path.write_text("new")

    monkeypatch.setattr(cache, "_download", fake_download)
    assert cache.fetch("demo", "f.txt", "https://x/").read_text() == "old"  # no max age
    assert cache.fetch("demo", "f.txt", "https://x/", max_age_s=86400).read_text() == "new"
    assert calls == ["https://x/f.txt"]
    assert cache.fetch("demo", "f.txt", "https://x/", max_age_s=86400).read_text() == "new"
    assert len(calls) == 1  # fresh now


def test_fetch_refreshes_copy_taken_before_season_end(
    isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = isolated_cache / "raw" / "demo" / "f.txt"
    target.parent.mkdir(parents=True)
    target.write_text("mid-season")
    os.utime(target, (1_000, 1_000))
    (target.parent / ".f.txt.part").write_text("half of an older version")
    monkeypatch.delenv(cache.OFFLINE_ENV)
    monkeypatch.setattr(cache, "_download", lambda url, path: path.write_text("final"))
    assert cache.fetch("demo", "f.txt", "https://x/", not_before=500).read_text() == "mid-season"
    assert cache.fetch("demo", "f.txt", "https://x/", not_before=2_000).read_text() == "final"
    assert not (target.parent / ".f.txt.part").exists()  # never stitched to the new file
    # written after the season ended now: kept from here on
    assert not cache.is_stale(target, None, not_before=2_000)


def test_freshness_of_live_and_finished_seasons(monkeypatch: pytest.MonkeyPatch) -> None:
    from footdata.adapters.base import CURRENT_SEASON_MAX_AGE_S, freshness

    entry = load_catalog().resolve("footballdata", "EPL", "2017/18")
    max_age, not_before = freshness(entry)
    assert max_age is None
    assert not_before == dt.datetime(2018, 7, 1, tzinfo=dt.UTC).timestamp()
    monkeypatch.setattr(SeasonEntry, "is_live", lambda self, today=None: True)
    assert freshness(entry) == (CURRENT_SEASON_MAX_AGE_S, None)


def test_fetch_keeps_stale_copy_when_refresh_fails(
    isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = isolated_cache / "raw" / "demo" / "f.txt"
    target.parent.mkdir(parents=True)
    target.write_text("old")
    os.utime(target, (0, 0))
    monkeypatch.delenv(cache.OFFLINE_ENV)

    def failing(url: str, path: Path) -> None:
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(cache, "_download", failing)
    with pytest.warns(UserWarning, match="could not refresh"):
        assert cache.fetch("demo", "f.txt", "https://x/", max_age_s=1).read_text() == "old"


# -- Understat (fake soccerdata reader) ------------------------------------------------
class FakeUnderstat:
    """Mimics soccerdata.Understat's frames and its raw match cache (synthetic data)."""

    def __init__(self, data_dir: Path, broken: bool = False) -> None:
        self.data_dir = data_dir
        self.broken = broken
        index = ["league", "season", "game"]
        base = {"league": "ESP-La Liga", "season": "1516", "game": "2015-08-23 Barcelona-Bilbao"}
        self.schedule = pd.DataFrame(
            [
                {
                    **base,
                    "game_id": 101,
                    "date": pd.Timestamp("2015-08-23 20:30"),
                    "home_team_id": 148,
                    "away_team_id": 151,
                    "home_team": "Barcelona",
                    "away_team": "Bilbao",
                    "home_goals": 1,
                    "away_goals": 0,
                }
            ]
        ).set_index(index)
        stats = self.schedule.reset_index().assign(
            home_xg=1.8,
            away_xg=0.4,
            home_np_xg=1.0,
            away_np_xg=0.4,
            home_ppda=7.2,
            away_ppda=12.5,
            home_deep_completions=14,
            away_deep_completions=3,
            home_points=3,
            away_points=0,
        )
        self.stats = stats.set_index(index)

    def read_schedule(self) -> pd.DataFrame:
        if self.broken:
            (self.data_dir / "leagues.json").write_text("<!DOCTYPE html>We will come back soon")
            raise json.JSONDecodeError("Expecting value", "<", 0)
        return self.schedule

    def read_team_match_stats(self) -> pd.DataFrame:
        return self.stats

    def read_shot_events(self, match_id: int) -> pd.DataFrame:
        shot = {"h_team": "Barcelona", "a_team": "Bilbao", "date": "2015-08-23 20:31:00"}
        raw = {
            "rosters": {"h": {"1": {"team_id": "148"}}, "a": {"2": {"team_id": "151"}}},
            "shots": {
                "h": [
                    {
                        **shot,
                        "id": "9001",
                        "minute": "11",
                        "result": "Goal",
                        "X": "0.885",
                        "Y": "0.5",
                        "xG": "0.76",
                        "h_a": "h",
                        "player": "Player A",
                        "player_id": "7",
                        "situation": "Penalty",
                        "shotType": "LeftFoot",
                    },
                    {
                        **shot,
                        "id": "9002",
                        "minute": "52",
                        "result": "SavedShot",
                        "X": "0.95",
                        "Y": "0.45",
                        "xG": "0.30",
                        "h_a": "h",
                        "player": "Player B",
                        "player_id": "8",
                        "situation": "FromCorner",
                        "shotType": "Head",
                    },
                ],
                "a": [
                    {
                        **shot,
                        "id": "9003",
                        "minute": "70",
                        "result": "MissedShots",
                        "X": "0.80",
                        "Y": "0.30",
                        "xG": "0.05",
                        "h_a": "a",
                        "player": "Player C",
                        "player_id": "9",
                        "situation": "OpenPlay",
                        "shotType": "RightFoot",
                    },
                ],
            },
        }
        (self.data_dir / f"match_{match_id}.json").write_text(json.dumps(raw))
        return pd.DataFrame(index=["league", "season", "game", "team", "player"])


@pytest.fixture
def fake_understat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeUnderstat:
    fake = FakeUnderstat(tmp_path)
    monkeypatch.setattr(UnderstatAdapter, "_reader", lambda self, entry: fake)
    return fake


def test_understat_matches_and_shots(fake_understat: FakeUnderstat) -> None:
    m = fd.matches("understat", "La Liga", "2015/16")
    assert m["match_id"].tolist() == ["understat:101"]
    assert m["home_team_id"].item() == "understat:148"
    sh = fd.load("understat", "La Liga", "2015/16", kind="shots", match_ids=["understat:101"])
    assert list(sh.columns) == list(schema.SHOT_COLUMNS)
    # headers and penalties survive (soccerdata's own table drops them)
    assert sh["body_part"].tolist() == ["left_foot", "head", "right_foot"]
    assert sh["situation"].tolist() == ["penalty", "corner", "open_play"]
    assert sh["outcome"].tolist() == ["goal", "saved", "off_target"]
    assert sh["team_id"].tolist() == ["understat:148", "understat:148", "understat:151"]
    assert sh["period"].isna().all() and sh["timestamp_s"].isna().all()
    assert sh["x"].iloc[0] == pytest.approx(0.885 * 105) and sh["y"].iloc[0] == pytest.approx(34.0)
    assert sh["xg"].sum() == pytest.approx(1.11)


def test_understat_team_stats(fake_understat: FakeUnderstat) -> None:
    ts = fd.load("understat", "La Liga", "2015/16", kind="team_stats", match_ids="all")
    home = ts[ts["side"] == "home"].iloc[0]
    assert (home["goals"], home["xg"], home["np_xg"], home["ppda"], home["deep_completions"]) == (
        1,
        1.8,
        1.0,
        7.2,
        14,
    )
    assert ts["shots"].isna().all()


def test_understat_skips_unplayed_fixtures(fake_understat: FakeUnderstat) -> None:
    unplayed = (
        fake_understat.schedule.reset_index()
        .iloc[[0]]
        .assign(
            game_id=102,
            game="2015-08-30 Bilbao-Barcelona",
            home_team="Bilbao",
            away_team="Barcelona",
            home_team_id=151,
            away_team_id=148,
            home_goals=float("nan"),
            away_goals=float("nan"),
            is_result=False,
        )
    )
    played = fake_understat.schedule.reset_index().assign(is_result=True)
    fake_understat.schedule = pd.concat([played, unplayed]).set_index(["league", "season", "game"])
    m = fd.matches("understat", "La Liga", "2015/16")
    assert m["match_id"].tolist() == ["understat:101", "understat:102"]
    assert m["home_score"].isna().tolist() == [False, True]
    sh = fd.load("understat", "La Liga", "2015/16", kind="shots", match_ids="all")
    assert set(sh["match_id"]) == {"understat:101"}
    with pytest.raises(fd.NotAvailableError, match="not been played"):
        fd.load("understat", "La Liga", "2015/16", kind="shots", match_ids=["understat:102"])
    assert not (fake_understat.data_dir / "match_102.json").exists()


def test_understat_drops_stale_soccerdata_files(tmp_path: Path) -> None:
    from footdata.adapters.understat import _drop_stale_files

    entry = load_catalog().resolve("understat", "La Liga", "2015/16")
    names = ["leagues.json", "league_La_liga_season_2015.json", "league_La_liga_season_2016.json"]
    for name in names:
        (tmp_path / name).write_text("{}")
        os.utime(tmp_path / name, (1_000, 1_000))  # 1970: saved before 2015/16 ended
    (tmp_path / "match_101.json").write_text("{}")
    _drop_stale_files(tmp_path, entry)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == ["league_La_liga_season_2016.json", "match_101.json"]


def test_understat_down_clears_poisoned_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeUnderstat(tmp_path, broken=True)
    monkeypatch.setattr(UnderstatAdapter, "_reader", lambda self, entry: fake)
    with pytest.raises(fd.FootdataError, match="returned a page instead of data"):
        fd.matches("understat", "La Liga", "2015/16")
    assert not (tmp_path / "leagues.json").exists()


def test_understat_without_extra_says_how_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real_import = builtins.__import__

    def no_soccerdata(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "soccerdata":
            raise ImportError("No module named 'soccerdata'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_soccerdata)
    with pytest.raises(fd.FootdataError, match=r"footdata\[scrapers\]"):
        fd.matches("understat", "La Liga", "2015/16")
