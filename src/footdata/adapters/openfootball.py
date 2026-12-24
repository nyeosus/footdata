"""openfootball: public-domain (CC0) fixtures and results as JSON.

- World Cups: ``worldcup.json/master/{year}/worldcup.json``. ``score`` holds ``ft``,
  ``ht``, ``et`` (cumulative after extra time) and ``p`` (shootout); a few matches carry a
  bare ``[home, away]`` list instead.
- Leagues: ``football.json/master/{2015-16}/{en.1}.json`` (calendar-year leagues:
  ``{2025}``), ``ft``/``ht`` only. The current season's file is updated daily upstream,
  so footdata refreshes it too. A few files list a match twice: the copy with a score wins.

openfootball has match lists only: ``fd.matches()`` works, ``fd.load()`` does not.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd

from footdata.adapters.base import Adapter, matches_frame
from footdata.catalog import SeasonEntry
from footdata.errors import NotAvailableError
from footdata.ids import make_id, slug


def final_score(score: Any) -> tuple[list[int] | None, list[int] | None]:
    """(final score incl. extra time, shootout) from an openfootball ``score``."""
    if isinstance(score, list):
        return (score if len(score) == 2 else None), None
    if not isinstance(score, dict):
        return None, None
    final = score.get("et") or score.get("ft")
    return final, score.get("p")


class OpenFootballAdapter(Adapter):
    key = "openfootball"
    version = 2

    def _path(self, entry: SeasonEntry) -> str:
        if entry.ids["repo"] == "worldcup":
            return f"worldcup.json/master/{entry.season}/{entry.ids['file']}"
        folder = entry.season.replace("/", "-")  # "2015/16" -> "2015-16"; "2025" stays
        return f"football.json/master/{folder}/{entry.ids['file']}"

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        path = self.fetch_season(self._path(entry), entry)
        raw = json.loads(path.read_text(encoding="utf-8"))
        prefix = entry.ids["file"].removesuffix(".json")
        rows: dict[str, dict[str, object]] = {}
        for m in raw.get("matches", []):
            final, pens = final_score(m.get("score"))
            home, away = str(m["team1"]), str(m["team2"])
            match_id = make_id(
                self.key, f"{prefix}-{m['date'].replace('-', '')}-{slug(home)}-{slug(away)}"
            )
            seen = rows.get(match_id)
            if seen is not None and seen["home_score"] is not None:
                continue  # listed twice: keep the copy with a score
            rows[match_id] = {
                "match_id": match_id,
                "date": m["date"],
                "home_team": home,
                "away_team": away,
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, slug(home)),
                "away_team_id": make_id(self.key, slug(away)),
                "home_score": final[0] if final else None,
                "away_score": final[1] if final else None,
                "home_penalties": pens[0] if pens else None,
                "away_penalties": pens[1] if pens else None,
            }
        return matches_frame(list(rows.values()))

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:  # pragma: no cover
        raise NotAvailableError("openfootball offers match lists only: use fd.matches()")
