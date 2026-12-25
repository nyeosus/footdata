"""Phase 1 done-criterion: shots per team, StatsBomb vs Wyscout, World Cup 2018.

Both providers cover the same 64 matches, so the same analysis should give
near-identical numbers. Matches and teams are paired with fd.link_matches and
fd.link_teams (phase 5); tables are keyed by StatsBomb's date and team names.

    uv run python examples/crosscheck_wc2018.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

import footdata as fd

sys.path.insert(0, str(Path(__file__).parent))
from shots_per_team import shots_per_team  # noqa: E402


def match_key_table() -> pd.DataFrame:
    """StatsBomb match key (date|teams) for each match id of both sources, via fd.link_matches."""
    m = fd.matches("statsbomb", "World Cup", "2018")
    teams = ["|".join(sorted(p)) for p in zip(m["home_team"], m["away_team"], strict=True)]
    sb = m.assign(key=m["date"].dt.strftime("%Y-%m-%d") + "|" + pd.Series(teams))
    sb = sb[["match_id", "key"]]
    links = fd.link_matches("statsbomb", "wyscout", "World Cup", "2018")
    wy = links.merge(sb, left_on="match_id_a", right_on="match_id")[["match_id_b", "key"]]
    return pd.concat([sb, wy.rename(columns={"match_id_b": "match_id"})], ignore_index=True)


def team_names() -> dict[str, str]:
    """Wyscout team id -> StatsBomb team name, via fd.link_teams."""
    teams = fd.link_teams("statsbomb", "wyscout", "World Cup", "2018")
    return dict(zip(teams["team_id_b"], teams["name_a"], strict=True))


def shot_subtype(source: str, extra: str) -> str:
    """Provider's own shot category (penalty, free kick, open play), from `extra`."""
    raw = json.loads(extra)
    if source == "statsbomb":
        return str(raw.get("shot", {}).get("type", {}).get("name", "?"))
    return str(raw.get("subEventName", "?"))


def load_shots(source: str) -> pd.DataFrame:
    ev = fd.load(source, "World Cup", "2018", match_ids="all", progress=False)
    shots = ev[(ev["event_type"] == "SHOT") & (ev["outcome"] != "own_goal").fillna(True)].copy()
    if source == "wyscout":
        shots["team_name"] = shots["team_id"].map(team_names()).astype("string")
    shots["subtype"] = [shot_subtype(source, e) for e in shots["extra"]]
    return shots.merge(match_key_table(), on="match_id")


def compare() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (per team-match comparison, StatsBomb shots, Wyscout shots)."""
    sb, wy = load_shots("statsbomb"), load_shots("wyscout")
    per = {}
    for name, shots in (("statsbomb", sb), ("wyscout", wy)):
        t = shots_per_team(shots).merge(shots[["match_id", "key"]].drop_duplicates())
        per[name] = t.set_index(["key", "team_name"])[["shots", "on_target", "goals"]]
    both = per["statsbomb"].add_suffix("_sb").join(per["wyscout"].add_suffix("_wy"), how="outer")
    both = both.fillna(0).astype(int)
    both["diff"] = both["shots_sb"] - both["shots_wy"]
    both["on_target_diff"] = both["on_target_sb"] - both["on_target_wy"]
    both["off_target_blocked_diff"] = both["diff"] - both["on_target_diff"]
    return both.reset_index(), sb, wy


def main() -> None:
    both, sb, wy = compare()
    n_keys = both["key"].nunique()
    print(f"Paired matches: {n_keys} / 64; team-match rows: {len(both)}")
    print(f"Total shots  StatsBomb {both.shots_sb.sum()}  Wyscout {both.shots_wy.sum()}")
    print(f"Total goals  StatsBomb {both.goals_sb.sum()}  Wyscout {both.goals_wy.sum()}")
    print("\nShots by period:")
    print(
        pd.DataFrame(
            {
                "statsbomb": sb.groupby("period").size(),
                "wyscout": wy.groupby("period").size(),
            }
        )
        .fillna(0)
        .astype(int)
        .to_string()
    )
    print("\nShot subtypes (provider's own labels):")
    print("StatsBomb:", sb["subtype"].value_counts().to_dict())
    print("Wyscout:  ", wy["subtype"].value_counts().to_dict())
    print("\nPer team-match difference (StatsBomb - Wyscout):")
    print(both["diff"].describe().round(2).to_string())
    print(both["diff"].value_counts().sort_index().to_string())
    print("\nOn-target difference per team-match:")
    print(both["on_target_diff"].value_counts().sort_index().to_string())
    print("\nGoal mismatches:")
    print(both[both.goals_sb != both.goals_wy].to_string(index=False))
    print("\nLargest shot differences:")
    print(
        both.reindex(both["diff"].abs().sort_values(ascending=False).index)
        .head(12)
        .to_string(index=False)
    )


if __name__ == "__main__":
    main()
