"""Linking matches, teams and players across sources (offline: hand-built match lists)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

import footdata as fd
from footdata import links, schema
from footdata.links import _pair_squad, _season_players, _Side, name_score, team_name_score


def _matches(source: str, rows: list[tuple[str, str | None, str, str, int, int]]) -> pd.DataFrame:
    """rows: (raw id, date, home, away, home score, away score)."""
    return pd.DataFrame(
        {
            "match_id": [f"{source}:{r[0]}" for r in rows],
            "date": pd.to_datetime([r[1] for r in rows]),
            "home_team": [r[2] for r in rows],
            "away_team": [r[3] for r in rows],
            "competition": "Test League",
            "season": "2020/21",
            "home_team_id": [f"{source}:{r[2].lower().replace(' ', '')}" for r in rows],
            "away_team_id": [f"{source}:{r[3].lower().replace(' ', '')}" for r in rows],
            "home_score": pd.array([r[4] for r in rows], dtype="Int64"),
            "away_score": pd.array([r[5] for r in rows], dtype="Int64"),
            "home_penalties": pd.array([None] * len(rows), dtype="Int64"),
            "away_penalties": pd.array([None] * len(rows), dtype="Int64"),
        }
    ).astype(
        {
            c: "string"
            for c in ("match_id", "home_team", "away_team", "home_team_id", "away_team_id")
        }
    )


# Source "statsbomb" spells teams in full; "footballdata" abbreviates, one spelling
# ("Gladbach") looks like nothing in the other list and must be learned from the fixtures.
LEAGUE_A = [
    ("1", "2021-01-02", "Manchester City", "Borussia Mönchengladbach", 2, 0),
    ("2", "2021-01-02", "Athletic Club", "Atlético Madrid", 1, 1),
    ("3", "2021-01-09", "Borussia Mönchengladbach", "Athletic Club", 0, 3),
    ("4", "2021-01-09", "Atlético Madrid", "Manchester City", 2, 2),
    ("5", "2021-01-16", "Manchester City", "Athletic Club", 1, 0),
    ("6", "2021-01-16", "Borussia Mönchengladbach", "Atlético Madrid", 0, 1),
]
LEAGUE_B = [
    ("x1", "2021-01-02", "Man City", "Gladbach", 2, 0),
    ("x2", "2021-01-03", "Ath Madrid", "Ath Bilbao", 1, 1),  # a day later, home/away swapped
    ("x3", "2021-01-09", "Gladbach", "Ath Bilbao", 0, 3),
    ("x4", "2021-01-09", "Ath Madrid", "Man City", 2, 2),
    ("x5", "2021-01-16", "Man City", "Ath Bilbao", 1, 0),
    ("x6", None, "Gladbach", "Ath Madrid", 0, 1),  # no date
]


@pytest.fixture
def league(monkeypatch: pytest.MonkeyPatch) -> None:
    frames = {
        "statsbomb": _matches("statsbomb", LEAGUE_A),
        "footballdata": _matches("footballdata", LEAGUE_B),
    }

    def fake_load(cls: type[_Side], source: str, competition: str, season: str | int) -> _Side:
        m = frames[source].copy()
        for side in ("home", "away"):
            m[f"{side}_tid"] = m[f"{side}_team_id"].astype(str)
        names = dict(zip(m["home_tid"], m["home_team"].astype(str), strict=True))
        names.update(zip(m["away_tid"], m["away_team"].astype(str), strict=True))
        return cls(source, m, names)

    monkeypatch.setattr(_Side, "load", classmethod(fake_load))
    monkeypatch.setattr(
        links,
        "load_catalog",
        lambda: _FakeCatalog(),
    )


class _FakeCatalog:
    class _Entry:
        competition, season = "Test League", "2020/21"

    class _Info:
        licence = "test"

    def resolve(self, *args: object) -> _FakeCatalog._Entry:
        return self._Entry()

    def source(self, key: str) -> _FakeCatalog._Info:
        return self._Info()


def test_teams_by_name_and_learned_from_fixtures(league: None) -> None:
    t = fd.link_teams("statsbomb", "footballdata", "Test League", "2020/21")
    schema.validate(t, "team_links")
    got = dict(zip(t["name_a"], zip(t["name_b"], t["method"], strict=True), strict=True))
    assert got["Manchester City"] == ("Man City", "alias")  # shipped links.yaml
    # "Ath" fits both Athletic and Atlético: the fixtures decide, not the name
    assert got["Athletic Club"][0] == "Ath Bilbao"
    assert got["Atlético Madrid"][0] == "Ath Madrid"
    assert got["Borussia Mönchengladbach"] == ("Gladbach", "learned")
    assert t["team_id_b"].is_unique


def test_matches_tolerate_a_day_swapped_sides_and_no_date(league: None) -> None:
    m = fd.link_matches("statsbomb", "footballdata", "Test League", "2020/21")
    schema.validate(m, "match_links")
    pairs = dict(zip(m["match_id_a"], m["match_id_b"], strict=True))
    assert pairs == {f"statsbomb:{i}": f"footballdata:x{i}" for i in "123456"}
    row = m.set_index("match_id_a").loc["statsbomb:2"]
    assert bool(row["swapped"]) and row["method"] == "date"
    assert m.set_index("match_id_a").loc["statsbomb:6", "method"] == "teams"
    assert m.attrs["score_mismatch"] == []  # swapped sides compare the right scores
    assert m.attrs["sources"] == ("statsbomb", "footballdata")


def test_user_links_file_forces_forbids_and_aliases(league: None, tmp_path: Path) -> None:
    f = tmp_path / "links.yaml"
    f.write_text(
        "teams:\n  manchester-city: [man-city]\n"
        "matches:\n"
        "  - {a: 'statsbomb:5', b: 'footballdata:x5', forbid: true}\n"
    )
    fd.set_links_file(f)
    try:
        t = fd.link_teams("statsbomb", "footballdata", "Test League", "2020/21")
        assert t.set_index("name_a").loc["Manchester City", "method"] == "alias"
        m = fd.link_matches("statsbomb", "footballdata", "Test League", "2020/21")
        assert "statsbomb:5" not in set(m["match_id_a"])
        assert m.attrs["unlinked_a"] == ["statsbomb:5"]
        f.write_text("matches:\n  - {a: 'footballdata:x4', b: 'statsbomb:1'}\n")  # either order
        m = fd.link_matches("statsbomb", "footballdata", "Test League", "2020/21")
        forced = m.set_index("match_id_a").loc["statsbomb:1"]
        assert forced["match_id_b"] == "footballdata:x4" and forced["method"] == "override"
    finally:
        fd.set_links_file(None)


def test_user_file_wins_over_shipped(tmp_path: Path) -> None:
    f = tmp_path / "links.yaml"
    f.write_text("teams:\n  persia: [iran, ir-iran]\n")
    fd.set_links_file(f)
    try:
        ov = links.load_overrides()
        assert ov.key("IR Iran") == ov.key("Iran") == "persia"
        assert ov.key("Korea Republic") == "south-korea"  # shipped alias still there
    finally:
        fd.set_links_file(None)
    assert links.load_overrides().key("IR Iran") == "iran"


def test_missing_links_file_is_explained(tmp_path: Path) -> None:
    fd.set_links_file(tmp_path / "nope.yaml")
    try:
        with pytest.raises(fd.FootdataError, match="links file not found"):
            links.load_overrides()
    finally:
        fd.set_links_file(None)


def test_name_scores() -> None:
    assert name_score("SAAD ALSHEEB", "Saad Abdullah Al Sheeb") > 0.8  # joined tokens
    assert name_score("Ángel Di María", "Angel DI MARIA") == 1.0  # accents, case, order
    assert name_score("L. Messi", "Lionel Andrés Messi Cuccittini") > 0.6  # an initial
    assert name_score("Oscar Murillo Murillo", "Oscar Murillo Murillo") == 1.0
    assert name_score("Koke", "Jorge Resurrección Merodio") == 0.0
    assert team_name_score("FC Koln", "1. FC Köln") == 1.0  # club words ignored
    # a one-word name doesn't match every longer name containing a prefix of it
    assert team_name_score("Ath Madrid", "Athletic Club") < links.TEAM_NAME_SEED


def _squad(rows: list[tuple[str, str, int | None]]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "player_id": [r[0] for r in rows],
            "player_name": [r[1] for r in rows],
            "jersey_no": pd.array([r[2] for r in rows], dtype="Int64"),
        }
    )


def test_squads_join_on_shirt_then_names() -> None:
    a = _squad(
        [
            ("a1", "Pepe", 3),
            ("a2", "Sofyan Amrabat", 4),
            ("a3", "Twin One", 7),
            ("a4", "Twin Two", 7),
        ]
    )
    b = _squad(
        [
            ("b1", "Kléper Laveran Lima Ferreira", 3),
            ("b2", "AMRABAT Sofyan", 4),
            ("b3", "ONE Twin", 7),
            ("b4", "TWO Twin", 8),
        ]
    )
    got = {
        (pa, pb, m)
        for pa, pb, m in (
            (a.at[i, "player_id"], b.at[j, "player_id"], m) for i, j, m in _pair_squad(a, b)
        )
    }
    assert ("a1", "b1", "shirt") in got  # shirt beats a name with nothing in common
    assert ("a2", "b2", "shirt") in got
    # a shirt printed twice in one squad decides nothing: names do
    assert ("a3", "b3", "name") in got
    assert ("a4", "b4", "name") in got


def test_last_player_left_in_equal_squads() -> None:
    a = _squad([("a1", "Heung-Min Son", None), ("a2", "Hyeon-Woo Jo", None)])
    b = _squad([("b1", "Son Heung-Min", None), ("b2", "Hyun-Woo Cho", None)])
    got = sorted((a.at[i, "player_id"], b.at[j, "player_id"], m) for i, j, m in _pair_squad(a, b))
    assert got == [("a1", "b1", "name"), ("a2", "b2", "last")]
    unequal = _pair_squad(
        a, pd.concat([b, _squad([("b3", "Someone Else", None)])], ignore_index=True)
    )
    assert len(unequal) == 1  # with players left over, an unlike name stays unlinked


def test_season_roll_up_majority_and_conflicts() -> None:
    per_match = pd.DataFrame(
        {
            "player_id_a": ["a1", "a1", "a1", "a2"],
            "player_id_b": ["b1", "b1", "b9", "b2"],
            "name_a": ["Ann", "Ann", "Ann", "Bo"],
            "name_b": ["ANN", "ANN", "NINE", "BO"],
            "team_id_a": "t",
            "team_id_b": "u",
            "method": ["shirt", "shirt", "name", "name"],
        }
    )
    out, conflicts = _season_players(per_match, links.Overrides())
    out = schema.conform(out, "player_links")
    schema.validate(out, "player_links")
    row = out.set_index("player_id_a").loc["a1"]
    assert row["player_id_b"] == "b1" and row["matches"] == 2
    assert row["agree"] == pytest.approx(2 / 3)
    assert set(conflicts["player_id_b"]) == {"b1", "b9"}


def test_link_players_needs_match_ids(league: None) -> None:
    with pytest.raises(fd.FootdataError, match="match_ids='all'"):
        fd.link_players("statsbomb", "footballdata", "Test League", "2020/21")


def test_same_source_refused() -> None:
    with pytest.raises(fd.FootdataError, match="two different sources"):
        fd.link_matches("statsbomb", "statsbomb", "World Cup", "2018")
