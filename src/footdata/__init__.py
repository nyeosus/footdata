"""footdata: one consistent interface to free football (soccer) data sources.

>>> import footdata as fd
>>> fd.available()                                   # what can I load?
>>> m = fd.matches("statsbomb", "World Cup", "2018")  # cheap: metadata only
>>> ev = fd.load("statsbomb", "World Cup", "2018", match_ids=m.match_id[:3])
>>> ev = fd.load("wyscout", "World Cup", "2018", match_ids="all")  # same columns
>>> tr = fd.load("idsse", "Bundesliga", "2022/23", kind="tracking",
...              match_ids=["idsse:J03WMX"], period=2, start_s=2500, end_s=2560)
>>> ev = fd.align(ev, tr, refine="ball")              # attach the matching frame
>>> fd.link_matches("statsbomb", "fifa", "World Cup", "2022")  # ids across sources
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from typing import Literal

import pandas as pd

from footdata import cache, schema
from footdata.adapters import get_adapter
from footdata.adapters.base import Adapter
from footdata.cache import set_cache_dir, set_local_path
from footdata.catalog import SeasonEntry, SourceInfo, load_catalog
from footdata.errors import (
    FootdataError,
    NotAvailableError,
    SchemaError,
    UnknownCompetitionError,
)
from footdata.extra import expand_extra
from footdata.ids import make_id, raw_id
from footdata.links import link_matches, link_players, link_teams, set_links_file
from footdata.tracking import align, estimate_offset, frame_at, to_team_direction

__version__ = "0.7.0"

__all__ = [
    "FootdataError",
    "NotAvailableError",
    "SchemaError",
    "UnknownCompetitionError",
    "align",
    "available",
    "estimate_offset",
    "expand_extra",
    "frame_at",
    "link_matches",
    "link_players",
    "link_teams",
    "load",
    "matches",
    "set_cache_dir",
    "set_links_file",
    "set_local_path",
    "to_team_direction",
]


def available(source: str | None = None) -> pd.DataFrame:
    """Every source/competition/season footdata can load, with kinds, coverage and licence.

    ``source`` limits the list to one source (football-data alone has several hundred
    competition-seasons).
    """
    return load_catalog().to_frame(source)


def matches(source: str, competition: str, season: str | int) -> pd.DataFrame:
    """Matches for a competition-season: ``match_id, date, home_team, away_team, ...``.

    Only downloads the provider's (small) match list, never event data.
    """
    entry = load_catalog().resolve(source, competition, season)
    return get_adapter(source).list_matches(entry)


def load(
    source: str,
    competition: str,
    season: str | int,
    kind: str = "events",
    match_ids: Iterable[str | int] | Literal["all"] | None = None,
    progress: bool = True,
    period: int | None = None,
    start_s: float | None = None,
    end_s: float | None = None,
    every: int = 1,
) -> pd.DataFrame:
    """Load ``kind`` data for some matches of a competition-season, in the canonical schema.

    ``match_ids`` takes ids from :func:`matches` (namespaced like ``"statsbomb:7525"`` or
    bare provider ids). Pass ``"all"`` to load the whole competition-season; it must be
    asked for explicitly because it can mean hundreds of downloads.

    Tracking only: ``period``, ``start_s`` / ``end_s`` (seconds since the period start)
    and ``every`` (keep every n-th frame) select a window. The first load of a match
    parses it once (several minutes, a few GB of RAM) into the cache; windows are then
    read lazily from Parquet. Tracking for several matches needs a window.
    """
    windowed = period is not None or start_s is not None or end_s is not None
    if kind != "tracking" and (windowed or every != 1):
        raise FootdataError("period / start_s / end_s / every apply to kind='tracking' only")
    if every < 1:
        raise FootdataError("every must be >= 1")
    catalog = load_catalog()
    entry = catalog.resolve(source, competition, season)
    info = catalog.source(source)
    adapter = get_adapter(source)
    if kind not in entry.kinds:
        if not entry.kinds:
            raise NotAvailableError(
                f"{info.name} offers match lists only: use fd.matches({info.key!r}, ...)"
            )
        raise NotAvailableError(
            f"{info.name} has no {kind!r} for {entry.competition} {entry.season} "
            f"(offered: {', '.join(entry.kinds)})"
        )

    match_list = adapter.list_matches(entry)
    listed = match_list["match_id"].tolist()
    if match_ids is None:
        raise FootdataError(
            f"{info.key} {entry.competition} {entry.season} has {len(listed)} matches "
            f"({entry.coverage}). Pass match_ids=[...] (see fd.matches()) "
            f"or match_ids='all' to load all {len(listed)}."
        )
    if isinstance(match_ids, str) and match_ids == "all":
        # e.g. unplayed fixtures of a season still being played are left out
        wanted = [raw_id(m, info.key) for m in adapter.loadable(kind, match_list)["match_id"]]
    else:
        if isinstance(match_ids, (str, int)):
            match_ids = [match_ids]
        wanted = [raw_id(m, info.key) for m in match_ids]
        known = {raw_id(m, info.key) for m in listed}
        unknown = [m for m in wanted if m not in known]
        if unknown:
            raise FootdataError(
                f"Not in {info.key} {entry.competition} {entry.season}: {unknown[:5]}"
                + (" ..." if len(unknown) > 5 else "")
            )

    if kind in adapter.season_kinds:
        whole = _load_season(adapter, entry, kind)
        ids = {make_id(info.key, m) for m in wanted}
        return _finish(whole[whole["match_id"].isin(ids)], kind, info, entry)

    if kind == "tracking":
        if len(wanted) > 1 and not windowed:
            raise FootdataError(
                f"Tracking for {len(wanted)} matches without a window would be ~3M rows per "
                "match: pass period/start_s/end_s, or load matches one at a time"
            )
        return _load_tracking(adapter, entry, info, wanted, progress, period, start_s, end_s, every)

    frames = []
    for i, mid in enumerate(wanted, 1):
        if progress and len(wanted) > 1:
            print(
                f"\r{info.key}: {kind} {i}/{len(wanted)} ({mid})",
                end="",
                file=sys.stderr,
                flush=True,
            )
        frames.append(_load_one(adapter, entry, kind, mid))
    if progress and len(wanted) > 1:
        print(file=sys.stderr)

    return _finish(
        pd.concat(frames, ignore_index=True) if frames else schema.empty(kind), kind, info, entry
    )


def _finish(df: pd.DataFrame, kind: str, info: SourceInfo, entry: SeasonEntry) -> pd.DataFrame:
    """Conform, validate and label a loaded frame."""
    df = schema.conform(df, kind, source=info.key)
    schema.validate(df, kind)
    df.attrs.update(
        {
            "source": info.key,
            "licence": info.licence,
            "attribution": info.attribution,
            "schema_version": schema.SCHEMA_VERSION,
            "competition": entry.competition,
            "season": entry.season,
            "kind": kind,
        }
    )
    return df


def _load_one(adapter: Adapter, entry: SeasonEntry, kind: str, match_id: str) -> pd.DataFrame:
    """One match from the normalised cache, or from the adapter (then cached)."""
    path = cache.normalised_path(adapter.key, kind, match_id, adapter.version)
    cached = cache.read_normalised(path)
    if cached is not None:
        return schema.conform(cached, kind, source=adapter.key)
    if kind == "shots" and "events" in entry.kinds:
        # Derived from the (cached) events, so a match's events are parsed only once.
        df = adapter.derive_shots(_load_one(adapter, entry, "events", match_id))
    else:
        df = adapter.load(kind, entry, match_id)
    cache.write_normalised(df, path)
    return df


def _load_season(adapter: Adapter, entry: SeasonEntry, kind: str) -> pd.DataFrame:
    """A whole competition-season of ``kind``; cached unless the season is still running."""
    label = f"season-{entry.competition}-{entry.season}"
    path = cache.normalised_path(adapter.key, kind, label, adapter.version)
    live = entry.is_live()
    if not live:
        cached = cache.read_normalised(path)
        if cached is not None:
            return schema.conform(cached, kind, source=adapter.key)
    df = schema.conform(adapter.load_season(kind, entry), kind, source=adapter.key)
    if not live:
        cache.write_normalised(df, path)
    return df


def _load_tracking(
    adapter: Adapter,
    entry: SeasonEntry,
    info: SourceInfo,
    wanted: list[str],
    progress: bool,
    period: int | None,
    start_s: float | None,
    end_s: float | None,
    every: int,
) -> pd.DataFrame:
    frames, teams = [], {}
    for mid in wanted:
        target = cache.tracking_dir(adapter.key, f"{adapter.key}:{mid}", adapter.version)
        if not cache.has_tracking(target):
            if progress:
                print(
                    f"{info.key}: normalising tracking for {mid} (one-off; can take several "
                    "minutes and a few GB of RAM)...",
                    file=sys.stderr,
                    flush=True,
                )
            cache.write_tracking(adapter.tracking(entry, mid), target)
        part = cache.read_tracking(target, period, start_s, end_s)
        teams[f"{adapter.key}:{mid}"] = cache.tracking_meta(target).get("teams")
        if part is not None and not part.empty:
            if every > 1:
                keep = part.groupby("period")["frame"].transform(
                    lambda f: (f - f.min()) % every == 0
                )
                part = part[keep]
            frames.append(part)
    df = (
        schema.conform(pd.concat(frames, ignore_index=True), "tracking", source=info.key)
        if frames
        else schema.empty("tracking")
    )
    schema.validate(df, "tracking")
    df.attrs.update(
        {
            "source": info.key,
            "licence": info.licence,
            "attribution": info.attribution,
            "schema_version": schema.SCHEMA_VERSION,
            "competition": entry.competition,
            "season": entry.season,
            "kind": "tracking",
            "orientation": "home team attacking left to right (STATIC_HOME_AWAY)",
            "teams": teams,
        }
    )
    return df
