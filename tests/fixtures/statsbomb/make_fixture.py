"""Generate the synthetic StatsBomb fixture (no StatsBomb data: its user agreement,
§1.2.1 and §7, forbids editing or redistributing the data).

Written by hand in the layout of StatsBomb's open data (field names only), reproducing
the match facts the tests rely on:

- World Cup 2018 (competition 43, season 3): match 7525, Russia 5-0 Saudi Arabia on
  2018-06-14; shots Russia 14 (5 goals) / Saudi Arabia 6, all in the attacking half;
  no 360 data.
- World Cup 2022 (season 106): match 3869685, Argentina v France on 2022-12-18, with
  360 freeze frames (exactly one actor each).

Every id, player, coordinate and timestamp is invented.

Run: python tests/fixtures/statsbomb/make_fixture.py
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

HERE = Path(__file__).parent / "data"
NS = uuid.UUID("12345678-1234-5678-1234-567812345678")
COMPETITION = {
    "competition_id": 43,
    "country_name": "International",
    "competition_name": "FIFA World Cup",
}
POSITIONS = [  # (StatsBomb position id, name) for the 11 starters, 4-4-2
    (1, "Goalkeeper"),
    (2, "Right Back"),
    (3, "Right Center Back"),
    (5, "Left Center Back"),
    (6, "Left Back"),
    (12, "Right Midfield"),
    (13, "Right Center Midfield"),
    (15, "Left Center Midfield"),
    (16, "Left Midfield"),
    (22, "Right Center Forward"),
    (24, "Left Center Forward"),
]
N_SUBS = 3
# Off-target shots per match: kloppy derives a BALL_OUT after each (tests count them).
OFF_TARGET = {7525: 6, 3869685: 2}
TYPE = {"Starting XI": 35, "Half Start": 18, "Half End": 34, "Pass": 30, "Shot": 16}
OUTCOME = {"Goal": 97, "Saved": 100, "Off T": 98, "Blocked": 96}

MATCHES = [
    {
        "season_id": 3,
        "season_name": "2018",
        "match_id": 7525,
        "date": "2018-06-14",
        "home": {"id": 9201, "name": "Russia", "shots": 14, "goals": 5},
        "away": {"id": 9202, "name": "Saudi Arabia", "shots": 6, "goals": 0},
        "three_sixty": False,
    },
    {
        "season_id": 106,
        "season_name": "2022",
        "match_id": 3869685,
        "date": "2022-12-18",
        "home": {"id": 9203, "name": "Argentina", "shots": 5, "goals": 2},
        "away": {"id": 9204, "name": "France", "shots": 4, "goals": 1},
        "three_sixty": True,
    },
]


def player_ids(team: dict[str, object]) -> list[int]:
    base = (int(str(team["id"])) - 9200) * 100
    return [base + n for n in range(1, len(POSITIONS) + N_SUBS + 1)]


def player_name(team: dict[str, object], n: int) -> str:
    return f"{team['name']} #{n}"


def competitions() -> list[dict[str, object]]:
    return [
        {
            **{k: v for k, v in COMPETITION.items()},
            "season_id": m["season_id"],
            "competition_gender": "male",
            "competition_youth": False,
            "competition_international": True,
            "season_name": m["season_name"],
            "match_updated": "2024-01-01T00:00:00",
            "match_updated_360": "2024-01-01T00:00:00" if m["three_sixty"] else None,
            "match_available_360": "2024-01-01T00:00:00" if m["three_sixty"] else None,
            "match_available": "2024-01-01T00:00:00",
        }
        for m in MATCHES
    ]


def match_file(m: dict[str, object]) -> list[dict[str, object]]:
    home, away = m["home"], m["away"]
    assert isinstance(home, dict) and isinstance(away, dict)
    return [
        {
            "match_id": m["match_id"],
            "match_date": m["date"],
            "kick_off": "18:00:00.000",
            "competition": COMPETITION,
            "season": {"season_id": m["season_id"], "season_name": m["season_name"]},
            "home_team": {
                "home_team_id": home["id"],
                "home_team_name": home["name"],
                "home_team_gender": "male",
                "home_team_group": None,
                "country": {"id": 1, "name": home["name"]},
                "managers": [],
            },
            "away_team": {
                "away_team_id": away["id"],
                "away_team_name": away["name"],
                "away_team_gender": "male",
                "away_team_group": None,
                "country": {"id": 2, "name": away["name"]},
                "managers": [],
            },
            "home_score": home["goals"],
            "away_score": away["goals"],
            "match_status": "available",
            "match_status_360": "available" if m["three_sixty"] else "unscheduled",
            "last_updated": "2024-01-01T00:00:00",
            "last_updated_360": None,
            "metadata": {"data_version": "1.1.0"},
            "match_week": 1,
            "competition_stage": {"id": 1, "name": "Group Stage"},
            "stadium": {"id": 1, "name": "Test Stadium", "country": {"id": 1, "name": "Testland"}},
            "referee": {"id": 1, "name": "Test Referee", "country": {"id": 1, "name": "Testland"}},
        }
    ]


def lineups(m: dict[str, object]) -> list[dict[str, object]]:
    out = []
    for team in (m["home"], m["away"]):
        assert isinstance(team, dict)
        rows = []
        for n, pid in enumerate(player_ids(team), 1):
            starter = n <= len(POSITIONS)
            pos_id, pos = POSITIONS[n - 1] if starter else POSITIONS[6]
            rows.append(
                {
                    "player_id": pid,
                    "player_name": player_name(team, n),
                    "player_nickname": None,
                    "jersey_number": n,
                    "country": {"id": 1, "name": str(team["name"])},
                    "cards": [],
                    "positions": [
                        {
                            "position_id": pos_id,
                            "position": pos,
                            "from": "00:00" if starter else "70:00",
                            "to": None,
                            "from_period": 1 if starter else 2,
                            "to_period": None,
                            "start_reason": "Starting XI"
                            if starter
                            else "Substitution - On (Tactical)",
                            "end_reason": "Final Whistle",
                        }
                    ],
                }
            )
        out.append({"team_id": team["id"], "team_name": team["name"], "lineup": rows})
    return out


class Events:
    def __init__(self, m: dict[str, object]) -> None:
        self.m, self.rows, self.frames = m, [], []  # type: ignore[var-annotated]

    def add(
        self, period: int, t: float, team: dict[str, object], kind: str, **extra: object
    ) -> str:
        eid = str(uuid.uuid5(NS, f"{self.m['match_id']}-{len(self.rows)}"))
        row: dict[str, object] = {
            "id": eid,
            "index": len(self.rows) + 1,
            "period": period,
            "timestamp": f"00:{int(t // 60):02d}:{t % 60:06.3f}",
            "minute": int(t // 60) + (45 if period == 2 else 0),
            "second": int(t % 60),
            "type": {"id": TYPE[kind], "name": kind},
            "possession": len(self.rows) + 1,
            "possession_team": {"id": team["id"], "name": team["name"]},
            "play_pattern": {"id": 1, "name": "Regular Play"},
            "team": {"id": team["id"], "name": team["name"]},
            **extra,
        }
        self.rows.append(row)
        return eid

    def player(self, team: dict[str, object], slot: int) -> dict[str, object]:
        pid = player_ids(team)[slot]
        pos_id, pos = POSITIONS[slot]
        return {
            "player": {"id": pid, "name": player_name(team, slot + 1)},
            "position": {"id": pos_id, "name": pos},
        }

    def frame(self, eid: str, actor: tuple[float, float], attacking_home: bool) -> None:
        """360 frame: the actor at the event location, plus a few others."""
        x, y = actor
        others = [
            (x + 5, y - 6, True, False),
            (x + 8, y + 4, False, False),
            (118.0, 40.0, False, True),
        ]
        self.frames.append(
            {
                "event_uuid": eid,
                "visible_area": [60.0, 0.0, 120.0, 0.0, 120.0, 80.0, 60.0, 80.0, 60.0, 0.0],
                "freeze_frame": [
                    {"teammate": True, "actor": True, "keeper": False, "location": [x, y]}
                ]
                + [
                    {"teammate": tm, "actor": False, "keeper": gk, "location": [ox, oy]}
                    for ox, oy, tm, gk in others
                ],
            }
        )


def events(m: dict[str, object]) -> Events:
    home, away = m["home"], m["away"]
    assert isinstance(home, dict) and isinstance(away, dict)
    ev = Events(m)
    for team in (home, away):
        ev.add(
            1,
            0.0,
            team,
            "Starting XI",
            duration=0.0,
            tactics={
                "formation": 442,
                "lineup": [
                    {**ev.player(team, slot), "jersey_number": slot + 1}
                    for slot in range(len(POSITIONS))
                ],
            },
        )
    goals_left = {home["id"]: home["goals"], away["id"]: away["goals"]}
    off_target = OFF_TARGET[int(str(m["match_id"]))]
    for period in (1, 2):
        for team in (home, away):
            ev.add(period, 0.0, team, "Half Start")
        t = 0.0
        for team in (home, away):
            per_half = int(str(team["shots"])) // 2 + (
                int(str(team["shots"])) % 2 if period == 1 else 0
            )
            for k in range(per_half):
                t += 90.0
                loc = (100.0 + (k % 4) * 3, 30.0 + (k % 5) * 4)
                pass_id = ev.add(
                    period,
                    t - 2,
                    team,
                    "Pass",
                    **ev.player(team, 6),
                    location=[80.0, 40.0],
                    duration=1.0,
                    related_events=[],
                    **{
                        "pass": {
                            "recipient": ev.player(team, 9)["player"],
                            "length": 20.0,
                            "angle": 0.0,
                            "height": {"id": 1, "name": "Ground Pass"},
                            "end_location": list(loc),
                            "type": {"id": 66, "name": "Recovery"},
                            "body_part": {"id": 40, "name": "Right Foot"},
                        }
                    },
                )
                scores = goals_left[team["id"]] > 0 and k % 2 == 0
                if scores:
                    goals_left[team["id"]] -= 1
                    outcome = "Goal"
                elif off_target > 0:
                    off_target -= 1
                    outcome = "Off T"
                else:
                    outcome = "Saved"
                shot_id = ev.add(
                    period,
                    t,
                    team,
                    "Shot",
                    **ev.player(team, 9 + k % 2),
                    location=list(loc),
                    duration=0.5,
                    related_events=[],
                    shot={
                        "statsbomb_xg": 0.1,
                        "end_location": [120.0, 40.0, 1.0],
                        "key_pass_id": pass_id,
                        "outcome": {"id": OUTCOME[outcome], "name": outcome},
                        "body_part": {"id": 40, "name": "Right Foot"},
                        "type": {"id": 87, "name": "Open Play"},
                        "technique": {"id": 93, "name": "Normal"},
                    },
                )
                if m["three_sixty"]:
                    ev.frame(pass_id, (80.0, 40.0), team is home)
                    ev.frame(shot_id, loc, team is home)
        if period == 1:  # one aerial duel won (kloppy derives a DUEL from it)
            ev.rows[-2]["pass"]["aerial_won"] = True  # type: ignore[index]
        for team in (home, away):
            ev.add(period, t + 60, team, "Half End")
    assert all(v == 0 for v in goals_left.values()), goals_left
    return ev


def main() -> None:
    files: dict[str, object] = {"competitions.json": competitions()}
    for m in MATCHES:
        mid = m["match_id"]
        files[f"matches/43/{m['season_id']}.json"] = match_file(m)
        files[f"lineups/{mid}.json"] = lineups(m)
        ev = events(m)
        files[f"events/{mid}.json"] = ev.rows
        if m["three_sixty"]:
            files[f"three-sixty/{mid}.json"] = ev.frames
    for name, content in files.items():
        path = HERE / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
