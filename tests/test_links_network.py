"""Phase 5 network checks: links between real match lists, teams and line-ups.

Run with ``uv run pytest -m network tests/test_links_network.py``. Match links need match
lists only; the player checks read StatsBomb, FIFA and Wyscout line-ups (cached after the
first run). Results in docs/phase5-links.md.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import footdata as fd
from footdata import cache

pytestmark = pytest.mark.network
PFF_ROOT = os.environ.get("FOOTDATA_PFF_PATH")  # read before conftest clears it


@pytest.fixture(autouse=True)
def real_cache() -> None:
    cache.set_cache_dir(None)  # reuse downloads across runs


MATCH_CASES = [
    ("World Cup", "2018", "statsbomb", "wyscout", 64),
    ("World Cup", "2018", "statsbomb", "openfootball", 64),
    ("World Cup", "2022", "statsbomb", "fifa", 64),
    ("World Cup", "2022", "fifa", "openfootball", 64),
    ("Premier League", "2017/18", "wyscout", "footballdata", 380),
    ("Premier League", "2017/18", "footballdata", "openfootball", 380),
    ("La Liga", "2015/16", "statsbomb", "footballdata", 380),
    ("La Liga", "2015/16", "statsbomb", "openfootball", 380),
    ("Bundesliga", "2023/24", "impect", "footballdata", 306),
    ("Bundesliga", "2023/24", "statsbomb", "impect", 34),
    ("Bundesliga", "2022/23", "idsse", "footballdata", 2),
    ("2. Bundesliga", "2022/23", "idsse", "openfootball", 5),
]


@pytest.mark.parametrize(("competition", "season", "a", "b", "n"), MATCH_CASES)
def test_every_match_links_and_scores_agree(
    competition: str, season: str, a: str, b: str, n: int
) -> None:
    links = fd.link_matches(a, b, competition, season)
    assert len(links) == n
    assert links["match_id_a"].is_unique and links["match_id_b"].is_unique
    assert links.attrs["score_mismatch"] == []
    teams = fd.link_teams(a, b, competition, season)
    assert teams["team_id_a"].is_unique and teams["team_id_b"].is_unique


def test_statsbomb_fifa_players_join_on_shirt() -> None:
    players = fd.link_players(
        "statsbomb", "fifa", "World Cup", "2022", match_ids="all", progress=False
    )
    assert players.attrs["matches_linked"] == 64
    assert players.attrs["pairings"] == 3244  # the phase 4 line-up join
    assert set(players["method"].astype(str)) == {"shirt"}
    assert players.attrs["conflicts"].empty


def test_statsbomb_wyscout_players_join_on_names() -> None:
    players = fd.link_players(
        "statsbomb", "wyscout", "World Cup", "2018", match_ids="all", progress=False
    )
    assert len(players) >= 730  # 736 of 736 in docs/phase5-links.md
    assert players["player_id_a"].is_unique and players["player_id_b"].is_unique
    assert players.attrs["conflicts"].empty


@pytest.mark.pff
@pytest.mark.skipif(not PFF_ROOT, reason="needs FOOTDATA_PFF_PATH")
def test_statsbomb_pff_links_every_listed_game() -> None:
    cache.set_local_path("pff", Path(str(PFF_ROOT)).expanduser())
    links = fd.link_matches("statsbomb", "pff", "World Cup", "2022")
    assert len(links) == len(fd.matches("pff", "World Cup", "2022"))
    assert links.attrs["unlinked_b"] == []
