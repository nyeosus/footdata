"""Metrica game 3 (EPTS tracking + JSON events) on the real sample data (network, ~55 MB).

Offline fixtures for Metrica are synthetic CSVs (the repo has no licence), so the EPTS
path is only exercised here. Run with ``uv run pytest -m network``.
"""

from __future__ import annotations

import pytest

import footdata as fd
from footdata import cache, schema

pytestmark = pytest.mark.network
ARGS = ("metrica", "Metrica Sample Data", "sample")


@pytest.fixture(autouse=True)
def real_cache() -> None:
    cache.set_cache_dir(None)


def test_game3_events_and_tracking_align() -> None:
    ev = fd.load(*ARGS, match_ids=["3"])
    schema.validate(ev, "events")
    assert len(ev) > 1000
    tr = fd.load(*ARGS, kind="tracking", match_ids=["3"], period=1, start_s=0, end_s=120)
    schema.validate(tr, "tracking")
    assert tr[tr["entity"] == "player"]["player_id"].nunique() >= 22
    aligned = fd.align(ev[ev["period"] == 1], tr, refine="ball")
    early = aligned[aligned["ball_dist_m"].notna() & aligned["event_type"].isin(["PASS", "SHOT"])]
    assert len(early) > 10
    assert early["ball_dist_m"].median() < 3.0
