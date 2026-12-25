"""Phase 3 done-criterion: shots per team, StatsBomb vs Understat, La Liga 2015/16.

The only La Liga season StatsBomb has in full. The same analysis runs on both sources'
``kind="shots"``; the script also checks what can only be seen on real data: Understat's
pitch orientation, its penalty spot and which team an own goal is listed under.

    uv pip install -e ".[scrapers]"
    uv run python examples/crosscheck_laliga1516.py          # first run: 380 matches per source
    uv run python examples/crosscheck_laliga1516.py -n 10    # quick look
"""

from __future__ import annotations

import argparse

import pandas as pd

import footdata as fd

SEASON = ("La Liga", "2015/16")

SIDE_COLUMNS = ("team", "team_id", "score", "penalties")


def team_names() -> dict[str, str]:
    """Team id of either source -> StatsBomb's team name, via fd.link_teams (phase 5)."""
    teams = fd.link_teams("statsbomb", "understat", *SEASON)
    names = dict(zip(teams["team_id_a"], teams["name_a"], strict=True))
    names.update(zip(teams["team_id_b"], teams["name_a"], strict=True))
    if teams.attrs["unlinked_a"] or teams.attrs["unlinked_b"]:
        print(
            f"  teams not linked: statsbomb {teams.attrs['unlinked_a']}, "
            f"understat {teams.attrs['unlinked_b']} (add an alias to links.yaml)"
        )
    return names


def shots_per_team(shots: pd.DataFrame) -> pd.DataFrame:
    """One row per (match, team). The same code for every source; own goals aren't attempts."""
    own_goal = (shots["outcome"] == "own_goal").fillna(False)
    attempts = shots[~own_goal]
    return (
        attempts.assign(
            goal=attempts["outcome"] == "goal",
            blocked=attempts["outcome"] == "blocked",
            penalty=(attempts["situation"] == "penalty").fillna(False),
        )
        .groupby(["match_id", "team_id", "team_name"], observed=True)
        .agg(
            shots=("shot_id", "size"),
            goals=("goal", "sum"),
            blocked=("blocked", "sum"),
            penalties=("penalty", "sum"),
            xg=("xg", "sum"),
        )
        .reset_index()
    )


def pair_matches(sb: pd.DataFrame, us: pd.DataFrame) -> pd.DataFrame:
    """Both match lists side by side (``_sb``/``_us``), paired by fd.link_matches.

    Understat's columns are turned to StatsBomb's home side where the link is ``swapped``.
    """
    links = fd.link_matches("statsbomb", "understat", *SEASON)
    pairs = links[["match_id_a", "match_id_b", "swapped"]].merge(
        sb.add_suffix("_sb"), left_on="match_id_a", right_on="match_id_sb"
    )
    pairs = pairs.merge(us.add_suffix("_us"), left_on="match_id_b", right_on="match_id_us")
    swap = pairs["swapped"].to_numpy(dtype=bool)
    for col in SIDE_COLUMNS:
        h, a = f"home_{col}_us", f"away_{col}_us"
        pairs.loc[swap, [h, a]] = pairs.loc[swap, [a, h]].to_numpy()
    return pairs.drop(columns=["match_id_a", "match_id_b", "swapped"])


def compare(
    pairs: pd.DataFrame, sb: pd.DataFrame, us: pd.DataFrame, names: dict[str, str]
) -> pd.DataFrame:
    """Per match and team: both sources' numbers side by side."""
    tables = []
    for source, shots in (("sb", sb), ("us", us)):
        t = shots_per_team(shots)
        match = pairs.set_index(f"match_id_{source}").index
        keys = pd.Series(range(len(match)), index=match)
        t = t.assign(pair=t["match_id"].map(keys), team=t["team_id"].map(names))
        t = t.dropna(subset=["pair"]).set_index(["pair", "team"])
        tables.append(t.drop(columns=["match_id", "team_id", "team_name"]).add_suffix(f"_{source}"))
    return tables[0].join(tables[1], how="outer").fillna(0).reset_index()


def goals_from_shots(shots: pd.DataFrame, matches: pd.DataFrame) -> pd.DataFrame:
    """Matches whose score can't be rebuilt from shots, crediting own goals to the opponent."""
    goal = shots.loc[shots["outcome"] == "goal"].groupby(["match_id", "team_id"]).size()
    own = shots.loc[shots["outcome"] == "own_goal"].groupby(["match_id", "team_id"]).size()

    def total(match_id: str, team: str, opponent: str) -> int:
        return int(goal.get((match_id, team), 0) + own.get((match_id, opponent), 0))

    bad = [
        total(m.match_id, m.home_team_id, m.away_team_id) != m.home_score
        or total(m.match_id, m.away_team_id, m.home_team_id) != m.away_score
        for m in matches.itertuples()
    ]
    return matches[bad]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-n", type=int, default=None, help="only the first n paired matches")
    args = parser.parse_args()

    lists = {s: fd.matches(s, *SEASON) for s in ("statsbomb", "understat")}
    pairs = pair_matches(lists["statsbomb"], lists["understat"]).head(args.n or 380)
    print(f"Paired matches: {len(pairs)}")
    names = team_names()
    same = (pairs["home_score_sb"] == pairs["home_score_us"]) & (
        pairs["away_score_sb"] == pairs["away_score_us"]
    )
    print(f"Same final score: {int(same.sum())}")
    if pairs.empty:
        raise SystemExit("No pairs: check fd.link_matches and links.yaml")

    sb = fd.load("statsbomb", *SEASON, kind="shots", match_ids=pairs["match_id_sb"])
    us = fd.load("understat", *SEASON, kind="shots", match_ids=pairs["match_id_us"])

    for name, shots in (("statsbomb", sb), ("understat", us)):
        played = lists[name][lists[name]["match_id"].isin(shots["match_id"])]
        bad = goals_from_shots(shots, played)
        print(f"\n{name}: {len(shots)} rows; scores not rebuilt from shots: {len(bad)}")
        print("  outcome  ", shots["outcome"].value_counts(dropna=False).to_dict())
        print("  situation", shots["situation"].value_counts(dropna=False).to_dict())
        print("  body part", shots["body_part"].value_counts(dropna=False).to_dict())
        spot = shots[(shots["situation"] == "penalty").fillna(False)]
        print(f"  penalties: median x, y = {spot.x.median():.1f}, {spot.y.median():.1f}")

    # Orientation: a player shooting from one side in StatsBomb must do so in Understat.
    # Mirrored y would give a clearly negative correlation.
    side = compare_sides(sb, us, pairs, names)
    print(f"\nMean shot y per match-team, correlation StatsBomb/Understat: {side:.2f}")

    both = compare(pairs, sb, us, names)
    for col in ("shots", "goals", "blocked", "penalties", "xg"):
        a, b = both[f"{col}_sb"], both[f"{col}_us"]
        corr = a.corr(b)
        print(f"{col:>10}: StatsBomb {a.sum():8.1f}  Understat {b.sum():8.1f}  corr {corr:.2f}")
    print("\nPer team, season totals:")
    totals = both.drop(columns="pair").groupby("team").sum()
    print(totals.round(1).to_string())


def compare_sides(
    sb: pd.DataFrame, us: pd.DataFrame, pairs: pd.DataFrame, names: dict[str, str]
) -> float:
    to_sb = dict(zip(pairs["match_id_us"], pairs["match_id_sb"], strict=True))
    means = [
        s.assign(team=s["team_id"].map(names), match=s["match_id"].replace(to_sb))
        .groupby(["match", "team"])["y"]
        .mean()
        for s in (sb, us)
    ]
    return float(means[0].corr(means[1]))


if __name__ == "__main__":
    main()
