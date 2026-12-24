"""The adapter contract every source implements."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import pandas as pd

from footdata import cache
from footdata.catalog import SeasonEntry, SourceInfo, season_end
from footdata.errors import FootdataError, NotAvailableError

MATCH_COLUMNS: dict[str, str] = {
    "match_id": "string",
    "date": "datetime64[ns]",
    "home_team": "string",
    "away_team": "string",
    "competition": "string",
    "season": "string",
    # namespaced like events.team_id, so matches join to events
    "home_team_id": "string",
    "away_team_id": "string",
    # goals at the end of play incl. extra time, excl. shootout; <NA> if the source lacks it
    "home_score": "Int64",
    "away_score": "Int64",
    # shootout score; <NA> if there wasn't one (or the source doesn't record it)
    "home_penalties": "Int64",
    "away_penalties": "Int64",
}


# How long a downloaded file of a season still being played is trusted.
CURRENT_SEASON_MAX_AGE_S = 12 * 3600
# Minute at which each period starts (StatsBomb/Understat convention: 0-based, continuous).
PERIOD_START_MINUTE = {1: 0, 2: 45, 3: 90, 4: 105}


def freshness(entry: SeasonEntry) -> tuple[float | None, float | None]:
    """``(max_age_s, not_before)`` for a file that grows during ``entry``'s season.

    While the season is on, the file is refreshed every ``CURRENT_SEASON_MAX_AGE_S``. Once
    it is over, a copy downloaded *during* the season is incomplete: fetched one last time.
    """
    if entry.is_live():
        return CURRENT_SEASON_MAX_AGE_S, None
    end = season_end(entry.season)
    return None, datetime(end.year, end.month, end.day, tzinfo=UTC).timestamp()


@dataclass(frozen=True)
class ShotDetails:
    xg: float | None = None
    body_part: str | None = None  # schema.BODY_PARTS
    situation: str | None = None  # schema.SITUATIONS


class Adapter(ABC):
    """Base class for source adapters.

    Subclasses return frames already in the canonical schema (see ``footdata.schema``).
    A kind the source does not offer raises ``NotAvailableError``; never an empty frame.
    Bump ``version`` whenever the adapter's normalisation output changes.
    """

    key: ClassVar[str]
    version: ClassVar[int] = 1
    # Kinds that come as one file per competition-season (results, stats, odds): fd.load
    # calls load_season() once and filters to the requested matches.
    season_kinds: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, info: SourceInfo) -> None:
        self.info = info

    # -- raw files ---------------------------------------------------------------
    def fetch(
        self, relpath: str, max_age_s: float | None = None, not_before: float | None = None
    ) -> Path:
        path = cache.fetch(
            self.key, relpath, self.info.base_url, max_age_s=max_age_s, not_before=not_before
        )
        if path is None:  # pragma: no cover - only optional fetches return None
            raise FootdataError(f"{self.key}: {relpath} unavailable")
        return path

    def fetch_optional(self, relpath: str) -> Path | None:
        return cache.fetch(self.key, relpath, self.info.base_url, optional=True)

    def fetch_season(self, relpath: str, entry: SeasonEntry) -> Path:
        """Like fetch(), for a file that grows while ``entry`` is being played."""
        max_age_s, not_before = freshness(entry)
        return self.fetch(relpath, max_age_s=max_age_s, not_before=not_before)

    # -- contract ----------------------------------------------------------------
    @abstractmethod
    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        """Matches in ``entry``, with ``MATCH_COLUMNS``."""

    def loadable(self, kind: str, matches: pd.DataFrame) -> pd.DataFrame:
        """The matches ``match_ids="all"`` stands for (e.g. without unplayed fixtures)."""
        return matches

    @abstractmethod
    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Canonical events for one match (``match_id`` is the bare provider id)."""

    def load_freeze_frames(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError(f"{self.info.name} does not offer freeze frames")

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Matchday squad for one match, from the provider's own lineup data."""
        raise NotAvailableError(f"{self.info.name} does not offer lineups")

    def load_tracking(self, entry: SeasonEntry, match_id: str) -> Iterator[pd.DataFrame]:
        """Canonical tracking for one match, yielded in chunks (bounded memory)."""
        raise NotAvailableError(f"{self.info.name} does not offer tracking data")

    def load_shots(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Canonical shots for one match. Event sources derive them from their events."""
        return self.derive_shots(self.load_events(entry, match_id))

    def load_team_stats(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError(f"{self.info.name} does not offer team match stats")

    def load_odds(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError(f"{self.info.name} does not offer betting odds")

    def load_team_metrics(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError(f"{self.info.name} does not offer report team metrics")

    def load_player_metrics(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError(f"{self.info.name} does not offer report player metrics")

    def load_season(self, kind: str, entry: SeasonEntry) -> pd.DataFrame:
        """A whole competition-season of a ``season_kinds`` kind, canonical."""
        raise NotAvailableError(f"{self.info.name} does not offer {kind!r} per season")

    # -- shots from events -------------------------------------------------------
    def shot_details(self, extra: dict[str, Any]) -> ShotDetails:
        """(xg, body_part, situation) from one shot's raw provider event; <NA> if unknown."""
        return ShotDetails()

    def derive_shots(self, events: pd.DataFrame) -> pd.DataFrame:
        """Canonical shots from canonical events (shootout kicks excluded)."""
        from footdata import schema

        is_shot = (events["event_type"] == "SHOT").fillna(False) & (events["period"] < 5).fillna(
            True
        )
        sh = events[is_shot].reset_index(drop=True)
        details = [
            self.shot_details(json.loads(e) if isinstance(e, str) else {}) for e in sh["extra"]
        ]
        offset = sh["period"].map(PERIOD_START_MINUTE).astype("Int64")
        minute = (sh["timestamp_s"] // 60).astype("Int64") + offset
        df = pd.DataFrame(
            {
                "match_id": sh["match_id"],
                "shot_id": sh["event_id"],
                "source": self.key,
                "period": sh["period"],
                "minute": minute,
                "timestamp_s": sh["timestamp_s"],
                "team_id": sh["team_id"],
                "team_name": sh["team_name"],
                "player_id": sh["player_id"],
                "player_name": sh["player_name"],
                "outcome": sh["outcome"].astype("object"),
                "x": sh["x"],
                "y": sh["y"],
                "xg": [d.xg for d in details],
                "body_part": [d.body_part for d in details],
                "situation": [d.situation for d in details],
                "extra": sh["extra"],
            }
        )
        df["xg"] = pd.to_numeric(df["xg"], errors="coerce")
        return schema.conform(df, "shots", source=self.key)

    def check_kind(self, kind: str, entry: SeasonEntry) -> None:
        if kind not in entry.kinds:
            offered = ", ".join(entry.kinds)
            raise NotAvailableError(
                f"{self.info.name} has no {kind!r} for {entry.competition} {entry.season} "
                f"(offered: {offered})"
            )

    def tracking(self, entry: SeasonEntry, match_id: str) -> Iterator[pd.DataFrame]:
        self.check_kind("tracking", entry)
        return self.load_tracking(entry, match_id)

    def load(self, kind: str, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Event-like kinds (one DataFrame per match). Tracking goes through ``tracking()``."""
        self.check_kind(kind, entry)
        loaders = {
            "events": self.load_events,
            "freeze_frames": self.load_freeze_frames,
            "lineups": self.load_lineups,
            "shots": self.load_shots,
            "team_stats": self.load_team_stats,
            "odds": self.load_odds,
            "team_metrics": self.load_team_metrics,
            "player_metrics": self.load_player_metrics,
        }
        if kind not in loaders:
            raise NotAvailableError(f"Unknown kind {kind!r}")
        return loaders[kind](entry, match_id)


def matches_frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    """Build the canonical match list; keys a source doesn't have become <NA>."""
    df = pd.DataFrame(
        [{c: r.get(c) for c in MATCH_COLUMNS} for r in rows], columns=list(MATCH_COLUMNS)
    )
    df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_localize(None).dt.normalize()
    df = df.astype(MATCH_COLUMNS)
    return df.sort_values(["date", "match_id"]).reset_index(drop=True)


def lineups_frame(rows: list[dict[str, object]], source: str) -> pd.DataFrame:
    """Canonical lineups from per-player dicts (missing keys become <NA>)."""
    from footdata import schema

    df = pd.DataFrame(
        [{c: r.get(c) for c in schema.LINEUP_COLUMNS} for r in rows],
        columns=list(schema.LINEUP_COLUMNS),
    )
    df["source"] = source
    df["position_group"] = df["position_group"].where(
        df["position_group"].isin(schema.POSITION_GROUPS), None
    )
    return schema.conform(df, "lineups", source=source)
