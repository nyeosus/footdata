"""Turn a kloppy ``EventDataset`` into canonical footdata frames."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from typing import Any

import pandas as pd
from kloppy.domain import (
    CustomCoordinateSystem,
    Dimension,
    EventDataset,
    MetricPitchDimensions,
    Orientation,
    Origin,
    PositionType,
    TrackingDataset,
    VerticalOrientation,
)

from footdata import schema
from footdata.ids import make_id


def canonical_coordinate_system() -> CustomCoordinateSystem:
    """Metres on a 105 x 68 pitch, origin bottom-left, y pointing up."""
    return CustomCoordinateSystem(
        origin=Origin.BOTTOM_LEFT,
        vertical_orientation=VerticalOrientation.BOTTOM_TO_TOP,
        pitch_dimensions=MetricPitchDimensions(
            x_dim=Dimension(0, schema.PITCH_LENGTH),
            y_dim=Dimension(0, schema.PITCH_WIDTH),
            pitch_length=schema.PITCH_LENGTH,
            pitch_width=schema.PITCH_WIDTH,
            standardized=False,
        ),
    )


def to_canonical(dataset: EventDataset) -> EventDataset:
    """Every team attacking left to right, in canonical metric coordinates.

    Events are oriented by their acting team; kloppy falls back to the team in
    possession when an event has no acting team (e.g. IDSSE duels). Events with
    neither (deletions, some ball-outs) have no attacking direction: when the source
    must be re-oriented they are put in the home team's direction instead of being
    dropped.
    """
    cs = canonical_coordinate_system()
    target = Orientation.ACTION_EXECUTING_TEAM
    no_direction = [
        i for i, e in enumerate(dataset.events) if e.team is None and e.ball_owning_team is None
    ]
    if dataset.metadata.orientation == target or not no_direction:
        return dataset.transform(to_orientation=target, to_coordinate_system=cs)

    groups = {
        Orientation.STATIC_HOME_AWAY: no_direction,
        target: sorted(set(range(len(dataset.events))) - set(no_direction)),
    }
    merged: list[Any] = [None] * len(dataset.events)
    metadata = dataset.metadata
    for orientation, indices in groups.items():
        members = {id(dataset.events[i]) for i in indices}
        part = dataset.filter(lambda e, members=members: id(e) in members)
        part = part.transform(to_orientation=orientation, to_coordinate_system=cs)
        for i, event in zip(indices, part.events, strict=True):
            merged[i] = event
        if orientation is target:
            metadata = part.metadata
    return EventDataset(records=merged, metadata=metadata)


def _xy(point: Any) -> tuple[float | None, float | None]:
    if point is None:
        return None, None
    x, y = point.x, point.y
    if x is None or y is None or math.isnan(x) or math.isnan(y):
        return None, None
    return float(x), float(y)


def _end_point(event: Any) -> tuple[float | None, float | None]:
    for attr in ("receiver_coordinates", "result_coordinates", "end_coordinates"):
        point = getattr(event, attr, None)
        if point is not None:
            x, y = _xy(point)
            # Some providers project shot end points far beyond the goal line
            # (e.g. Impect x=152 m). Keep only end points on or near the pitch;
            # the provider's raw value stays in `extra`.
            tol = schema.COORD_TOLERANCE
            if x is None or y is None:
                return None, None
            if not (
                -tol <= x <= schema.PITCH_LENGTH + tol and -tol <= y <= schema.PITCH_WIDTH + tol
            ):
                return None, None
            return x, y
    return None, None


def _outcome(event: Any) -> str | None:
    result = getattr(event, "result", None)
    if result is None:
        return None
    value = str(result.value).lower()
    return value if value in schema.OUTCOMES else None


_RAW_ID_KEYS = ("id", "EventId", "eventId")


def _extra(event: Any, source: str) -> str:
    """The provider's raw event as JSON, unless kloppy derived this event from another one.

    kloppy adds events that aren't in the provider data (e.g. a BALL_OUT after an
    off-target StatsBomb shot, an aerial DUEL from a shot) and attaches the *parent's* raw
    event to them. Repeating it would double-count anything summed from ``extra`` (e.g.
    shot xG), so a derived event points to its parent instead.
    """
    raw = event.raw_event
    if isinstance(raw, dict):
        raw_id = next((raw[k] for k in _RAW_ID_KEYS if k in raw), None)
        if raw_id is not None and str(raw_id) != str(event.event_id):
            return json.dumps({"derived_from_event_id": make_id(source, raw_id)})
    return json.dumps(raw, default=str, ensure_ascii=False)


def events_frame(
    dataset: EventDataset,
    source: str,
    match_id: str,
    player_names: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Canonical events frame. ``dataset`` must already be in canonical coordinates."""
    rows: list[dict[str, Any]] = []
    for event in dataset.events:
        team, player = event.team, event.player
        x, y = _xy(event.coordinates)
        end_x, end_y = _end_point(event)
        player_name = None
        if player is not None:
            player_name = player.full_name or (player_names or {}).get(str(player.player_id))
        rows.append(
            {
                "match_id": make_id(source, match_id),
                "event_id": make_id(source, event.event_id),
                "source": source,
                "period": event.period.id if event.period is not None else None,
                "timestamp_s": (
                    event.timestamp.total_seconds() if event.timestamp is not None else None
                ),  # not `if event.timestamp`: timedelta(0) at kick-off is falsy
                "team_id": make_id(source, team.team_id) if team is not None else None,
                "team_name": team.name if team is not None else None,
                "player_id": make_id(source, player.player_id) if player is not None else None,
                "player_name": player_name,
                "event_type": event.event_type.name,
                "outcome": _outcome(event),
                "x": x,
                "y": y,
                "end_x": end_x,
                "end_y": end_y,
                "extra": _extra(event, source),
            }
        )
    if not rows:
        return schema.empty("events")
    return schema.conform(pd.DataFrame(rows), "events", source=source)


# How close (metres) the actor's freeze-frame position must be to the event location.
_ACTOR_MATCH_M = 1.5


def align_to_event(
    frame_rows: list[dict[str, Any]], event_x: float | None, event_y: float | None
) -> list[dict[str, Any]]:
    """Mirror a freeze frame whose orientation disagrees with its event.

    In raw StatsBomb 360 data ~2% of frames (mostly duels, fouls won, receipts and
    dribbles) are mirrored relative to their event: the actor sits at the event location
    reflected through the centre spot. Such a frame is detected by its actor and rotated
    180 degrees so it matches the canonical orientation (acting team attacking left to
    right). Frames without an actor, or matching neither way, are left unchanged.
    """
    actor = next((r for r in frame_rows if r["is_actor"]), None)
    if actor is None or event_x is None or event_y is None:
        return frame_rows
    d_same = math.hypot(actor["x"] - event_x, actor["y"] - event_y)
    d_mirror = math.hypot(
        actor["x"] - (schema.PITCH_LENGTH - event_x), actor["y"] - (schema.PITCH_WIDTH - event_y)
    )
    if d_mirror < _ACTOR_MATCH_M <= d_same:
        return [
            {**r, "x": schema.PITCH_LENGTH - r["x"], "y": schema.PITCH_WIDTH - r["y"]}
            for r in frame_rows
        ]
    return frame_rows


def freeze_frames_frame(dataset: EventDataset, source: str, match_id: str) -> pd.DataFrame:
    """One row per player visible in each event's freeze frame (e.g. StatsBomb 360)."""
    rows: list[dict[str, Any]] = []
    for event in dataset.events:
        frame = event.freeze_frame
        if frame is None:
            continue
        frame_rows: list[dict[str, Any]] = []
        for player, pdata in frame.players_data.items():
            x, y = _xy(pdata.coordinates)
            if x is None:
                continue
            is_keeper = bool(player.attributes.get("goalkeeper")) if player.attributes else False
            if not is_keeper and getattr(player, "starting_position", None) is not None:
                is_keeper = player.starting_position == PositionType.Goalkeeper
            frame_rows.append(
                {
                    "match_id": make_id(source, match_id),
                    "event_id": make_id(source, event.event_id),
                    "source": source,
                    "player_id": make_id(source, player.player_id),
                    "team_id": make_id(source, player.team.team_id) if player.team else None,
                    "is_teammate": player.team == event.team if player.team else None,
                    "is_actor": player == event.player,
                    "is_keeper": is_keeper,
                    "x": x,
                    "y": y,
                }
            )
        rows.extend(align_to_event(frame_rows, *_xy(event.coordinates)))
    if not rows:
        return schema.empty("freeze_frames")
    return schema.conform(pd.DataFrame(rows), "freeze_frames", source=source)


# -- tracking ---------------------------------------------------------------------------
TRACKING_CHUNK_FRAMES = 10_000


def to_canonical_tracking(dataset: TrackingDataset) -> TrackingDataset:
    """Metric 105 x 68, home team attacking left to right in every period."""
    return dataset.transform(
        to_orientation=Orientation.STATIC_HOME_AWAY,
        to_coordinate_system=canonical_coordinate_system(),
    )


def tracking_chunks(
    dataset: TrackingDataset,
    source: str,
    match_id: str,
    chunk_frames: int = TRACKING_CHUNK_FRAMES,
) -> Iterator[pd.DataFrame]:
    """Yield canonical long-format tracking frames, ``chunk_frames`` frames at a time.

    ``dataset`` must already be canonical (see ``to_canonical_tracking``). Players
    without a team (e.g. referees) are skipped.
    """
    mid = make_id(source, match_id)
    cols: dict[str, list[Any]] = {c: [] for c in schema.TRACKING_COLUMNS}
    # Per-player static fields, computed once (a match has ~3.4M player rows).
    static: dict[Any, tuple[str, str, str | None, int | None]] = {}
    team_ids: dict[Any, str] = {}

    home, away = dataset.metadata.teams[0], dataset.metadata.teams[1]
    teams = {
        "home": {"id": make_id(source, home.team_id), "name": home.name},
        "away": {"id": make_id(source, away.team_id), "name": away.name},
    }

    def flush() -> pd.DataFrame:
        df = schema.conform(pd.DataFrame(cols), "tracking", source=source)
        df.attrs["teams"] = teams
        for values in cols.values():
            values.clear()
        return df

    for n, frame in enumerate(dataset.frames, start=1):
        players = [(p, d) for p, d in frame.players_data.items() if p.team is not None]
        k = len(players) + 1  # ball first, then players
        period = frame.period.id if frame.period is not None else None
        ts = frame.timestamp.total_seconds() if frame.timestamp is not None else None
        state = frame.ball_state.value.lower() if frame.ball_state is not None else None
        owner = frame.ball_owning_team
        if owner is not None and owner not in team_ids:
            team_ids[owner] = make_id(source, owner.team_id)
        for col, value in (
            ("match_id", mid),
            ("source", source),
            ("period", period),
            ("frame", frame.frame_id),
            ("timestamp_s", ts),
            ("ball_state", state if state in schema.BALL_STATES else None),
            ("ball_owning_team_id", team_ids[owner] if owner is not None else None),
        ):
            cols[col].extend([value] * k)
        cols["entity"].extend(["ball"] + ["player"] * (k - 1))

        ball = frame.ball_coordinates
        bx, by = _xy(ball)
        xs, ys = [bx], [by]
        tids: list[str | None] = [None]
        pids: list[str | None] = [None]
        names: list[str | None] = [None]
        numbers: list[int | None] = [None]
        for player, pdata in players:
            if player not in static:
                static[player] = (
                    make_id(source, player.team.team_id),
                    make_id(source, player.player_id),
                    player.full_name,
                    player.jersey_no,
                )
            tid, pid, name, number = static[player]
            px, py = _xy(pdata.coordinates)
            xs.append(px)
            ys.append(py)
            tids.append(tid)
            pids.append(pid)
            names.append(name)
            numbers.append(number)
        cols["x"].extend(xs)
        cols["y"].extend(ys)
        cols["z"].extend(
            [getattr(ball, "z", None) if ball is not None else None] + [None] * (k - 1)
        )
        cols["team_id"].extend(tids)
        cols["player_id"].extend(pids)
        cols["player_name"].extend(names)
        cols["jersey_no"].extend(numbers)
        if n % chunk_frames == 0:
            yield flush()
    if cols["match_id"]:
        yield flush()
