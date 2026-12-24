"""Wyscout public dataset (Pappalardo et al., 2019).

Per-match files come from koenvo/wyscout-soccer-match-event-dataset (``processed-v2``),
the same files ``kloppy.wyscout.load_open_data`` uses. Match lists come from the
original Figshare ``matches_*.json`` files, shipped in that repo as ``raw_data/matches.zip``.
"""

from __future__ import annotations

import json
import re
import zipfile
from typing import Any

import pandas as pd
from kloppy import wyscout

from footdata.adapters import _kloppy
from footdata.adapters.base import Adapter, ShotDetails, lineups_frame, matches_frame
from footdata.catalog import SeasonEntry
from footdata.errors import FootdataError, NotAvailableError
from footdata.ids import make_id

_ESCAPED = re.compile(r"\\u[0-9a-fA-F]{4}")
_WY_GROUPS = {"GK": "GK", "DF": "DEF", "MD": "MID", "FW": "FWD"}
# Wyscout tags: 401 left foot, 402 right foot, 403 head/body.
_WY_BODY = {401: "left_foot", 402: "right_foot", 403: "head"}
_WY_SITUATION = {"Penalty": "penalty", "Free kick shot": "free_kick"}


def unescape(text: Any) -> Any:
    """Decode the literal ``\\u00e9`` sequences found in names in this dataset."""
    if not isinstance(text, str) or "\\u" not in text:
        return text
    return _ESCAPED.sub(lambda m: chr(int(m.group()[2:], 16)), text)


def match_scores(match: dict[str, Any]) -> dict[str, int | None]:
    """Final and shootout scores from a Wyscout match record.

    ``score`` is the 90-minute score; after extra time the final score is ``scoreET``
    (e.g. Croatia-England 2018: score 1-1, scoreET 2-1). ``scoreP`` is the shootout.
    """
    duration = match.get("duration", "Regular")
    out: dict[str, int | None] = {}
    for team in match["teamsData"].values():
        side = team["side"]
        final = team["scoreET"] if duration in ("ExtraTime", "Penalties") else team["score"]
        out[f"{side}_score"] = int(final)
        out[f"{side}_penalties"] = int(team["scoreP"]) if duration == "Penalties" else None
    return out


class WyscoutAdapter(Adapter):
    key = "wyscout"
    version = 2  # v2: lineups

    def _team_names(self) -> dict[int, str]:
        path = self.fetch("raw_data/teams.json")
        teams = json.loads(path.read_text(encoding="utf-8"))
        return {int(t["wyId"]): unescape(t["name"]) for t in teams}

    def _match_records(self, entry: SeasonEntry) -> list[dict[str, Any]]:
        member = entry.ids["matches_file"]
        with zipfile.ZipFile(self.fetch("raw_data/matches.zip")) as zf:
            try:
                return list(json.loads(zf.read(member).decode("utf-8")))
            except KeyError:
                raise FootdataError(f"wyscout: {member} missing from matches.zip") from None

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        raw = self._match_records(entry)
        names = self._team_names()
        rows: list[dict[str, object]] = []
        for m in raw:
            sides = {t["side"]: int(t["teamId"]) for t in m["teamsData"].values()}
            rows.append(
                {
                    "match_id": make_id(self.key, m["wyId"]),
                    "date": m["dateutc"],
                    "home_team": names.get(sides["home"], str(sides["home"])),
                    "away_team": names.get(sides["away"], str(sides["away"])),
                    "competition": entry.competition,
                    "season": entry.season,
                    "home_team_id": make_id(self.key, sides["home"]),
                    "away_team_id": make_id(self.key, sides["away"]),
                    **match_scores(m),
                }
            )
        return matches_frame(rows)

    def shot_details(self, extra: dict[str, Any]) -> ShotDetails:
        """Body part from tags 401/402/403; penalties and direct free kicks by sub-event.

        A plain "Shot" may follow a set piece, which Wyscout doesn't flag: situation <NA>.
        """
        tags = {t.get("id") for t in extra.get("tags") or [] if isinstance(t, dict)}
        body = next((b for tag, b in _WY_BODY.items() if tag in tags), None)
        return ShotDetails(
            body_part=body, situation=_WY_SITUATION.get(str(extra.get("subEventName")))
        )

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        path = self.fetch(f"processed-v2/files/{match_id}.json")
        dataset = _kloppy.to_canonical(wyscout.load(event_data=str(path), data_version="V2"))
        df = _kloppy.events_frame(dataset, self.key, match_id)
        for col in ("team_name", "player_name"):
            df[col] = df[col].map(unescape, na_action="ignore").astype("string")
        return df

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Starters and bench from matches.zip; names/roles from the per-match file.

        Wyscout's lineup has no shirt numbers or match positions: ``jersey_no`` is <NA>
        and ``position`` is the player's general role (Goalkeeper/Defender/...).
        """
        record = next(
            (m for m in self._match_records(entry) if str(m["wyId"]) == str(match_id)), None
        )
        if record is None:
            raise NotAvailableError(f"wyscout: match {match_id} not in {entry.competition}")
        per_match = json.loads(
            self.fetch(f"processed-v2/files/{match_id}.json").read_text(encoding="utf-8")
        )
        people = {
            int(p["player"]["wyId"]): p["player"]
            for team in per_match.get("players", {}).values()
            for p in team
        }
        names = self._team_names()
        rows: list[dict[str, object]] = []
        for team in record["teamsData"].values():
            tid = int(team["teamId"])
            formation = team.get("formation") or {}
            for starter, group in ((True, "lineup"), (False, "bench")):
                for entry_ in formation.get(group) or []:
                    pid = int(entry_["playerId"])
                    person = people.get(pid, {})
                    full = " ".join(
                        str(unescape(person.get(k) or "")) for k in ("firstName", "lastName")
                    ).strip()
                    role = person.get("role") or {}
                    rows.append(
                        {
                            "match_id": make_id(self.key, match_id),
                            "team_id": make_id(self.key, tid),
                            "team_name": names.get(tid),
                            "side": team["side"],
                            "player_id": make_id(self.key, pid),
                            "player_name": full or None,
                            "jersey_no": None,
                            "is_starter": starter,
                            "position": role.get("name"),
                            "position_group": _WY_GROUPS.get(str(role.get("code2"))),
                        }
                    )
        return lineups_frame(rows, self.key)
