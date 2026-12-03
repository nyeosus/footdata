"""fd.expand_extra on the offline fixtures."""

from __future__ import annotations

import json

import pandas as pd
import pytest

import footdata as fd

pytestmark = pytest.mark.usefixtures("fixture_sources")


@pytest.fixture
def sb() -> pd.DataFrame:
    return fd.load("statsbomb", "World Cup", "2018", match_ids=[7525])


@pytest.fixture
def wy() -> pd.DataFrame:
    return fd.load("wyscout", "World Cup", "2018", match_ids=[2057954])


def test_selected_field_matches_raw_json_and_is_na_elsewhere(sb: pd.DataFrame) -> None:
    out = fd.expand_extra(sb, fields=["shot.statsbomb_xg"])
    shots = out["event_type"] == "SHOT"
    raw = [json.loads(e).get("shot", {}).get("statsbomb_xg") for e in sb.loc[shots, "extra"]]
    real_shots = [x is not None for x in raw]  # own goals are SHOT events without xG
    assert out.loc[shots, "x_shot_statsbomb_xg"].dropna().tolist() == pytest.approx(
        [x for x in raw if x is not None]
    )
    assert sum(real_shots) == 20
    assert out.loc[~shots, "x_shot_statsbomb_xg"].isna().all()
    assert str(out["x_shot_statsbomb_xg"].dtype) == "Float64"


def test_derived_events_point_to_their_parent(sb: pd.DataFrame) -> None:
    # kloppy adds a BALL_OUT after off-target shots, carrying the shot's raw event; summing
    # xG over every row must not double-count it.
    out = fd.expand_extra(sb, fields=["shot.statsbomb_xg", "derived_from_event_id"])
    xg = out["x_shot_statsbomb_xg"]
    assert xg.sum() == pytest.approx(xg[out["event_type"] == "SHOT"].sum())
    derived = out[out["x_derived_from_event_id"].notna()]
    assert len(derived) == 7 and set(derived["event_type"]) == {"BALL_OUT", "DUEL"}
    assert derived["x_derived_from_event_id"].isin(sb["event_id"]).all()


def test_input_frame_is_not_modified(sb: pd.DataFrame) -> None:
    before = sb.copy()
    fd.expand_extra(sb, fields=["shot.statsbomb_xg"])
    fd.expand_extra(sb)
    pd.testing.assert_frame_equal(sb, before)


def test_full_and_selected_expansion_agree(sb: pd.DataFrame) -> None:
    full = fd.expand_extra(sb)
    some = fd.expand_extra(sb, fields=["shot.statsbomb_xg", "type.name", "pass.height.name"])
    for col in ("x_shot_statsbomb_xg", "x_type_name", "x_pass_height_name"):
        pd.testing.assert_series_equal(full[col], some[col], check_dtype=False)


def test_wyscout_tags_expand(wy: pd.DataFrame) -> None:
    out = fd.expand_extra(wy, fields=["tags", "subEventName"])
    first = out["x_tags"].dropna().iloc[0]
    assert isinstance(first, list) and "id" in first[0]
    assert out["x_subEventName"].notna().all()


def test_missing_paths_and_mixed_sources(sb: pd.DataFrame, wy: pd.DataFrame) -> None:
    both = pd.concat([sb, wy], ignore_index=True)
    out = fd.expand_extra(both, fields=["shot.statsbomb_xg", "subEventName", "no.such.key"])
    is_sb = out["source"].astype(str) == "statsbomb"
    assert out.loc[~is_sb, "x_shot_statsbomb_xg"].isna().all()
    assert out.loc[is_sb, "x_subEventName"].isna().all()
    assert out["x_no_such_key"].isna().all()


def test_na_extra_gives_na(sb: pd.DataFrame) -> None:
    df = sb.head(3).copy()
    df.loc[df.index[0], "extra"] = pd.NA
    out = fd.expand_extra(df, fields=["type.name"])
    assert out["x_type_name"].isna().iloc[0] and out["x_type_name"].notna().iloc[1]


def test_name_clash_raises(sb: pd.DataFrame) -> None:
    with pytest.raises(fd.FootdataError, match="overwrite"):
        fd.expand_extra(sb.assign(x_type_name=1), fields=["type.name"])
