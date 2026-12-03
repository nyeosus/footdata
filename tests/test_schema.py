import pandas as pd
import pytest

from footdata import schema
from footdata.errors import SchemaError


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "match_id": "statsbomb:1",
        "event_id": "statsbomb:e1",
        "source": "statsbomb",
        "period": 1,
        "timestamp_s": 12.5,
        "team_id": "statsbomb:10",
        "team_name": "Spain",
        "player_id": "statsbomb:99",
        "player_name": "Isco",
        "event_type": "SHOT",
        "outcome": "goal",
        "x": 95.0,
        "y": 34.0,
        "end_x": 105.0,
        "end_y": 35.0,
        "extra": "{}",
    }
    row.update(overrides)
    return row


def test_conform_then_validate_roundtrip() -> None:
    df = schema.conform(pd.DataFrame([_row(), _row(outcome=None, end_x=None)]), "events")
    schema.validate(df, "events")
    assert list(df.columns) == list(schema.EVENT_COLUMNS)
    assert str(df["period"].dtype) == "Int64"
    assert df["outcome"].isna().iloc[1]


def test_empty_frame_is_valid() -> None:
    schema.validate(schema.empty("events"), "events")
    schema.validate(schema.empty("freeze_frames"), "freeze_frames")


def test_frames_from_two_sources_concat_keep_dtypes() -> None:
    a = schema.conform(pd.DataFrame([_row()]), "events", source="statsbomb")
    b = schema.conform(pd.DataFrame([_row(source="wyscout")]), "events", source="wyscout")
    both = pd.concat([a, b])
    assert str(both["event_type"].dtype) == "category"
    assert str(both["outcome"].dtype) == "category"


def test_unknown_outcome_rejected() -> None:
    df = schema.conform(pd.DataFrame([_row()]), "events")
    df["outcome"] = df["outcome"].cat.add_categories(["banana"])
    df.loc[0, "outcome"] = "banana"
    with pytest.raises(SchemaError, match="outcome"):
        schema.validate(df, "events")


def test_out_of_pitch_rejected() -> None:
    df = schema.conform(pd.DataFrame([_row(x=200.0)]), "events")
    with pytest.raises(SchemaError, match="x: values outside"):
        schema.validate(df, "events")


def test_missing_column_rejected() -> None:
    with pytest.raises(SchemaError, match="missing columns"):
        schema.conform(pd.DataFrame([{"match_id": "x"}]), "events")


def test_unknown_kind() -> None:
    with pytest.raises(SchemaError, match="Unknown kind"):
        schema.columns("heatmaps")


def _ff_row(y: float) -> dict[str, object]:
    return {
        "match_id": "statsbomb:3869486",
        "event_id": "statsbomb:e1",
        "source": "statsbomb",
        "player_id": "statsbomb:p1",
        "team_id": "statsbomb:t1",
        "is_teammate": True,
        "is_actor": False,
        "is_keeper": False,
        "x": 58.6,
        "y": y,
    }


def test_360_players_beyond_touchline_are_valid() -> None:
    # Real WC 2022 360 frames put players ~6.5 m beyond the touchline.
    # Regression: schema v1 (5 m tolerance) rejected them.
    ff = schema.conform(pd.DataFrame([_ff_row(-5.6), _ff_row(74.3)]), "freeze_frames")
    schema.validate(ff, "freeze_frames")


def test_far_off_pitch_still_rejected() -> None:
    ff = schema.conform(pd.DataFrame([_ff_row(-15.0)]), "freeze_frames")
    with pytest.raises(SchemaError, match="y: values outside"):
        schema.validate(ff, "freeze_frames")


def _track_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "match_id": "idsse:J03WMX",
        "source": "idsse",
        "period": 1,
        "frame": 10000,
        "timestamp_s": 0.04,
        "entity": "player",
        "team_id": "idsse:DFL-CLU-1",
        "player_id": "idsse:DFL-OBJ-1",
        "player_name": "Jamal Musiala",
        "jersey_no": 42,
        "x": 60.0,
        "y": 30.0,
        "z": None,
        "ball_state": "alive",
        "ball_owning_team_id": "idsse:DFL-CLU-1",
    }
    row.update(overrides)
    return row


def test_tracking_roundtrip() -> None:
    ball = _track_row(
        entity="ball", team_id=None, player_id=None, player_name=None, jersey_no=None, z=0.3
    )
    df = schema.conform(pd.DataFrame([_track_row(), ball]), "tracking")
    schema.validate(df, "tracking")
    assert str(df["jersey_no"].dtype) == "Int64"
    assert df["jersey_no"].isna().iloc[1]


def test_tracking_rejects_unknown_entity() -> None:
    df = schema.conform(pd.DataFrame([_track_row()]), "tracking")
    df["entity"] = df["entity"].cat.add_categories(["referee"])
    df.loc[0, "entity"] = "referee"
    with pytest.raises(SchemaError, match="entity"):
        schema.validate(df, "tracking")


def test_ball_may_fly_behind_the_goal_but_players_may_not() -> None:
    # Real PFF data (3818): the ball 12.8 m behind a goal line after a shot.
    ball = _track_row(
        entity="ball",
        team_id=None,
        player_id=None,
        player_name=None,
        jersey_no=None,
        x=117.8,
        z=2.4,
    )
    schema.validate(schema.conform(pd.DataFrame([_track_row(), ball]), "tracking"), "tracking")
    with pytest.raises(SchemaError, match="x: values outside"):
        schema.validate(schema.conform(pd.DataFrame([_track_row(x=117.8)]), "tracking"), "tracking")
    far = _track_row(
        entity="ball", team_id=None, player_id=None, player_name=None, jersey_no=None, x=150.0
    )
    with pytest.raises(SchemaError, match="30.0 m"):
        schema.validate(schema.conform(pd.DataFrame([far]), "tracking"), "tracking")
