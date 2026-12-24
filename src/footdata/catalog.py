"""Read ``catalog.yaml`` and answer "what can I load?".

Resolves the competition and season names users type (aliases, season formats) to the
catalog's canonical entries.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any

import pandas as pd
import yaml

from footdata.errors import UnknownCompetitionError


@dataclass(frozen=True)
class SeasonEntry:
    """One competition-season offered by one source."""

    source: str
    competition: str
    season: str
    kinds: tuple[str, ...]
    matches: int
    coverage: str
    ids: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

    def is_live(self, today: dt.date | None = None) -> bool:
        """Whether results may still be added: ``today`` is before the season's end."""
        return (today or dt.date.today()) < season_end(self.season)


@dataclass(frozen=True)
class SourceInfo:
    key: str
    name: str
    homepage: str
    licence: str
    attribution: str
    base_url: str
    kinds: tuple[str, ...]
    seasons: tuple[SeasonEntry, ...]
    local_only: bool = False  # never downloaded: read from fd.set_local_path(source, ...)


@dataclass(frozen=True)
class Catalog:
    sources: dict[str, SourceInfo]
    aliases: dict[str, str]  # lower-cased alias or canonical name -> canonical name
    source_aliases: dict[str, str] = field(default_factory=dict)  # e.g. football-data

    def source(self, key: str) -> SourceInfo:
        name = key.lower().strip()
        name = self.source_aliases.get(name, name)
        try:
            return self.sources[name]
        except KeyError:
            known = ", ".join(sorted(self.sources))
            raise UnknownCompetitionError(
                f"Unknown source {key!r}. Available sources: {known}"
            ) from None

    def resolve(self, source: str, competition: str, season: str | int) -> SeasonEntry:
        """Find the catalog entry for ``source``/``competition``/``season``."""
        info = self.source(source)
        comp = self.canonical_competition(competition)
        seasons_for_comp = [s for s in info.seasons if s.competition == comp]
        if not seasons_for_comp:
            offered = sorted({s.competition for s in info.seasons})
            hint = _suggest(competition, offered)
            raise UnknownCompetitionError(
                f"{info.key} has no competition {competition!r}{hint}. "
                f"Offered: {', '.join(offered)}"
            )
        wanted = normalise_season(season)
        for entry in seasons_for_comp:
            if entry.season == wanted:
                return entry
        season_list = ", ".join(s.season for s in seasons_for_comp)
        raise UnknownCompetitionError(
            f"{info.key} has no {comp} season {season!r} (read as {wanted!r}). "
            f"Seasons offered: {season_list}"
        )

    def canonical_competition(self, name: str) -> str:
        key = _norm_name(name)
        if key in self.aliases:
            return self.aliases[key]
        # Unknown names pass through unchanged; resolve() reports them with suggestions.
        return name

    def to_frame(self, source: str | None = None) -> pd.DataFrame:
        infos = [self.source(source)] if source else list(self.sources.values())
        rows = [
            {
                "source": e.source,
                "competition": e.competition,
                "season": e.season,
                "kinds": ", ".join(e.kinds),
                "matches": e.matches,
                "coverage": e.coverage,
                "licence": info.licence,
            }
            for info in infos
            for e in info.seasons
        ]
        return pd.DataFrame(rows)


_SPLIT_SEASON = re.compile(r"^(\d{2}|\d{4})\s*[/\-_]\s*(\d{2}|\d{4})$")


def normalise_season(season: str | int) -> str:
    """Canonical season label.

    ``"2015/16"``, ``"2015/2016"``, ``"2015-16"``, ``"15/16"`` all give ``"2015/16"``;
    ``2018`` and ``"2018"`` give ``"2018"``. A plain word (e.g. ``"sample"`` for undated
    sample data) is returned lower-cased.
    """
    text = str(season).strip()
    if re.fullmatch(r"\d{4}", text):
        return text
    if re.fullmatch(r"[A-Za-z]+", text):
        return text.lower()
    m = _SPLIT_SEASON.match(text)
    if not m:
        raise UnknownCompetitionError(
            f"Cannot read season {season!r}; use e.g. '2015/16' or '2018'"
        )
    start, end = m.groups()
    start_year = int(start) if len(start) == 4 else 2000 + int(start)
    if len(start) == 2 and start_year > 2060:  # e.g. "98/99"
        start_year -= 100
    end_two = int(end) % 100
    if end_two != (start_year + 1) % 100:
        raise UnknownCompetitionError(f"Season {season!r} does not span consecutive years")
    return f"{start_year}/{end_two:02d}"


def current_season(split_year: bool, today: dt.date | None = None) -> str:
    """The season being played on ``today``: split-year seasons start in July."""
    today = today or dt.date.today()
    if not split_year:
        return str(today.year)
    start = today.year if today.month >= 7 else today.year - 1
    return f"{start}/{(start + 1) % 100:02d}"


def season_end(season: str) -> dt.date:
    """First day after a canonical season: 1 July for split years, 1 January otherwise.

    Undated seasons (sample data) count as long over.
    """
    if re.fullmatch(r"\d{4}/\d{2}", season):
        return dt.date(int(season[:4]) + 1, 7, 1)
    if re.fullmatch(r"\d{4}", season):
        return dt.date(int(season) + 1, 1, 1)
    return dt.date.min


def season_range(first: str, last: str, today: dt.date | None = None) -> list[str]:
    """Canonical seasons from ``first`` to ``last`` inclusive; ``last`` may be 'current'."""
    first = normalise_season(first)
    split = "/" in first
    last = current_season(split, today) if last == "current" else normalise_season(last)
    if ("/" in last) != split:
        raise ValueError(f"Season range mixes formats: {first!r} .. {last!r}")
    start, end = int(first[:4]), int(last[:4])
    if end < start:
        raise ValueError(f"Empty season range {first!r} .. {last!r}")
    if split:
        return [f"{y}/{(y + 1) % 100:02d}" for y in range(start, end + 1)]
    return [str(y) for y in range(start, end + 1)]


_ENTRY_KEYS = {
    "competition",
    "season",
    "season_list",
    "seasons_from",
    "seasons_to",
    "kinds",
    "matches",
    "coverage",
}


def _with_implied(kinds: list[str]) -> tuple[str, ...]:
    """Every source with events also offers shots (derived from its events)."""
    out = list(kinds)
    if "events" in out and "shots" not in out:
        out.insert(out.index("events") + 1, "shots")
    return tuple(out)


def _norm_name(name: str) -> str:
    return " ".join(name.lower().replace("’", "'").split())


def _suggest(name: str, options: list[str]) -> str:
    close = difflib.get_close_matches(name, options, n=3, cutoff=0.5)
    return f" (did you mean {', '.join(repr(c) for c in close)}?)" if close else ""


def _parse(raw: dict[str, Any], today: dt.date | None = None) -> Catalog:
    aliases: dict[str, str] = {}
    for canonical, extra in (raw.get("aliases") or {}).items():
        aliases[_norm_name(canonical)] = canonical
        for alias in extra:
            aliases[_norm_name(alias)] = canonical
    sources: dict[str, SourceInfo] = {}
    for key, src in raw["sources"].items():
        entries = []
        for s in src["seasons"]:
            ids = {k: v for k, v in s.items() if k not in _ENTRY_KEYS}
            if "seasons_from" in s:
                # A range, e.g. football-data's 1993/94 .. current: one entry per season.
                last = str(s.get("seasons_to", "current"))
                seasons = season_range(str(s["seasons_from"]), last, today)
            elif "season_list" in s:
                seasons = [normalise_season(x) for x in s["season_list"]]
            else:
                seasons = [normalise_season(s["season"])]
            for season in seasons:
                entries.append(
                    SeasonEntry(
                        source=key,
                        competition=s["competition"],
                        season=season,
                        kinds=_with_implied(s["kinds"]),
                        matches=int(s.get("matches", 0)),
                        coverage=s["coverage"],
                        ids=ids,
                    )
                )
            aliases.setdefault(_norm_name(s["competition"]), s["competition"])
        sources[key] = SourceInfo(
            key=key,
            name=src["name"],
            homepage=src["homepage"],
            licence=src["licence"],
            attribution=src["attribution"],
            base_url=src["base_url"],
            kinds=_with_implied(src["kinds"]),
            seasons=tuple(entries),
            local_only=bool(src.get("local_only", False)),
        )
    source_aliases = {
        _norm_name(alias): key
        for key, extra in (raw.get("source_aliases") or {}).items()
        for alias in extra
    }
    return Catalog(sources=sources, aliases=aliases, source_aliases=source_aliases)


@cache
def load_catalog() -> Catalog:
    text = resources.files("footdata").joinpath("catalog.yaml").read_text(encoding="utf-8")
    return _parse(yaml.safe_load(text))
