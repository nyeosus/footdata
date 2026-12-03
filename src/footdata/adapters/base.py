"""The adapter contract every source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path
from typing import ClassVar

import pandas as pd

from footdata import cache
from footdata.catalog import SeasonEntry, SourceInfo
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


class Adapter(ABC):
    """Base class for source adapters.

    Subclasses return frames already in the canonical schema (see ``footdata.schema``).
    A kind the source does not offer raises ``NotAvailableError``; never an empty frame.
    Bump ``version`` whenever the adapter's normalisation output changes.
    """

    key: ClassVar[str]
    version: ClassVar[int] = 1

    def __init__(self, info: SourceInfo) -> None:
        self.info = info

    # -- raw files ---------------------------------------------------------------
    def fetch(self, relpath: str) -> Path:
        path = cache.fetch(self.key, relpath, self.info.base_url)
        if path is None:  # pragma: no cover - only optional fetches return None
            raise FootdataError(f"{self.key}: {relpath} unavailable")
        return path

    def fetch_optional(self, relpath: str) -> Path | None:
        return cache.fetch(self.key, relpath, self.info.base_url, optional=True)

    # -- contract ----------------------------------------------------------------
    @abstractmethod
    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        """Matches in ``entry``, with ``MATCH_COLUMNS``."""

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
