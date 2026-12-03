"""Read ``catalog.yaml`` and answer "what can I load?".

Resolves the competition and season names users type (aliases, season formats) to the
catalog's canonical entries.
"""

from __future__ import annotations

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

    def source(self, key: str) -> SourceInfo:
        try:
            return self.sources[key.lower()]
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

    def to_frame(self) -> pd.DataFrame:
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
            for info in self.sources.values()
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


def _norm_name(name: str) -> str:
    return " ".join(name.lower().replace("’", "'").split())


def _suggest(name: str, options: list[str]) -> str:
    close = difflib.get_close_matches(name, options, n=3, cutoff=0.5)
    return f" (did you mean {', '.join(repr(c) for c in close)}?)" if close else ""


def _parse(raw: dict[str, Any]) -> Catalog:
    aliases: dict[str, str] = {}
    for canonical, extra in (raw.get("aliases") or {}).items():
        aliases[_norm_name(canonical)] = canonical
        for alias in extra:
            aliases[_norm_name(alias)] = canonical
    sources: dict[str, SourceInfo] = {}
    for key, src in raw["sources"].items():
        entries = []
        for s in src["seasons"]:
            ids = {
                k: v
                for k, v in s.items()
                if k not in {"competition", "season", "kinds", "matches", "coverage"}
            }
            entries.append(
                SeasonEntry(
                    source=key,
                    competition=s["competition"],
                    season=normalise_season(s["season"]),
                    kinds=tuple(s["kinds"]),
                    matches=int(s["matches"]),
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
            kinds=tuple(src["kinds"]),
            seasons=tuple(entries),
            local_only=bool(src.get("local_only", False)),
        )
    return Catalog(sources=sources, aliases=aliases)


@cache
def load_catalog() -> Catalog:
    text = resources.files("footdata").joinpath("catalog.yaml").read_text(encoding="utf-8")
    return _parse(yaml.safe_load(text))
