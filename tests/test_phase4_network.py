"""Phase 4 network checks: real FIFA World Cup 2022 reports (about 5 MB each).

Run with ``uv run pytest -m network tests/test_phase4_network.py`` (needs footdata[pdf]).
"""

from __future__ import annotations

import pytest

import footdata as fd

pytest.importorskip("pypdfium2")
pytestmark = pytest.mark.network


@pytest.mark.parametrize("match_id", ["fifa:wc2022-m12", "fifa:wc2022-m64"])  # MAR-CRO, final
def test_real_report_matches_the_catalogue(match_id: str) -> None:
    m = fd.matches("fifa", "World Cup", "2022").set_index("match_id").loc[match_id]
    ts = fd.load("fifa", "World Cup", "2022", kind="team_stats", match_ids=[match_id])
    assert ts["goals"].tolist() == [m["home_score"], m["away_score"]]
    shots = fd.load("fifa", "World Cup", "2022", kind="shots", match_ids=[match_id])
    per_team = shots.groupby("team_id").size()
    assert {t: int(per_team[t]) for t in per_team.index} == dict(
        zip(ts["team_id"], ts["shots"].astype(int), strict=True)
    )
    goals = shots[shots["outcome"] == "goal"].groupby("team_id").size()
    assert int(goals.sum()) == int(ts["goals"].sum())  # no own goals in these two matches
    pm = fd.load("fifa", "World Cup", "2022", kind="player_metrics", match_ids=[match_id])
    assert {"Physical Data", "Line Breaks", "Passing Networks"} <= set(pm["section"])
    lu = fd.load("fifa", "World Cup", "2022", kind="lineups", match_ids=[match_id])
    assert lu.groupby("team_id")["is_starter"].sum().tolist() == [11, 11]
