"""Working with canonical tracking frames: orientation and frame-to-event alignment.

Tracking from ``fd.load(kind="tracking")`` is in STATIC_HOME_AWAY orientation (the home
team attacks left to right in every period); events are in their acting team's
direction. These helpers bridge the two.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from footdata import schema
from footdata.errors import FootdataError

ALIGN_EVENT_TYPES = ("PASS", "SHOT")
OFFSET_SEARCH_S = 60.0
# Event logging lags the ball by a variable 0-2 s (IDSSE J03WMX: median -0.76 s, IQR
# -1.88..-0.13 s); `refine="ball"` searches this window around each event's time. Chosen on
# J03WMX by an independent check (passer-to-ball distance at the chosen frame): 89% < 3 m,
# vs 85% for -2.5..+0.5 s and 75% for -1.5..+0.5 s. See docs/phase2-tracking.md.
REFINE_WINDOW_S = (-4.0, 1.0)


def _teams(tracking: pd.DataFrame) -> dict[str, dict[str, dict[str, str]]]:
    teams = tracking.attrs.get("teams")
    if not teams:
        raise FootdataError(
            "This tracking frame has no team metadata (df.attrs['teams']); "
            "load it with fd.load(kind='tracking')"
        )
    return dict(teams)


def _mirror(df: pd.DataFrame, mask: pd.Series | None = None) -> pd.DataFrame:
    out = df.copy()
    m = slice(None) if mask is None else mask
    out.loc[m, "x"] = schema.PITCH_LENGTH - out.loc[m, "x"]
    out.loc[m, "y"] = schema.PITCH_WIDTH - out.loc[m, "y"]
    return out


def to_team_direction(tracking: pd.DataFrame, team_id: str) -> pd.DataFrame:
    """Return ``tracking`` with ``team_id`` attacking left to right (like the event schema).

    Canonical tracking has the home team attacking left to right, so frames of matches
    where ``team_id`` is the away side are mirrored.
    """
    teams = _teams(tracking)
    known = [m for m, t in teams.items() if team_id in (t["home"]["id"], t["away"]["id"])]
    if not known:
        raise FootdataError(f"team {team_id!r} is not in this tracking frame")
    away_matches = [m for m, t in teams.items() if t["away"]["id"] == team_id]
    out = _mirror(tracking, tracking["match_id"].isin(away_matches))
    out.attrs = {**tracking.attrs, "orientation": f"{team_id} attacking left to right"}
    return out


def _frames(tracking: pd.DataFrame) -> pd.DataFrame:
    """One row per frame: the ball's position (the frame's time base)."""
    ball = tracking[tracking["entity"] == "ball"]
    return (
        ball[["match_id", "period", "frame", "timestamp_s", "x", "y"]]
        .dropna(subset=["timestamp_s"])
        .sort_values(["match_id", "period", "timestamp_s"])
        .reset_index(drop=True)
    )


def _event_side(
    events: pd.DataFrame, teams: dict[str, dict[str, str]], same_source: bool
) -> pd.Series:
    """'home' / 'away' / NA for each event's acting team, by id (same provider) or name."""
    if same_source:
        lookup = {teams["home"]["id"]: "home", teams["away"]["id"]: "away"}
        return events["team_id"].map(lookup)
    norm = {
        str(teams["home"]["name"]).casefold(): "home",
        str(teams["away"]["name"]).casefold(): "away",
    }
    side = events["team_name"].astype("string").str.casefold().map(norm)
    if side.isna().all() and events["team_name"].notna().any():
        raise FootdataError(
            f"Can't match event teams {sorted(events['team_name'].dropna().unique())} to "
            f"tracking teams {teams['home']['name']!r} / {teams['away']['name']!r}"
        )
    return side


def _event_xy_home_frame(events: pd.DataFrame, side: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """Event locations converted to the tracking orientation (home attacks left to right)."""
    away = (side == "away").to_numpy(dtype=bool, na_value=False)
    x = events["x"].to_numpy(dtype=float, na_value=np.nan).copy()
    y = events["y"].to_numpy(dtype=float, na_value=np.nan).copy()
    x[away] = schema.PITCH_LENGTH - x[away]
    y[away] = schema.PITCH_WIDTH - y[away]
    return x, y


def _nearest(ts: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Index of the time-nearest entry of sorted ``ts`` for each ``t``."""
    if len(ts) == 1:
        return np.zeros(len(t), dtype=int)
    i = np.clip(np.searchsorted(ts, t), 1, len(ts) - 1)
    return np.where(np.abs(t - ts[i - 1]) <= np.abs(ts[i] - t), i - 1, i)


def _ball_at(frames: pd.DataFrame, t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Nearest frame (by time) for each t: (ball x, ball y, |time gap|)."""
    ts = frames["timestamp_s"].to_numpy(dtype=float)
    j = _nearest(ts, t)
    return frames["x"].to_numpy()[j], frames["y"].to_numpy()[j], np.abs(ts[j] - t)


def estimate_offset(
    events: pd.DataFrame, tracking: pd.DataFrame, period: int, search_s: float = OFFSET_SEARCH_S
) -> tuple[float, float]:
    """Clock offset (s) to add to event times so they line up with tracking, for one period.

    For events and tracking from different providers (one match each). Grid-searches
    ±``search_s`` at 0.2 s, then refines at 0.02 s, minimising the median distance
    between pass/shot locations and the ball. Returns (offset_s, median_m).
    """
    match_id = tracking["match_id"].iloc[0]
    teams = _teams(tracking)[match_id]
    same_source = set(events["source"].astype(str)) == set(tracking["source"].astype(str))
    ev = events[
        (events["period"] == period)
        & events["event_type"].isin(ALIGN_EVENT_TYPES)
        & events["x"].notna()
        & events["timestamp_s"].notna()
    ]
    frames = _frames(tracking[tracking["period"] == period])
    if len(ev) < 5 or len(frames) < 2:
        raise FootdataError(f"not enough events/frames in period {period} to estimate an offset")
    ex, ey = _event_xy_home_frame(ev, _event_side(ev, teams, same_source))
    t = ev["timestamp_s"].to_numpy(dtype=float)

    def score(offset: float) -> float:
        bx, by, _ = _ball_at(frames, t + offset)
        return float(np.nanmedian(np.hypot(bx - ex, by - ey)))

    coarse = np.arange(-search_s, search_s + 1e-9, 0.2)
    best = coarse[int(np.argmin([score(o) for o in coarse]))]
    fine = np.arange(best - 0.2, best + 0.2 + 1e-9, 0.02)
    scores = [score(o) for o in fine]
    k = int(np.argmin(scores))
    return round(float(fine[k]), 2), round(float(scores[k]), 2)


def align(
    events: pd.DataFrame,
    tracking: pd.DataFrame,
    max_gap_s: float = 0.2,
    offset_s: float | dict[int, float] | str | None = None,
    refine: str | None = None,
    window_s: tuple[float, float] = REFINE_WINDOW_S,
) -> pd.DataFrame:
    """Attach the nearest tracking ``frame`` to each event.

    Same provider (e.g. IDSSE events + IDSSE tracking): events are matched by match id,
    period and time. Different providers (e.g. StatsBomb events + PFF tracking; one match
    each, paired by you): clocks differ, so pass ``offset_s`` (seconds, or per period),
    or ``"auto"`` to estimate it per period from passes and shots. Adds ``frame`` and
    ``frame_gap_s`` (NA when no frame is within ``max_gap_s``); the offsets used are in
    ``attrs["alignment"]``.

    Event times are logged by hand and lag the ball by a variable amount (up to ~2 s).
    ``refine="ball"`` snaps each event that has a location to the frame within
    ``window_s`` (default -4..+1 s, relative to its time) where the ball is closest to
    the event location, and adds ``frame_shift_s`` and ``ball_dist_m``. Events without
    a location keep the time-nearest frame.
    """
    if refine not in (None, "ball"):
        raise FootdataError("refine must be None or 'ball'")
    ev_sources = set(events["source"].astype(str))
    tr_sources = set(tracking["source"].astype(str))
    same_source = ev_sources == tr_sources
    out = events.copy()
    out["frame"] = pd.array([pd.NA] * len(out), dtype="Int64")
    out["frame_gap_s"] = np.nan
    if refine == "ball":
        out["frame_shift_s"] = np.nan
        out["ball_dist_m"] = np.nan
    info: dict[int, dict[str, Any]] = {}

    if same_source:
        if offset_s is not None:
            raise FootdataError("offset_s is only for events and tracking from different providers")
        shared = set(events["match_id"]) & set(tracking["match_id"])
        if not shared:
            raise FootdataError("events and tracking share no match_id")
        pairs = [(m, m) for m in sorted(shared)]
    else:
        if events["match_id"].nunique() != 1 or tracking["match_id"].nunique() != 1:
            raise FootdataError("cross-provider alignment needs exactly one match in each frame")
        if offset_s is None:
            raise FootdataError(
                "events and tracking come from different providers with different clocks: "
                "pass offset_s=<seconds> or offset_s='auto'"
            )
        pairs = [(events["match_id"].iloc[0], tracking["match_id"].iloc[0])]

    for ev_mid, tr_mid in pairs:
        tr_match = tracking[tracking["match_id"] == tr_mid]
        teams = _teams(tr_match)[tr_mid]
        for period in sorted(set(events.loc[events["match_id"] == ev_mid, "period"].dropna())):
            p = int(period)
            frames = _frames(tr_match[tr_match["period"] == p])
            if frames.empty:
                continue
            if offset_s == "auto":
                offset, resid = estimate_offset(events, tr_match, p)
                info[p] = {"offset_s": offset, "median_event_ball_m": resid}
            elif isinstance(offset_s, dict):
                offset = float(offset_s.get(p, 0.0))
                info[p] = {"offset_s": offset}
            else:
                offset = float(offset_s or 0.0)
                if offset:
                    info[p] = {"offset_s": offset}
            sel = (out["match_id"] == ev_mid) & (out["period"] == p) & out["timestamp_s"].notna()
            t = out.loc[sel, "timestamp_s"].to_numpy(dtype=float) + offset
            ts = frames["timestamp_s"].to_numpy(dtype=float)
            j = _nearest(ts, t)
            gap = np.abs(ts[j] - t)
            ok = gap <= max_gap_s
            fid = frames["frame"].to_numpy()
            out.loc[sel, "frame"] = pd.array(
                [int(fid[k]) if ok[n] else pd.NA for n, k in enumerate(j)], dtype="Int64"
            )
            out.loc[sel, "frame_gap_s"] = np.where(ok, gap, np.nan)
            if refine == "ball":
                _refine_to_ball(out, sel, frames, t, window_s, teams, same_source)
    out.attrs = {**events.attrs, "alignment": info, "tracking_source": sorted(tr_sources)}
    return out


def _refine_to_ball(
    out: pd.DataFrame,
    sel: pd.Series,
    frames: pd.DataFrame,
    t: np.ndarray,
    window_s: tuple[float, float],
    teams: dict[str, dict[str, str]],
    same_source: bool,
) -> None:
    """Per event: the frame within the window where the ball is nearest the event."""
    rows = out.loc[sel]
    ex, ey = _event_xy_home_frame(rows, _event_side(rows, teams, same_source))
    ts = frames["timestamp_s"].to_numpy(dtype=float)
    bx = frames["x"].to_numpy(dtype=float)
    by = frames["y"].to_numpy(dtype=float)
    fid = frames["frame"].to_numpy()
    lo = np.searchsorted(ts, t + window_s[0])
    hi = np.searchsorted(ts, t + window_s[1], side="right")
    new_frame = list(out.loc[sel, "frame"])
    shift = np.full(len(t), np.nan)
    dist = np.full(len(t), np.nan)
    for k in range(len(t)):
        if np.isnan(ex[k]) or hi[k] <= lo[k]:
            continue
        d = np.hypot(bx[lo[k] : hi[k]] - ex[k], by[lo[k] : hi[k]] - ey[k])
        if np.all(np.isnan(d)):
            continue
        j = lo[k] + int(np.nanargmin(d))
        new_frame[k] = int(fid[j])
        shift[k] = ts[j] - t[k]
        dist[k] = float(np.nanmin(d))
    out.loc[sel, "frame"] = pd.array(new_frame, dtype="Int64")
    out.loc[sel, "frame_shift_s"] = shift
    out.loc[sel, "ball_dist_m"] = dist


def frame_at(tracking: pd.DataFrame, event: pd.Series, team_direction: bool = True) -> pd.DataFrame:
    """Tracking rows at an aligned event's frame (see ``align``).

    With ``team_direction`` (default) the snapshot is mirrored into the event team's
    attacking direction, so it overlays the event's own x/y. Works for same-provider
    pairs (team ids) and cross-provider pairs (team names).
    """
    if pd.isna(event.get("frame")):
        raise FootdataError("event has no aligned frame: run fd.align(events, tracking) first")
    snap = tracking[tracking["frame"] == int(event["frame"])]
    if snap["match_id"].nunique() > 1:
        snap = snap[snap["match_id"] == event["match_id"]]
    if not team_direction or snap.empty:
        return snap.reset_index(drop=True)
    teams = _teams(tracking)[snap["match_id"].iloc[0]]
    same_source = str(event["source"]) == str(snap["source"].iloc[0])
    side = _event_side(pd.DataFrame([event]), teams, same_source).iloc[0]
    out = _mirror(snap) if side == "away" else snap.copy()
    return out.reset_index(drop=True)
