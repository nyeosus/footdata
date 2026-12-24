"""IDSSE: DFL/Sportec integrated event + tracking dataset (Bassek et al., 2025).

Seven 2022/23 matches (2 Bundesliga, 5 2. Bundesliga) on Hugging Face
(``pysport/idsse-data``), the same files ``kloppy.sportec.load_open_*`` uses.
Tracking is a 372 MB XML per match at 25 fps.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from typing import Any

import pandas as pd
from kloppy import sportec

from footdata.adapters import _kloppy
from footdata.adapters.base import Adapter, ShotDetails, lineups_frame, matches_frame
from footdata.catalog import SeasonEntry
from footdata.ids import make_id

_FILES = {
    "meta": "DFL_02_01_matchinformation_{competition}_DFL-MAT-{match_id}.xml",
    "events": "DFL_03_02_events_raw_{competition}_DFL-MAT-{match_id}.xml",
    "tracking": "DFL_04_03_positions_raw_observed_{competition}_DFL-MAT-{match_id}.xml",
}


_IDSSE_BODY = {"rightLeg": "right_foot", "leftLeg": "left_foot", "head": "head"}


def _idsse_situation(extra: dict[str, Any]) -> str:
    build_up = str(extra.get("BuildUp") or "")
    if build_up == "penaltyKick":
        return "penalty"
    if build_up == "cornerKick":
        return "corner"
    if "freekick" in build_up.lower():
        return "free_kick" if "direct" in build_up.lower() else "set_piece"
    if build_up == "throwIn" or extra.get("AfterFreeKick") == "true":
        return "set_piece"
    return "open_play"


class IdsseAdapter(Adapter):
    key = "idsse"
    version = 2  # v2: lineups

    def shot_details(self, extra: dict[str, Any]) -> ShotDetails:
        """DFL ships its own xG; body part from TypeOfShot, situation from BuildUp."""
        body = extra.get("TypeOfShot")
        return ShotDetails(
            xg=extra.get("xG"),  # a string in the XML; derive_shots makes it numeric
            body_part=_IDSSE_BODY.get(str(body), "other" if body else None),
            situation=_idsse_situation(extra),
        )

    def _file(self, entry: SeasonEntry, match_id: str, kind: str) -> str:
        name = _FILES[kind].format(competition=entry.ids["dfl_competition"], match_id=match_id)
        return str(self.fetch(name))

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, f["id"]),
                "date": f["date"],
                "home_team": f["home"],
                "away_team": f["away"],
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, f["home_id"]),
                "away_team_id": make_id(self.key, f["away_id"]),
                "home_score": f.get("home_score"),
                "away_score": f.get("away_score"),
            }
            for f in entry.ids["fixtures"]
        ]
        return matches_frame(rows)

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        dataset = sportec.load_event(
            event_data=self._file(entry, match_id, "events"),
            meta_data=self._file(entry, match_id, "meta"),
        )
        return _kloppy.events_frame(_kloppy.to_canonical(dataset), self.key, match_id)

    def load_tracking(self, entry: SeasonEntry, match_id: str) -> Iterator[pd.DataFrame]:
        dataset = sportec.load_tracking(
            meta_data=self._file(entry, match_id, "meta"),
            raw_data=self._file(entry, match_id, "tracking"),
        )
        yield from _kloppy.tracking_chunks(
            _kloppy.to_canonical_tracking(dataset), self.key, match_id
        )

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Matchday squads from the DFL match-information XML."""
        root = ET.parse(self._file(entry, match_id, "meta")).getroot()
        rows: list[dict[str, object]] = []
        for team in root.iter("Team"):
            side = {"home": "home", "guest": "away"}.get(team.get("Role", ""))
            for p in team.iter("Player"):
                position = p.get("PlayingPosition")
                number = p.get("ShirtNumber")
                rows.append(
                    {
                        "match_id": make_id(self.key, match_id),
                        "team_id": make_id(self.key, team.get("TeamId")),
                        "team_name": team.get("TeamName"),
                        "side": side,
                        "player_id": make_id(self.key, p.get("PersonId")),
                        "player_name": f"{p.get('FirstName', '')} {p.get('LastName', '')}".strip(),
                        "jersey_no": int(number) if number else None,
                        "is_starter": p.get("Starting") == "true",
                        "position": position,
                        "position_group": dfl_group(position),
                    }
                )
        return lineups_frame(rows, self.key)


def dfl_group(position: str | None) -> str | None:
    """DFL position code (TW, IVL, RV, DML, ZO, STZ, ...) -> GK / DEF / MID / FWD."""
    if not position:
        return None
    if position == "TW":
        return "GK"
    if position.startswith("IV") or position in ("LV", "RV"):
        return "DEF"
    if position.startswith("ST"):
        return "FWD"
    if position.startswith(("D", "Z", "O", "LM", "RM")):
        return "MID"
    return None
