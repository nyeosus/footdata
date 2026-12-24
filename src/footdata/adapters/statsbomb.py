"""StatsBomb open data (https://github.com/statsbomb/open-data)."""

from __future__ import annotations

import json
import warnings
from typing import Any

import pandas as pd
from kloppy import statsbomb
from kloppy.domain import EventDataset

from footdata.adapters import _kloppy
from footdata.adapters.base import Adapter, ShotDetails, lineups_frame, matches_frame
from footdata.catalog import SeasonEntry
from footdata.ids import make_id


class StatsBombAdapter(Adapter):
    key = "statsbomb"
    # v2: mirrored 360 frames are re-aligned to their event (see _kloppy.align_to_event)
    # v3: lineups
    version = 3

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        cid, sid = entry.ids["competition_id"], entry.ids["season_id"]
        path = self.fetch(f"data/matches/{cid}/{sid}.json")
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, m["match_id"]),
                "date": m["match_date"],
                "home_team": m["home_team"]["home_team_name"],
                "away_team": m["away_team"]["away_team_name"],
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, m["home_team"]["home_team_id"]),
                "away_team_id": make_id(self.key, m["away_team"]["away_team_id"]),
                # StatsBomb's score includes extra time and excludes the shootout; the
                # shootout itself isn't in the match file (count period-5 goals in events).
                "home_score": m.get("home_score"),
                "away_score": m.get("away_score"),
            }
            for m in raw
        ]
        return matches_frame(rows)

    def shot_details(self, extra: dict[str, Any]) -> ShotDetails:
        shot = extra.get("shot") or {}
        situation = _SB_SHOT_TYPE.get(_name(shot.get("type"))) or _SB_PATTERN.get(
            _name(extra.get("play_pattern")), "open_play"
        )
        return ShotDetails(
            xg=shot.get("statsbomb_xg"),
            body_part=_SB_BODY.get(_name(shot.get("body_part"))),
            situation=situation if shot else None,
        )

    def _dataset(self, match_id: str, with_360: bool) -> EventDataset:
        events = self.fetch(f"data/events/{match_id}.json")
        lineups = self.fetch(f"data/lineups/{match_id}.json")
        three_sixty = self.fetch_optional(f"data/three-sixty/{match_id}.json") if with_360 else None
        with warnings.catch_warnings():
            # kloppy's licence reminder; footdata surfaces the licence in df.attrs instead
            warnings.simplefilter("ignore", UserWarning)
            dataset = statsbomb.load(
                event_data=str(events),
                lineup_data=str(lineups),
                three_sixty_data=str(three_sixty) if three_sixty else None,
            )
        return _kloppy.to_canonical(dataset)

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        return _kloppy.events_frame(self._dataset(match_id, with_360=False), self.key, match_id)

    def load_freeze_frames(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        return _kloppy.freeze_frames_frame(
            self._dataset(match_id, with_360=True), self.key, match_id
        )

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        match = self.list_matches(entry).set_index("match_id").loc[make_id(self.key, match_id)]
        sides = {match["home_team_id"]: "home", match["away_team_id"]: "away"}
        teams = json.loads(self.fetch(f"data/lineups/{match_id}.json").read_text(encoding="utf-8"))
        rows: list[dict[str, object]] = []
        for team in teams:
            team_id = make_id(self.key, team["team_id"])
            for p in team["lineup"]:
                positions = p.get("positions") or []
                first = positions[0] if positions else {}
                position = first.get("position")
                rows.append(
                    {
                        "match_id": make_id(self.key, match_id),
                        "team_id": team_id,
                        "team_name": team["team_name"],
                        "side": sides.get(team_id),
                        "player_id": make_id(self.key, p["player_id"]),
                        "player_name": p["player_name"],
                        "jersey_no": p.get("jersey_number"),
                        "is_starter": first.get("start_reason") == "Starting XI",
                        "position": position,
                        "position_group": statsbomb_group(position),
                    }
                )
        return lineups_frame(rows, self.key)


_SB_BODY = {"Right Foot": "right_foot", "Left Foot": "left_foot", "Head": "head", "Other": "other"}
_SB_SHOT_TYPE = {"Penalty": "penalty", "Free Kick": "free_kick", "Corner": "corner"}
# Shots in open play after a set piece (Understat's FromCorner / SetPiece).
_SB_PATTERN = {"From Corner": "corner", "From Free Kick": "set_piece", "From Throw In": "set_piece"}


def _name(obj: Any) -> str:
    return str(obj.get("name")) if isinstance(obj, dict) else ""


def statsbomb_group(position: str | None) -> str | None:
    """StatsBomb position label -> GK / DEF / MID / FWD."""
    if not position:
        return None
    if position == "Goalkeeper":
        return "GK"
    if "Back" in position:  # incl. Wing Back
        return "DEF"
    if "Midfield" in position:
        return "MID"
    if "Wing" in position or "Forward" in position or "Striker" in position:
        return "FWD"
    return None
