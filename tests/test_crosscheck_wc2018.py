"""Phase 1 done-criterion on real data (downloads ~200 MB on first run).

Run with ``uv run pytest -m network``. See docs/phase1-crosscheck.md for the analysis.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

from footdata import cache

pytestmark = pytest.mark.network

sys.path.insert(0, str(Path(__file__).parents[1] / "examples"))


@pytest.fixture(scope="module")
def comparison() -> pd.DataFrame:
    from crosscheck_wc2018 import compare

    # Use the real cache (not the per-test tmp dir) so downloads are reused across runs.
    cache.set_cache_dir(None)
    both, _, _ = compare()
    return both


def test_all_64_matches_pair_up(comparison: pd.DataFrame) -> None:
    assert comparison["key"].nunique() == 64
    assert len(comparison) == 128


def test_goals_identical(comparison: pd.DataFrame) -> None:
    assert (comparison["goals_sb"] == comparison["goals_wy"]).all()


def test_on_target_within_one(comparison: pd.DataFrame) -> None:
    assert comparison["on_target_diff"].abs().max() <= 1


def test_shot_gap_is_off_target_or_blocked(comparison: pd.DataFrame) -> None:
    # The documented, definitional difference: StatsBomb logs more off-target/blocked
    # attempts. Guard against regressions that would widen it.
    assert comparison["off_target_blocked_diff"].between(-2, 6).all()
    total_sb, total_wy = comparison["shots_sb"].sum(), comparison["shots_wy"].sum()
    assert 1.0 <= total_sb / total_wy <= 1.12
