"""Canonical column definitions and validation for each data kind.

Bump ``SCHEMA_VERSION`` whenever columns, dtypes or normalisation logic change: it is
part of the normalised-cache key, so old cached output is never served after a change.
"""

from __future__ import annotations

from typing import Final

import pandas as pd

from footdata.errors import SchemaError

# v6: new kinds shots, team_stats, odds (phase 3); v7: team/player metrics (phase 4).
# Link frames (phase 5) are computed, never cached, so they did not need a bump.
SCHEMA_VERSION: Final = 7

PITCH_LENGTH: Final = 105.0
PITCH_WIDTH: Final = 68.0
# Positions may legitimately sit off the pitch: throw-in takers, balls out of play, and
# StatsBomb 360 players up to ~6.5 m beyond the touchline (seen at WC 2022).
# v2: widened from 5 m, which rejected real 360 frames.
COORD_TOLERANCE: Final = 10.0
# The ball itself can fly well beyond the lines (shots into the stands: PFF 3818 has the
# ball 12.8 m behind a goal line). Still tight enough to catch a broken coordinate transform.
BALL_COORD_TOLERANCE: Final = 30.0

# kloppy's generic event types (``EventType.name``).
EVENT_TYPES: Final = frozenset(
    {
        "GENERIC",
        "PASS",
        "SHOT",
        "TAKE_ON",
        "CARRY",
        "CLEARANCE",
        "INTERCEPTION",
        "DUEL",
        "SUBSTITUTION",
        "CARD",
        "PLAYER_ON",
        "PLAYER_OFF",
        "RECOVERY",
        "MISCONTROL",
        "BALL_OUT",
        "FOUL_COMMITTED",
        "GOALKEEPER",
        "PRESSURE",
        "FORMATION_CHANGE",
    }
)

# Union of kloppy's result enums (ShotResult, PassResult, DuelResult, ...), lower-cased.
# Missing outcome is <NA>.
OUTCOMES: Final = frozenset(
    {
        "blocked",
        "complete",
        "goal",
        "incomplete",
        "lost",
        "neutral",
        "off_target",
        "offside",
        "out",
        "own_goal",
        "post",
        "saved",
        "success",
        "won",
    }
)

EVENT_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "event_id": "string",
    "source": "category",
    "period": "Int64",
    "timestamp_s": "float64",
    "team_id": "string",
    "team_name": "string",
    "player_id": "string",
    "player_name": "string",
    "event_type": "category",
    "outcome": "category",
    "x": "float64",
    "y": "float64",
    "end_x": "float64",
    "end_y": "float64",
    "extra": "string",
}

FREEZE_FRAME_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "event_id": "string",
    "source": "category",
    "player_id": "string",
    "team_id": "string",
    "is_teammate": "boolean",
    "is_actor": "boolean",
    "is_keeper": "boolean",
    "x": "float64",
    "y": "float64",
}

# Long format: one row per entity (ball or player) per frame. Orientation is
# STATIC_HOME_AWAY: the home team attacks left to right in every period.
TRACKING_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "source": "category",
    "period": "Int64",
    "frame": "Int64",
    "timestamp_s": "float64",
    "entity": "category",
    "team_id": "string",
    "player_id": "string",
    "player_name": "string",
    "jersey_no": "Int64",
    "x": "float64",
    "y": "float64",
    "z": "float64",
    "ball_state": "category",
    "ball_owning_team_id": "string",
}

# One row per player per match (matchday squad: starters and substitutes).
LINEUP_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "source": "category",
    "team_id": "string",
    "team_name": "string",
    "side": "category",
    "player_id": "string",
    "player_name": "string",
    "jersey_no": "Int64",
    "is_starter": "boolean",
    "position": "string",
    "position_group": "category",
}

# One row per shot. Same coordinate convention as events (105 x 68, attacking left to
# right). Shootout kicks (period 5) are not shots. Sources with minutes only (Understat)
# leave period/timestamp_s <NA>.
SHOT_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "shot_id": "string",
    "source": "category",
    "period": "Int64",
    "minute": "Int64",
    "timestamp_s": "float64",
    "team_id": "string",
    "team_name": "string",
    "player_id": "string",
    "player_name": "string",
    "outcome": "category",
    "x": "float64",
    "y": "float64",
    "xg": "float64",
    "body_part": "category",
    "situation": "category",
    "extra": "string",
}

# One row per team per match; <NA> where a source lacks a statistic.
TEAM_STATS_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "source": "category",
    "team_id": "string",
    "team_name": "string",
    "side": "category",
    "goals": "Int64",
    "goals_ht": "Int64",
    "shots": "Int64",
    "shots_on_target": "Int64",
    "corners": "Int64",
    "fouls": "Int64",
    "yellow_cards": "Int64",
    "red_cards": "Int64",
    "xg": "float64",
    "np_xg": "float64",
    "ppda": "float64",
    "deep_completions": "Int64",
    "extra": "string",
}

# Long format: one row per bookmaker x market x selection (x opening/closing).
ODDS_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "source": "category",
    "bookmaker": "string",
    "market": "category",
    "selection": "category",
    "line": "float64",
    "odds": "float64",
    "is_closing": "boolean",
}

# Long format, one row per printed table cell (FIFA post-match reports). ``section`` and
# ``metric`` are the report's headings; ``split`` a breakdown (zone, phase, receiver...);
# ``raw`` the cell as printed; ``page`` where to check it in the PDF.
TEAM_METRIC_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "source": "category",
    "team_id": "string",
    "team_name": "string",
    "side": "category",
    "section": "string",
    "metric": "string",
    "split": "string",
    "value": "float64",
    "unit": "category",
    "raw": "string",
    "page": "Int64",
}
PLAYER_METRIC_COLUMNS: Final[dict[str, str]] = {
    "match_id": "string",
    "source": "category",
    "team_id": "string",
    "team_name": "string",
    "side": "category",
    "player_id": "string",
    "player_name": "string",
    "jersey_no": "Int64",
    "section": "string",
    "metric": "string",
    "split": "string",
    "value": "float64",
    "unit": "category",
    "raw": "string",
    "page": "Int64",
}
UNITS: Final = ("count", "pct", "m", "km", "km/h", "s", "min")

# Links between two sources (phase 5, footdata.links): ``_a`` columns belong to the
# first source passed, ``_b`` to the second.
MATCH_LINK_COLUMNS: Final[dict[str, str]] = {
    "match_id_a": "string",
    "match_id_b": "string",
    "date_a": "datetime64[ns]",
    "date_b": "datetime64[ns]",
    "home_a": "string",
    "away_a": "string",
    "home_b": "string",
    "away_b": "string",
    "swapped": "boolean",
    "method": "category",
}
TEAM_LINK_COLUMNS: Final[dict[str, str]] = {
    "team_id_a": "string",
    "team_id_b": "string",
    "name_a": "string",
    "name_b": "string",
    "matches": "Int64",
    "method": "category",
}
PLAYER_LINK_COLUMNS: Final[dict[str, str]] = {
    "player_id_a": "string",
    "player_id_b": "string",
    "name_a": "string",
    "name_b": "string",
    "team_id_a": "string",
    "team_id_b": "string",
    "matches": "Int64",
    "agree": "float64",
    "method": "category",
}
# how a link was made: matches by date / teams only; teams by exact name, alias, similar
# name or learned from the fixtures; players by shirt, name or as the last one left in
# two same-size squads; any by a links file
LINK_METHODS: Final = (
    "date",
    "teams",
    "exact",
    "alias",
    "name",
    "learned",
    "shirt",
    "last",
    "override",
)

SHOT_OUTCOMES: Final = ("goal", "saved", "blocked", "off_target", "post", "own_goal")
BODY_PARTS: Final = ("right_foot", "left_foot", "head", "other")
SITUATIONS: Final = ("open_play", "corner", "set_piece", "free_kick", "penalty")
MARKETS: Final = ("1x2", "over_under", "asian_handicap")
SELECTIONS: Final = ("home", "draw", "away", "over", "under")

SIDES: Final = ("home", "away")
POSITION_GROUPS: Final = ("GK", "DEF", "MID", "FWD")

ENTITIES: Final = ("ball", "player")
BALL_STATES: Final = ("alive", "dead")

COLUMNS_BY_KIND: Final[dict[str, dict[str, str]]] = {
    "events": EVENT_COLUMNS,
    "freeze_frames": FREEZE_FRAME_COLUMNS,
    "tracking": TRACKING_COLUMNS,
    "lineups": LINEUP_COLUMNS,
    "shots": SHOT_COLUMNS,
    "team_stats": TEAM_STATS_COLUMNS,
    "odds": ODDS_COLUMNS,
    "team_metrics": TEAM_METRIC_COLUMNS,
    "player_metrics": PLAYER_METRIC_COLUMNS,
    "match_links": MATCH_LINK_COLUMNS,
    "team_links": TEAM_LINK_COLUMNS,
    "player_links": PLAYER_LINK_COLUMNS,
}

# Fixed category sets, so frames from different sources concatenate without
# falling back to object dtype.
_CATEGORIES: Final[dict[str, list[str]]] = {
    "event_type": sorted(EVENT_TYPES),
    "outcome": sorted(OUTCOMES),
    "entity": list(ENTITIES),
    "ball_state": list(BALL_STATES),
    "side": list(SIDES),
    "position_group": list(POSITION_GROUPS),
    "body_part": list(BODY_PARTS),
    "situation": list(SITUATIONS),
    "market": list(MARKETS),
    "selection": list(SELECTIONS),
    "unit": list(UNITS),
    "method": list(LINK_METHODS),
}


def columns(kind: str) -> dict[str, str]:
    try:
        return COLUMNS_BY_KIND[kind]
    except KeyError:
        known = ", ".join(sorted(COLUMNS_BY_KIND))
        raise SchemaError(f"Unknown kind {kind!r}; known kinds: {known}") from None


def empty(kind: str) -> pd.DataFrame:
    """An empty frame with the canonical columns and dtypes for ``kind``."""
    return conform(pd.DataFrame({c: [] for c in columns(kind)}), kind)


def conform(df: pd.DataFrame, kind: str, source: str | None = None) -> pd.DataFrame:
    """Order columns and cast them to the canonical dtypes. Missing columns raise."""
    cols = columns(kind)
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise SchemaError(f"{kind}: missing columns {missing}")
    out = df.loc[:, list(cols)].copy()
    for col, dtype in cols.items():
        if col in _CATEGORIES:
            out[col] = pd.Categorical(out[col].astype("object"), categories=_CATEGORIES[col])
        elif col == "source":
            cats = [source] if source else sorted({str(v) for v in out[col].dropna()})
            out[col] = pd.Categorical(out[col].astype("object"), categories=cats)
        else:
            out[col] = out[col].astype(dtype)
    return out.reset_index(drop=True)


def validate(df: pd.DataFrame, kind: str) -> None:
    """Raise ``SchemaError`` if ``df`` is not a valid canonical frame for ``kind``."""
    cols = columns(kind)
    if list(df.columns) != list(cols):
        raise SchemaError(f"{kind}: columns {list(df.columns)} != canonical {list(cols)}")
    problems: list[str] = []
    for col, dtype in cols.items():
        actual = str(df[col].dtype)
        if actual != dtype:
            problems.append(f"{col}: dtype {actual} (expected {dtype})")
    for col, allowed in _CATEGORIES.items():
        if col in df.columns:
            bad = set(df[col].dropna().astype(str)) - set(allowed)
            if bad:
                problems.append(f"{col}: unexpected values {sorted(bad)}")
    for col, limit in (
        ("x", PITCH_LENGTH),
        ("end_x", PITCH_LENGTH),
        ("y", PITCH_WIDTH),
        ("end_y", PITCH_WIDTH),
    ):
        if col in df.columns:
            is_ball = (df["entity"] == "ball").fillna(False) if "entity" in df.columns else None
            groups = (
                [(df[col], COORD_TOLERANCE)]
                if is_ball is None
                else [
                    (df.loc[~is_ball, col], COORD_TOLERANCE),
                    (df.loc[is_ball, col], BALL_COORD_TOLERANCE),
                ]
            )
            for values, tol in groups:
                v = values.dropna()
                if ((v < -tol) | (v > limit + tol)).any():
                    problems.append(f"{col}: values outside 0..{limit} (+/-{tol} m)")
    if kind == "shots":
        bad_outcomes = set(df["outcome"].dropna().astype(str)) - set(SHOT_OUTCOMES)
        if bad_outcomes:
            problems.append(f"outcome: not a shot outcome {sorted(bad_outcomes)}")
    if "match_id" in df.columns and df["match_id"].isna().any():
        problems.append("match_id: contains missing values")
    if problems:
        raise SchemaError(f"{kind} frame failed validation:\n  " + "\n  ".join(problems))
