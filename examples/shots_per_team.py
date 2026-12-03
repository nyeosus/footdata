"""Shots per team per match: the same analysis, unchanged, on any footdata source.

python examples/shots_per_team.py --source statsbomb --competition "World Cup" --season 2018
python examples/shots_per_team.py --source wyscout   --competition "World Cup" --season 2018
python examples/shots_per_team.py --source impect --competition Bundesliga --season 2023/24 -n 5
"""

from __future__ import annotations

import argparse

import pandas as pd

import footdata as fd


def shots_per_team(events: pd.DataFrame) -> pd.DataFrame:
    """One row per (match, team): shots, goals and shots on target.

    kloppy turns StatsBomb "Own Goal Against" events into SHOT events with outcome
    ``own_goal``; they are not attempts, so they are left out here.
    """
    is_shot = events["event_type"] == "SHOT"
    shots = events[is_shot & (events["outcome"] != "own_goal").fillna(True)]
    on_target = shots["outcome"].isin(["goal", "saved", "post"])
    return (
        shots.assign(goal=shots["outcome"] == "goal", on_target=on_target)
        .groupby(["match_id", "team_name"], observed=True)
        .agg(shots=("event_id", "size"), on_target=("on_target", "sum"), goals=("goal", "sum"))
        .reset_index()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--competition", required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("-n", type=int, default=None, help="only the first n matches")
    args = parser.parse_args()

    matches = fd.matches(args.source, args.competition, args.season)
    ids = matches["match_id"].tolist()[: args.n] if args.n else "all"
    events = fd.load(args.source, args.competition, args.season, match_ids=ids)
    table = shots_per_team(events)
    print(table.to_string(index=False))
    print(f"\n{len(table)} team-matches; dtypes: {dict(events.dtypes.astype(str))}")
    print(f"Licence: {events.attrs['licence']}")


if __name__ == "__main__":
    main()
