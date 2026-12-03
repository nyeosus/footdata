import pytest

from footdata.catalog import load_catalog, normalise_season
from footdata.errors import UnknownCompetitionError


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2015/16", "2015/16"),
        ("2015/2016", "2015/16"),
        ("2015-16", "2015/16"),
        ("15/16", "2015/16"),
        ("1999/00", "1999/00"),
        ("98/99", "1998/99"),
        (2018, "2018"),
        ("2018", "2018"),
    ],
)
def test_normalise_season(raw: str | int, expected: str) -> None:
    assert normalise_season(raw) == expected


@pytest.mark.parametrize("bad", ["2015/17", "last season", "2015/16/17", "s1"])
def test_normalise_season_rejects(bad: str) -> None:
    with pytest.raises(UnknownCompetitionError):
        normalise_season(bad)


def test_all_three_sources_listed() -> None:
    df = load_catalog().to_frame()
    assert {"statsbomb", "wyscout", "impect"} <= set(df["source"])
    assert df["licence"].str.len().min() > 0


@pytest.mark.parametrize("name", ["La Liga", "laliga", "Spain", "  la   LIGA "])
def test_competition_aliases(name: str) -> None:
    entry = load_catalog().resolve("statsbomb", name, "2015/2016")
    assert (entry.competition, entry.season) == ("La Liga", "2015/16")
    assert entry.ids == {"competition_id": 11, "season_id": 27}
    assert "complete season" in entry.coverage


def test_world_cup_2018_in_both_sources() -> None:
    cat = load_catalog()
    sb = cat.resolve("statsbomb", "World Cup", 2018)
    wy = cat.resolve("wyscout", "world cup", "2018")
    assert sb.matches == wy.matches == 64
    assert wy.ids == {"matches_file": "matches_World_Cup.json"}


def test_partial_coverage_is_flagged() -> None:
    entry = load_catalog().resolve("statsbomb", "La Liga", "2010/11")
    assert "Barcelona" in entry.coverage and "not league-wide" in entry.coverage


def test_unknown_competition_suggests() -> None:
    with pytest.raises(UnknownCompetitionError, match="did you mean"):
        load_catalog().resolve("wyscout", "Premier Leage", "2017/18")


def test_unknown_season_lists_offered() -> None:
    with pytest.raises(UnknownCompetitionError, match="Seasons offered: 2017/18"):
        load_catalog().resolve("wyscout", "La Liga", "2015/16")


def test_unknown_source() -> None:
    with pytest.raises(UnknownCompetitionError, match="Available sources"):
        load_catalog().source("opta")


def test_tracking_sources_listed() -> None:
    df = load_catalog().to_frame()
    assert {"idsse", "metrica", "pff"} <= set(df["source"])
    tracking = df[df["kinds"].str.contains("tracking")]
    assert set(tracking["source"]) == {"idsse", "metrica", "pff"}


def test_idsse_fixtures_in_catalog() -> None:
    entry = load_catalog().resolve("idsse", "Bundesliga", "2022/23")
    assert [f["id"] for f in entry.ids["fixtures"]] == ["J03WMX", "J03WN1"]
    assert load_catalog().resolve("idsse", "2. Bundesliga", "2022/2023").matches == 5


def test_literal_season_label() -> None:
    assert normalise_season("Sample") == "sample"
    entry = load_catalog().resolve("metrica", "metrica", "sample")
    assert entry.matches == 3


def test_pff_is_local_only() -> None:
    assert load_catalog().source("pff").local_only
