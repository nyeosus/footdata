"""Generate the synthetic PFF FC fixture (no real PFF data: terms unknown).

Invented game 99001, "Home FC" v "Away FC", in the post-Feb-2025 per-game layout:
``Metadata/99001.json``, ``Rosters/99001.json``, ``Tracking Data/99001.jsonl.bz2``.
Two periods of 30 frames at 29.97 fps (pitch-centred metres, like PFF), plus a
pre-match line with ``period: null`` that footdata must skip. Kick-off game events set
the ball state and owner at the start of each period.

Run: python tests/fixtures/pff/make_fixture.py
"""

from __future__ import annotations

import bz2
import json
from pathlib import Path

HERE = Path(__file__).parent
GAME = 99001
HOME, AWAY = ("901", "Home FC"), ("902", "Away FC")
HOME_NUMBERS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
AWAY_NUMBERS = [1, 3, 4, 5, 6, 8, 10, 14, 17, 19, 23]


def roster() -> list[dict[str, object]]:
    rows = []
    for (tid, tname), numbers, offset in ((HOME, HOME_NUMBERS, 1000), (AWAY, AWAY_NUMBERS, 2000)):
        for n in numbers:
            rows.append(
                {
                    "player": {"id": str(offset + n), "nickname": f"{tname} #{n}"},
                    "positionGroupType": "GK" if n == 1 else "CM",
                    "shirtNumber": str(n),
                    "started": True,
                    "team": {"id": tid, "name": tname},
                }
            )
    return rows


def metadata() -> list[dict[str, object]]:
    return [
        {
            "id": str(GAME),
            "date": "2022-12-10T15:00:00",
            "fps": 29.97,
            "week": 1,
            "season": "2022",
            "competition": {"id": "1", "name": "Synthetic Cup"},
            "homeTeam": {"id": HOME[0], "name": HOME[1], "shortName": "HOM"},
            "awayTeam": {"id": AWAY[0], "name": AWAY[1], "shortName": "AWA"},
            "homeTeamStartLeft": True,
            "homeTeamStartLeftExtraTime": True,
            "stadium": {
                "id": "1",
                "name": "Test Ground",
                "pitches": [{"length": 105.0, "width": 68.0}],
            },
        }
    ]


def _on_pitch(numbers: list[int], offset: int) -> list[dict[str, object]]:
    return [
        {"jerseyNum": n, "playerId": offset + n, "positionGroupType": "GK" if n == 1 else "CM"}
        for n in numbers
    ]


def event_data() -> list[dict[str, object]]:
    """Events in the post-2025 Event Data layout: two kick-offs (enough to derive the
    metadata), then one event per player naming them, with both line-ups on the pitch
    (enough to derive the roster)."""
    meta = metadata()[0]
    stadium = {
        "stadiumId": 1,
        "stadiumName": "Test Ground",
        "pitchLength": 105.0,
        "pitchWidth": 68.0,
        "homeTeamStartLeft": meta["homeTeamStartLeft"],
        "teamAttackingDirection": "R",
    }
    lineups = {
        "homePlayers": _on_pitch(HOME_NUMBERS, 1000),
        "awayPlayers": _on_pitch(AWAY_NUMBERS, 2000),
    }
    kickoffs: list[dict[str, object]] = [
        {
            "gameId": GAME,
            "stadiumMetadata": stadium,
            "gameEvents": {
                "gameEventType": "FIRSTKICKOFF",
                "period": 1,
                "teamId": int(team[0]),
                "teamName": team[1],
                "homeTeam": is_home,
            },
        }
        for team, is_home in ((HOME, True), (AWAY, False))
    ]
    touches: list[dict[str, object]] = [
        {
            "gameId": GAME,
            "gameEvents": {
                "gameEventType": "OTB",
                "period": 1,
                "teamId": int(team[0]),
                "teamName": team[1],
                "homeTeam": team == HOME,
                "playerId": offset + n,
                "playerName": f"{team[1]} #{n}",
            },
            **lineups,
        }
        for team, numbers, offset in ((HOME, HOME_NUMBERS, 1000), (AWAY, AWAY_NUMBERS, 2000))
        for n in numbers
    ]
    return kickoffs + touches


def frame(period: int, i: int, frame_num: int) -> dict[str, object]:
    t = i / 29.97
    home = [
        {"jerseyNum": str(n), "x": -30.0 + 3 * k + 0.1 * i, "y": -25.0 + 5 * k}
        for k, n in enumerate(HOME_NUMBERS)
    ]
    away = [
        {"jerseyNum": str(n), "x": 30.0 - 3 * k, "y": 25.0 - 5 * k}
        for k, n in enumerate(AWAY_NUMBERS)
    ]
    event = None
    if i == 0:
        event = {
            "game_event_type": "FIRSTKICKOFF" if period == 1 else "SECONDKICKOFF",
            "home_ball": period == 1,
        }
    return {
        "frameNum": frame_num,
        "period": period,
        "periodElapsedTime": round(t, 3),
        "periodGameClockTime": round(t + (2700 if period == 2 else 0), 3),
        "homePlayersSmoothed": home,
        "awayPlayersSmoothed": away,
        "ballsSmoothed": {"x": 0.1 * i, "y": 0.0, "z": 0.2},
        "game_event": event,
        "possession_event": None,
    }


def main() -> None:
    for sub in ("Metadata", "Rosters", "Tracking Data", "Event Data"):
        (HERE / sub).mkdir(exist_ok=True)
    (HERE / "Event Data" / f"{GAME}.json").write_text(json.dumps(event_data(), indent=1))
    (HERE / "Metadata" / f"{GAME}.json").write_text(json.dumps(metadata(), indent=1))
    (HERE / "Rosters" / f"{GAME}.json").write_text(json.dumps(roster(), indent=1))
    lines = [json.dumps({"frameNum": 1, "period": None, "periodElapsedTime": None})]
    frame_num = 100
    for period in (1, 2):
        for i in range(30):
            lines.append(json.dumps(frame(period, i, frame_num)))
            frame_num += 1
        frame_num += 1000
    with bz2.open(HERE / "Tracking Data" / f"{GAME}.jsonl.bz2", "wt") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
