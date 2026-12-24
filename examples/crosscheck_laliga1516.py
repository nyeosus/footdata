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
from footdata.ids import slug

SEASON = ("La Liga", "2015/16")

# Understat slug -> StatsBomb slug, only where they differ (phase 5 generalises this).
# The StatsBomb side is checked; Understat's spellings are not yet (site down 2026-12-23):
# the script lists any team it cannot pair.
TEAM_ALIASES = {
    "deportivo-la-coruna": "rc-deportivo-la-coruna",
    "levante": "levante-ud",
}


def team_key(name: str) -> str:
    key = slug(name)
    return TEAM_ALIASES.get(key, key)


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
    """Pair two match lists by home and away team (unique within a league season).

    Dates only have to agree within a day: kick-off time zones differ between sources.
    """
    keyed = [
        m.assign(home=m["home_team"].map(team_key), away=m["away_team"].map(team_key))
        for m in (sb, us)
    ]
    pairs = keyed[0].merge(keyed[1], on=["home", "away"], suffixes=("_sb", "_us"))
    return pairs[(pairs["date_sb"] - pairs["date_us"]).abs() <= pd.Timedelta(days=1)]


def compare(pairs: pd.DataFrame, sb: pd.DataFrame, us: pd.DataFrame) -> pd.DataFrame:
    """Per match and team: both sources' numbers side by side."""
    tables = []
    for source, shots in (("sb", sb), ("us", us)):
        t = shots_per_team(shots)
        match = pairs.set_index(f"match_id_{source}").index
        keys = pd.Series(range(len(match)), index=match)
        t = t.assign(pair=t["match_id"].map(keys), team=t["team_name"].map(team_key))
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
    keys = {s: set(m["home_team"].map(team_key)) for s, m in lists.items()}
    for s, other in (("statsbomb", "understat"), ("understat", "statsbomb")):
        if unpaired := sorted(keys[s] - keys[other]):
            print(f"  {s} teams not found in {other}: {unpaired} (extend TEAM_ALIASES)")
    same = (pairs["home_score_sb"] == pairs["home_score_us"]) & (
        pairs["away_score_sb"] == pairs["away_score_us"]
    )
    print(f"Same final score: {int(same.sum())}")
    if pairs.empty:
        raise SystemExit("No pairs: check TEAM_ALIASES")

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
    side = compare_sides(sb, us, pairs)
    print(f"\nMean shot y per match-team, correlation StatsBomb/Understat: {side:.2f}")

    both = compare(pairs, sb, us)
    for col in ("shots", "goals", "blocked", "penalties", "xg"):
        a, b = both[f"{col}_sb"], both[f"{col}_us"]
        corr = a.corr(b)
        print(f"{col:>10}: StatsBomb {a.sum():8.1f}  Understat {b.sum():8.1f}  corr {corr:.2f}")
    print("\nPer team, season totals:")
    totals = both.drop(columns="pair").groupby("team").sum()
    print(totals.round(1).to_string())


def compare_sides(sb: pd.DataFrame, us: pd.DataFrame, pairs: pd.DataFrame) -> float:
    to_sb = dict(zip(pairs["match_id_us"], pairs["match_id_sb"], strict=True))
    means = [
        s.assign(team=s["team_name"].map(team_key), match=s["match_id"].replace(to_sb))
        .groupby(["match", "team"])["y"]
        .mean()
        for s in (sb, us)
    ]
    return float(means[0].corr(means[1]))


if __name__ == "__main__":
    main()
