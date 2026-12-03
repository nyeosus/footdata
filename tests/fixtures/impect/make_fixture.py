"""Generate the synthetic Impect fixture (no Impect data: its terms forbid redistribution).

Written by hand in the layout of Impect's open data (field names only), reproducing the
match facts the tests rely on: match 122838 in iteration 743, SV Werder Bremen (home)
0-4 FC Bayern München on 2023-08-18, shots Werder 6 / Bayern 24 with Bayern's four
goals, both periods. Every id, player, position, coordinate and timestamp is invented.

Run: python tests/fixtures/impect/make_fixture.py
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent / "data"
ITERATION, MATCH = 743, 122838
HOME = {"id": 9101, "name": "SV Werder Bremen", "shots": 6, "goals": 0}
AWAY = {"id": 9102, "name": "FC Bayern München", "shots": 24, "goals": 4}
POSITIONS = [  # (position, side) for the 11 starters, 4-4-2
    ("GOALKEEPER", "CENTER"),
    ("RIGHT_WINGBACK_DEFENDER", "RIGHT"),
    ("CENTRAL_DEFENDER", "RIGHT"),
    ("CENTRAL_DEFENDER", "LEFT"),
    ("LEFT_WINGBACK_DEFENDER", "LEFT"),
    ("RIGHT_WINGER", "RIGHT"),
    ("CENTRAL_MIDFIELD", "RIGHT"),
    ("CENTRAL_MIDFIELD", "LEFT"),
    ("LEFT_WINGER", "LEFT"),
    ("CENTER_FORWARD", "RIGHT"),
    ("CENTER_FORWARD", "LEFT"),
]
N_SUBS = 5
KICKOFF = "2023-08-18T18:30:00Z"


def player_ids(team: dict[str, object]) -> list[int]:
    base = (int(str(team["id"])) - 9100) * 100
    return [base + n for n in range(1, len(POSITIONS) + N_SUBS + 1)]


def squads() -> list[dict[str, object]]:
    return [
        {
            "id": t["id"],
            "name": t["name"],
            "countryId": 1,
            "type": "CLUB",
            "gender": "MALE",
            "imageUrl": None,
            "idMappings": [],
            "access": True,
        }
        for t in (HOME, AWAY)
    ]


def players() -> list[dict[str, object]]:
    rows = []
    for team in (HOME, AWAY):
        for n, pid in enumerate(player_ids(team), 1):
            rows.append(
                {
                    "id": pid,
                    "firstname": "Player",
                    "lastname": f"{n}",
                    "commonname": f"{team['name']} #{n}",
                    "birthdate": None,
                    "birthplace": None,
                    "leg": "RIGHT",
                    "countryIds": [1],
                    "gender": "MALE",
                    "currentSquadId": team["id"],
                    "idMappings": [],
                }
            )
    return rows


def matches() -> list[dict[str, object]]:
    return [
        {
            "iterationId": ITERATION,
            "id": MATCH,
            "homeSquadId": HOME["id"],
            "awaySquadId": AWAY["id"],
            "scheduledDate": KICKOFF,
            "lastCalculationDate": KICKOFF,
            "matchDay": {"index": 0, "name": "1. Spieltag"},
            "available": True,
            "idMappings": [],
        }
    ]


def lineup_side(team: dict[str, object]) -> dict[str, object]:
    ids = player_ids(team)
    return {
        "id": team["id"],
        "players": [{"id": pid, "shirtNumber": n} for n, pid in enumerate(ids, 1)],
        "startingPositions": [
            {"playerId": pid, "position": pos, "positionSide": side}
            for pid, (pos, side) in zip(ids, POSITIONS, strict=False)
        ],
        "substitutions": [],
        "startingFormation": "4-4-2",
        "formations": [{"gameTime": "00:00.0000", "gameTimeInSec": 0.0, "formation": "4-4-2"}],
        "coachId": None,
    }


def lineups() -> dict[str, object]:
    return {
        "id": MATCH,
        "dateTime": KICKOFF,
        "lastCalculationDate": KICKOFF,
        "iterationId": ITERATION,
        "squadHome": lineup_side(HOME),
        "squadAway": lineup_side(AWAY),
    }


def _clock(seconds: float) -> dict[str, object]:
    return {"gameTime": f"{int(seconds // 60):02d}:{seconds % 60:07.4f}", "gameTimeInSec": seconds}


def _event(
    index: int,
    period: int,
    t: float,
    team: dict[str, object],
    slot: int,
    action_type: str,
    action: str,
    start: tuple[float, float],
    end: tuple[float, float] | None = None,
    result: str | None = None,
    shot: bool = False,
) -> dict[str, object]:
    pos, side = POSITIONS[slot]

    def point(xy: tuple[float, float] | None) -> dict[str, object] | None:
        if xy is None:
            return None
        c = {"x": xy[0], "y": xy[1]}
        return {
            "coordinates": c,
            "adjCoordinates": c,
            "packingZone": None,
            "pitchPosition": "ATTACKING_THIRD",
            "lane": "CENTER",
        }

    opponent = AWAY if team is HOME else HOME
    return {
        "index": index,
        "id": 1_000_000 + index,
        "gameTime": _clock(t),
        "squadId": team["id"],
        "player": {"id": player_ids(team)[slot], "position": pos, "positionSide": side},
        "pressure": 0.0,
        "actionType": action_type,
        "start": point(start),
        "end": point(end),
        "action": action,
        "phase": "IN_POSSESSION",
        "duel": None,
        "shot": {"distance": 15.0, "angle": 30.0, "targetPoint": {"y": 0.5, "z": 1.0}}
        if shot
        else None,
        "pass": {"distance": 10.0, "angle": 0.0, "receiver": None}
        if action_type in ("PASS", "KICK_OFF")
        else None,
        "currentAttackingSquadId": team["id"],
        "bodyPart": "FOOT",
        "bodyPartExtended": "FOOT",
        "previousPassHeight": None,
        "duration": 0.5,
        "opponents": 11,
        "pxT": {"team": 0.0, "opponent": 0.0},
        "distanceToGoal": 15.0,
        "result": result,
        "periodId": period,
        "pressingPlayerId": None,
        "fouledPlayerId": None,
        "distanceToOpponent": "MEDIUM",
        "formation": {"team": "4-4-2", "opponent": "4-4-2"},
        "setPiece": None,
        "sequenceIndex": index,
        "inferredSetPiece": False,
        "_opponent": opponent["id"],
    }


def events() -> list[dict[str, object]]:
    """Per period: kick-off, a pass, then that period's shots (half of each team's),
    a goal event after each scoring shot, and the final whistle."""
    rows: list[dict[str, object]] = []

    def add(**kw: object) -> None:
        e = _event(len(rows), **kw)  # type: ignore[arg-type]
        e.pop("_opponent")
        rows.append(e)

    for period in (1, 2):
        t = 0.0
        add(
            period=period,
            t=t,
            team=HOME if period == 1 else AWAY,
            slot=9,
            action_type="KICK_OFF",
            action="KICKOFF_WHISTLE",
            start=(0.0, 0.0),
            end=(-10.0, 0.0),
            result="SUCCESS",
        )
        shots = [(HOME, HOME["shots"] // 2), (AWAY, AWAY["shots"] // 2)]
        goals_left = {AWAY["id"]: AWAY["goals"] // 2, HOME["id"]: HOME["goals"] // 2}
        for team, n in shots:
            for k in range(n):
                t += 60.0
                slot = 9 + k % 2
                add(
                    period=period,
                    t=t - 3,
                    team=team,
                    slot=6,
                    action_type="PASS",
                    action="LOW_PASS",
                    start=(20.0, 5.0),
                    end=(35.0, 2.0),
                    result="SUCCESS",
                )
                scores = goals_left[int(str(team["id"]))] > 0 and k % 3 == 0
                add(
                    period=period,
                    t=t,
                    team=team,
                    slot=slot,
                    action_type="SHOT",
                    action="MID_RANGE_SHOT",
                    start=(36.0, (k % 5) - 2.0),
                    end=(150.0, 0.0),
                    result="SUCCESS" if scores else "FAIL",
                    shot=True,
                )
                if scores:
                    goals_left[int(str(team["id"]))] -= 1
                    add(
                        period=period,
                        t=t + 1,
                        team=team,
                        slot=slot,
                        action_type="GOAL",
                        action="GOAL",
                        start=(52.5, 0.0),
                    )
        add(
            period=period,
            t=t + 30,
            team=AWAY,
            slot=0,
            action_type="FINAL_WHISTLE",
            action="FINAL_WHISTLE",
            start=(0.0, 0.0),
        )
    return rows


def main() -> None:
    files = {
        f"squads/squads_{ITERATION}.json": squads(),
        f"players/players_{ITERATION}.json": players(),
        f"matches/matches_{ITERATION}.json": matches(),
        f"lineups/lineups_{MATCH}.json": lineups(),
        f"events/events_{MATCH}.json": events(),
    }
    for name, content in files.items():
        path = HERE / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
