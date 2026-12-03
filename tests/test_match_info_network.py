"""Match scores against real data (network). Run with ``uv run pytest -m network``."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import footdata as fd
from footdata import cache
from footdata.adapters import get_adapter
from footdata.catalog import load_catalog

pytestmark = pytest.mark.network


@pytest.fixture(autouse=True)
def real_cache() -> None:
    cache.set_cache_dir(None)


def test_statsbomb_wc2018_scores_equal_events() -> None:
    args = ("statsbomb", "World Cup", "2018")
    m = fd.matches(*args)
    ev = fd.load(*args, match_ids="all", progress=False)
    play = ev[(ev["event_type"] == "SHOT") & (ev["period"] < 5)]
    mismatches = []
    for r in m.itertuples():
        g = play[play["match_id"] == r.match_id]

        def goals(team: str, opp: str, g=g) -> int:  # type: ignore[no-untyped-def]
            own = ((g["team_id"] == team) & (g["outcome"] == "goal")).sum()
            gifted = ((g["team_id"] == opp) & (g["outcome"] == "own_goal")).sum()
            return int(own + gifted)

        derived = (goals(r.home_team_id, r.away_team_id), goals(r.away_team_id, r.home_team_id))
        if derived != (r.home_score, r.away_score):
            mismatches.append((r.match_id, derived, (r.home_score, r.away_score)))
    assert len(m) == 64 and mismatches == []


def test_idsse_catalog_scores_equal_match_info_xml() -> None:
    adapter = get_adapter("idsse")
    for entry in (
        load_catalog().resolve("idsse", "1. Bundesliga", "2022/23"),
        load_catalog().resolve("idsse", "2. Bundesliga", "2022/23"),
    ):
        m = fd.matches("idsse", entry.competition, entry.season).set_index("match_id")
        for f in entry.ids["fixtures"]:
            xml = Path(adapter._file(entry, f["id"], "meta")).read_text(encoding="utf-8")
            home, away = map(int, re.search(r'Result="(\d+):(\d+)"', xml).groups())  # type: ignore[union-attr]
            row = m.loc[f"idsse:{f['id']}"]
            assert (row["home_score"], row["away_score"]) == (home, away), f["id"]
            assert row["home_team_id"] == "idsse:" + re.search(r'HomeTeamId="([^"]+)"', xml).group(
                1
            )  # type: ignore[union-attr]
