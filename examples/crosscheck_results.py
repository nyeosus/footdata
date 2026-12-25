"""Phase 3 cross-checks: results and shots from the new sources against phase 1 sources.

1. openfootball vs StatsBomb, World Cups 2018 and 2022: final scores (incl. extra time)
   and shootouts (StatsBomb's match files have no shootout score: counted from the
   period-5 goals in its events).
2. football-data.co.uk vs Wyscout, Premier League 2017/18: all 380 scores, and
   football-data's shots (HS/AS) against Wyscout's shot events per team and match.

Matches are paired with fd.link_matches (phase 5: team names learnt from the fixture
lists, no hand-written name maps).

python examples/crosscheck_results.py            # downloads ~200 MB of Wyscout files once
"""

from __future__ import annotations

import pandas as pd

import footdata as fd

SIDE_COLUMNS = ("team", "team_id", "score", "penalties")


def pair(left: str, right: str, competition: str, season: str) -> pd.DataFrame:
    """Linked matches with both match lists side by side (``_l`` / ``_r`` columns).

    Where the two sources list home and away the other way round, the right-hand
    source's columns are turned to the left-hand order. ``home`` / ``away`` are the
    right-hand source's team names.
    """
    links = fd.link_matches(left, right, competition, season)
    lm = fd.matches(left, competition, season).add_suffix("_l")
    rm = fd.matches(right, competition, season).add_suffix("_r")
    out = links[["match_id_a", "match_id_b", "swapped"]].merge(
        lm, left_on="match_id_a", right_on="match_id_l"
    )
    out = out.merge(rm, left_on="match_id_b", right_on="match_id_r")
    swap = out["swapped"].to_numpy(dtype=bool)
    for col in SIDE_COLUMNS:
        h, a = f"home_{col}_r", f"away_{col}_r"
        out.loc[swap, [h, a]] = out.loc[swap, [a, h]].to_numpy()
    return out.assign(home=out["home_team_r"], away=out["away_team_r"])


def world_cups() -> None:
    for year in ("2018", "2022"):
        of = fd.matches("openfootball", "World Cup", year)
        sb = fd.matches("statsbomb", "World Cup", year)
        p = pair("openfootball", "statsbomb", "World Cup", year)
        ev = fd.load("statsbomb", "World Cup", year, match_ids="all", progress=False)
        so = ev[(ev["period"] == 5) & (ev["event_type"] == "SHOT") & (ev["outcome"] == "goal")]
        so_goals = so.groupby(["match_id", "team_name"], observed=True).size()
        p["sb_home_pens"] = [
            so_goals.get((m, h), 0) if m in so_goals.index.get_level_values(0) else pd.NA
            for m, h in zip(p["match_id_r"], p["home"], strict=True)
        ]
        p["sb_away_pens"] = [
            so_goals.get((m, a), 0) if m in so_goals.index.get_level_values(0) else pd.NA
            for m, a in zip(p["match_id_r"], p["away"], strict=True)
        ]
        score_ok = (p["home_score_l"] == p["home_score_r"]) & (
            p["away_score_l"] == p["away_score_r"]
        )
        shootouts = p[p["home_penalties_l"].notna() | p["sb_home_pens"].notna()]
        pens_ok = (shootouts["home_penalties_l"] == shootouts["sb_home_pens"]) & (
            shootouts["away_penalties_l"] == shootouts["sb_away_pens"]
        )
        print(
            f"WC {year}: paired {len(p)}/{len(of)} openfootball and {len(sb)} StatsBomb "
            f"matches; scores equal in {int(score_ok.sum())}; "
            f"shootouts {int(pens_ok.sum())}/{len(shootouts)} equal"
        )
        bad = p[~score_ok]
        if len(bad):
            print(
                bad[
                    [
                        "date_l",
                        "home",
                        "away",
                        "home_score_l",
                        "away_score_l",
                        "home_score_r",
                        "away_score_r",
                    ]
                ]
            )
        for _, r in shootouts.iterrows():
            print(
                f"  shootout {r['home']} v {r['away']}: openfootball "
                f"{r['home_penalties_l']}-{r['away_penalties_l']}, StatsBomb period 5 "
                f"{r['sb_home_pens']}-{r['sb_away_pens']}"
            )


def premier_league() -> None:
    fdm = fd.matches("footballdata", "EPL", "2017/18")
    wy = fd.matches("wyscout", "EPL", "2017/18")
    p = pair("footballdata", "wyscout", "EPL", "2017/18")
    score_ok = (p["home_score_l"] == p["home_score_r"]) & (p["away_score_l"] == p["away_score_r"])
    print(
        f"\nPL 2017/18: paired {len(p)}/{len(fdm)} football-data and {len(wy)} Wyscout matches; "
        f"scores equal in {int(score_ok.sum())}"
    )
    if (~score_ok).any():
        print(
            p.loc[
                ~score_ok,
                [
                    "date_l",
                    "home",
                    "away",
                    "home_score_l",
                    "away_score_l",
                    "home_score_r",
                    "away_score_r",
                ],
            ]
        )

    stats = fd.load("footballdata", "EPL", "2017/18", kind="team_stats", match_ids="all")
    shots = fd.load("wyscout", "EPL", "2017/18", kind="shots", match_ids="all")
    # Join on Wyscout team ids: Wyscout's events name teams "Manchester City FC" while
    # its match list says "Manchester City".
    wy_counts = (
        shots[shots["outcome"] != "own_goal"]
        .assign(on_target=shots["outcome"].isin(["goal", "saved"]))
        .groupby(["match_id", "team_id"], observed=True)
        .agg(wy_shots=("shot_id", "size"), wy_on_target=("on_target", "sum"))
    )
    team_ids = {}
    for _, r in p.iterrows():
        team_ids[(r["match_id_l"], "home")] = (r["match_id_r"], r["home_team_id_r"])
        team_ids[(r["match_id_l"], "away")] = (r["match_id_r"], r["away_team_id_r"])
    keys = [team_ids[(m, side)] for m, side in zip(stats["match_id"], stats["side"], strict=True)]
    st = stats.assign(wy_match=[k[0] for k in keys], wy_team=[k[1] for k in keys])
    st = st.join(wy_counts, on=["wy_match", "wy_team"]).fillna({"wy_shots": 0, "wy_on_target": 0})
    st["diff"] = st["shots"] - st["wy_shots"]
    st["diff_on_target"] = st["shots_on_target"] - st["wy_on_target"]
    print(
        f"Shots per team-match: football-data {st['shots'].mean():.2f}, "
        f"Wyscout {st['wy_shots'].mean():.2f}; "
        f"season totals {int(st['shots'].sum())} vs {int(st['wy_shots'].sum())}"
    )
    print(
        f"  equal in {(st['diff'] == 0).mean():.0%} of {len(st)} team-matches; "
        f"|diff| <= 2 in {(st['diff'].abs() <= 2).mean():.0%}"
    )
    print(
        "  diff (football-data - Wyscout) distribution:", st["diff"].describe().round(2).to_dict()
    )
    print(
        f"On target: football-data {st['shots_on_target'].mean():.2f}, Wyscout (goal+saved) "
        f"{st['wy_on_target'].mean():.2f}; equal in {(st['diff_on_target'] == 0).mean():.0%}"
    )
    print("  correlation shots:", round(st["shots"].astype(float).corr(st["wy_shots"]), 3))


if __name__ == "__main__":
    world_cups()
    premier_league()
