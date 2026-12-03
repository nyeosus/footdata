"""Alignment quality on a real IDSSE match (network; ~400 MB download, minutes to normalise).

Guards the numbers in docs/phase2-tracking.md. Run with ``uv run pytest -m network``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import footdata as fd
from footdata import cache

pytestmark = pytest.mark.network


@pytest.fixture(scope="module")
def koeln_bayern() -> tuple[pd.DataFrame, pd.DataFrame]:
    cache.set_cache_dir(None)  # reuse the real cache across runs
    args = ("idsse", "Bundesliga", "2022/23")
    ev = fd.load(*args, match_ids=["J03WMX"])
    tr = fd.load(*args, kind="tracking", match_ids=["J03WMX"], progress=False)
    return ev, tr


def _passes_and_shots(df: pd.DataFrame) -> pd.DataFrame:
    """Aligned passes/shots with a location (a few events fall outside tracked time)."""
    return df[df["event_type"].isin(["PASS", "SHOT"]) & df["x"].notna() & df["frame"].notna()]


def test_full_match_shape(koeln_bayern: tuple[pd.DataFrame, pd.DataFrame]) -> None:
    _, tr = koeln_bayern
    assert tr["frame"].nunique() > 140_000  # 25 fps, ~95 minutes
    assert tr[tr["entity"] == "player"].groupby("period")["player_id"].nunique().min() >= 11


def test_time_only_alignment_is_loose(koeln_bayern: tuple[pd.DataFrame, pd.DataFrame]) -> None:
    ev, tr = koeln_bayern
    a = _passes_and_shots(fd.align(ev, tr))
    teams = tr.attrs["teams"]["idsse:J03WMX"]
    ball = tr[tr["entity"] == "ball"].set_index("frame")[["x", "y"]]
    away = a["team_id"] == teams["away"]["id"]
    ex = np.where(away, 105 - a["x"], a["x"])
    ey = np.where(away, 68 - a["y"], a["y"])
    b = ball.reindex(a["frame"].astype("int64"))
    d = np.hypot(b["x"].to_numpy() - ex, b["y"].to_numpy() - ey)
    assert np.nanmedian(d) > 5.0  # events are logged a variable 0-2 s late


def test_refined_alignment_quality(koeln_bayern: tuple[pd.DataFrame, pd.DataFrame]) -> None:
    ev, tr = koeln_bayern
    a = _passes_and_shots(fd.align(ev, tr, refine="ball"))
    assert a["ball_dist_m"].median() < 2.0
    assert (a["ball_dist_m"] < 3).mean() > 0.75
    # independent check: the passer/shooter is next to the ball at the chosen frame
    pl = tr[tr["entity"] == "player"][["frame", "player_id", "x", "y"]]
    b = tr[tr["entity"] == "ball"][["frame", "x", "y"]].rename(columns={"x": "bx", "y": "by"})
    m = (
        a[["frame", "player_id"]]
        .astype({"frame": "int64"})
        .merge(pl, on=["frame", "player_id"])
        .merge(b, on="frame")
    )
    d = np.hypot(m["x"] - m["bx"], m["y"] - m["by"])
    assert d.median() < 1.5
    assert (d < 3).mean() > 0.80
