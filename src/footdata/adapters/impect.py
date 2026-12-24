"""Impect open data (https://github.com/ImpectAPI/open-data)."""

from __future__ import annotations

import json
import warnings
from typing import Any

import pandas as pd
from kloppy import impect

from footdata.adapters import _kloppy
from footdata.adapters.base import Adapter, ShotDetails, lineups_frame, matches_frame
from footdata.catalog import SeasonEntry
from footdata.ids import make_id

_IMPECT_BODY = {
    "FOOT_RIGHT": "right_foot",
    "FOOT_LEFT": "left_foot",
    "HEAD": "head",
    "BODY": "other",
}


class ImpectAdapter(Adapter):
    key = "impect"
    version = 2  # v2: lineups

    def shot_details(self, extra: dict[str, Any]) -> ShotDetails:
        """No xG in Impect's open data. A shot inside a set-piece phase is ``set_piece``."""
        action = str(extra.get("action") or "")
        if "PENALTY" in action:
            situation = "penalty"
        elif action == "DIRECT_FREE_KICK":
            situation = "free_kick"
        elif extra.get("setPiece"):
            situation = "set_piece"
        else:
            situation = "open_play"
        return ShotDetails(
            body_part=_IMPECT_BODY.get(str(extra.get("bodyPart"))), situation=situation
        )

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        iteration = entry.ids["iteration_id"]
        matches = json.loads(
            self.fetch(f"data/matches/matches_{iteration}.json").read_text(encoding="utf-8")
        )
        squads = json.loads(
            self.fetch(f"data/squads/squads_{iteration}.json").read_text(encoding="utf-8")
        )
        names = {int(s["id"]): s["name"] for s in squads}
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, m["id"]),
                "date": m["scheduledDate"],
                "home_team": names.get(int(m["homeSquadId"]), str(m["homeSquadId"])),
                "away_team": names.get(int(m["awaySquadId"]), str(m["awaySquadId"])),
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, m["homeSquadId"]),
                "away_team_id": make_id(self.key, m["awaySquadId"]),
                # Impect's match list has no score
            }
            for m in matches
            if m.get("available", True)
        ]
        return matches_frame(rows)

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        iteration = entry.ids["iteration_id"]
        events = self.fetch(f"data/events/events_{match_id}.json")
        lineups = self.fetch(f"data/lineups/lineups_{match_id}.json")
        squads = self.fetch(f"data/squads/squads_{iteration}.json")
        players = self.fetch(f"data/players/players_{iteration}.json")
        with warnings.catch_warnings():
            # kloppy's licence reminder; footdata surfaces the licence in df.attrs instead
            warnings.simplefilter("ignore", UserWarning)
            dataset = impect.load(
                event_data=str(events),
                lineup_data=str(lineups),
                squads_data=str(squads),
                players_data=str(players),
            )
        return _kloppy.events_frame(_kloppy.to_canonical(dataset), self.key, match_id)

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        iteration = entry.ids["iteration_id"]
        lineup = json.loads(
            self.fetch(f"data/lineups/lineups_{match_id}.json").read_text(encoding="utf-8")
        )
        squads = json.loads(
            self.fetch(f"data/squads/squads_{iteration}.json").read_text(encoding="utf-8")
        )
        people = json.loads(
            self.fetch(f"data/players/players_{iteration}.json").read_text(encoding="utf-8")
        )
        squad_names = {int(s["id"]): s["name"] for s in squads}
        player_names = {int(p["id"]): p.get("commonname") for p in people}
        rows: list[dict[str, object]] = []
        for key, side in (("squadHome", "home"), ("squadAway", "away")):
            squad = lineup[key]
            starting = {
                int(s["playerId"]): s["position"] for s in squad.get("startingPositions", [])
            }
            for p in squad.get("players", []):
                pid = int(p["id"])
                position = starting.get(pid)
                rows.append(
                    {
                        "match_id": make_id(self.key, match_id),
                        "team_id": make_id(self.key, squad["id"]),
                        "team_name": squad_names.get(int(squad["id"])),
                        "side": side,
                        "player_id": make_id(self.key, pid),
                        "player_name": player_names.get(pid),
                        "jersey_no": p.get("shirtNumber"),
                        "is_starter": pid in starting,
                        "position": position,
                        "position_group": impect_group(position),
                    }
                )
        return lineups_frame(rows, self.key)


def impect_group(position: str | None) -> str | None:
    """Impect position (e.g. CENTRAL_DEFENDER) -> GK / DEF / MID / FWD."""
    if not position:
        return None
    if "GOALKEEPER" in position:
        return "GK"
    if "DEFENDER" in position or "WINGBACK" in position:
        return "DEF"
    if "MIDFIELD" in position:
        return "MID"
    if "WINGER" in position or "FORWARD" in position or "STRIKER" in position:
        return "FWD"
    return None
