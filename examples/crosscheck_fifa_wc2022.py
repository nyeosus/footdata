"""Cross-check FIFA's World Cup 2022 post-match reports against StatsBomb, openfootball
and PFF tracking (phase 4; results in docs/phase4-fifa-reports.md).

    python examples/crosscheck_fifa_wc2022.py            # every check except PFF
    FOOTDATA_PFF_PATH=... python examples/crosscheck_fifa_wc2022.py --pff

Needs the extra footdata[pdf]. First run downloads the 64 reports (~330 MB) and, if not
cached, StatsBomb's 64 WC 2022 event files; later runs read the cache.
"""

from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd

import footdata as fd
from footdata.ids import slug

WC = ("World Cup", "2022")
MOROCCO_PFF = {"3820": "Croatia (group)", "10512": "Portugal (QF)"}


def fifa(kind: str) -> pd.DataFrame:
    return fd.load("fifa", *WC, kind=kind, match_ids="all")


def paired(other: str = "statsbomb", suffix: str = "_sb") -> pd.DataFrame:
    """FIFA's match list next to ``other``'s (suffixed columns, turned to FIFA's home side).

    Matches are paired with ``fd.link_matches`` (phase 5), not by team names.
    """
    links = fd.link_matches("fifa", other, *WC)
    f = fd.matches("fifa", *WC)
    o = fd.matches(other, *WC).add_suffix(suffix)
    out = links[["match_id_a", "match_id_b", "swapped"]].merge(
        f, left_on="match_id_a", right_on="match_id"
    )
    out = out.merge(o, left_on="match_id_b", right_on=f"match_id{suffix}")
    swap = out["swapped"].to_numpy(dtype=bool)
    for col in ("team", "team_id", "score", "penalties"):
        h, a = f"home_{col}{suffix}", f"away_{col}{suffix}"
        out.loc[swap, [h, a]] = out.loc[swap, [a, h]].to_numpy()
    out = out.drop(columns=["match_id_a", "match_id_b", "swapped"])
    assert len(out) == 64, len(out)
    return out


def team_key(df: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """A StatsBomb frame with FIFA's ``match_id`` and the team's ``side``."""
    sides = pd.concat(
        [
            pairs[["match_id", "match_id_sb", f"{side}_team_id_sb"]]
            .rename(columns={f"{side}_team_id_sb": "team_id", "match_id": "fifa_match_id"})
            .assign(side=side)
            for side in ("home", "away")
        ]
    )
    df = df.drop(columns=["side"], errors="ignore").rename(columns={"match_id": "match_id_sb"})
    out = df.merge(sides, on=["match_id_sb", "team_id"])
    return out.rename(columns={"fifa_match_id": "match_id"})


def check_parse() -> None:
    t = time.time()
    ts = fifa("team_stats")
    print(
        f"## all 64 reports: {ts['match_id'].nunique()} matches loaded in {time.time() - t:.0f} s"
    )
    for kind in ("team_metrics", "player_metrics", "shots", "lineups"):
        df = fifa(kind)
        print(f"  {kind}: {len(df):,} rows")


def check_goals(pairs: pd.DataFrame) -> None:
    ts = fifa("team_stats")
    wide = ts.pivot(index="match_id", columns="side", values="goals")
    p = pairs.set_index("match_id")
    eq_sb = ((wide["home"] == p["home_score_sb"]) & (wide["away"] == p["away_score_sb"])).sum()
    of = paired("openfootball", "_of")
    same = (of["home_score"] == of["home_score_of"]) & (of["away_score"] == of["away_score_of"])
    of_eq = int(same.sum())
    print(f"## goals: cover = StatsBomb in {eq_sb}/64, = openfootball in {of_eq}/64")


def check_attempts(pairs: pd.DataFrame) -> None:
    ts = fifa("team_stats")[["match_id", "side", "team_name", "shots", "shots_on_target"]]
    shots = fifa("shots")
    listed = shots.groupby(["match_id", "team_id"]).size().rename("listed")
    stats = fifa("team_stats").set_index(["match_id", "team_id"]).join(listed)
    same = int((stats["listed"].fillna(0) == stats["shots"]).sum())
    print(f"## FIFA attempts list = key statistic 'Attempts at Goal': {same}/{len(stats)}")
    sb = fd.load("statsbomb", *WC, kind="shots", match_ids="all")
    sb_n = (
        team_key(sb, pairs)
        .groupby(["match_id", "side"])
        .agg(
            sb_shots=("shot_id", "size"),
            sb_own=("outcome", lambda o: int((o == "own_goal").sum())),
            sb_on=("outcome", lambda o: int(o.isin(["goal", "saved"]).sum())),
        )
    )
    df = ts.merge(sb_n.reset_index(), on=["match_id", "side"], how="left").fillna(
        {"sb_shots": 0, "sb_own": 0, "sb_on": 0}
    )
    df["sb_shots_no_og"] = df["sb_shots"] - df["sb_own"]
    d = df["shots"] - df["sb_shots_no_og"]
    print(
        "## attempts vs StatsBomb shots (own goals removed), 128 team-matches: "
        f"FIFA {df['shots'].sum()} "
        f"vs SB {int(df['sb_shots_no_og'].sum())} (own goals {int(df['sb_own'].sum())}); "
        f"mean/team-match {df['shots'].mean():.2f} vs {df['sb_shots_no_og'].mean():.2f}; "
        f"r = {np.corrcoef(df['shots'], df['sb_shots_no_og'])[0, 1]:.3f}"
    )
    print(
        f"  equal {int((d == 0).sum())}, within ±1 {int((d.abs() <= 1).sum())}, "
        f"within ±2 {int((d.abs() <= 2).sum())}; FIFA more {int((d > 0).sum())}, "
        f"fewer {int((d < 0).sum())}"
    )
    on_sb = int(df["sb_on"].sum())
    print(f"  on target: FIFA {df['shots_on_target'].sum()} vs SB goals+saved {on_sb}")
    print(
        df.assign(diff=d)
        .sort_values("diff")
        .iloc[[0, 1, 2, -3, -2, -1]][["match_id", "team_name", "shots", "sb_shots_no_og", "diff"]]
        .to_string(index=False)
    )
    # outcome mix
    fifa_out = shots["outcome"].astype(str).replace("<NA>", "none").value_counts()
    sb_out = sb[sb["outcome"] != "own_goal"]["outcome"].astype(str).value_counts()
    print(
        "  outcomes FIFA / SB:",
        {
            k: (int(fifa_out.get(k, 0)), int(sb_out.get(k, 0)))
            for k in sorted(set(fifa_out.index) | set(sb_out.index))
        },
    )
    raw = shots["extra"].map(lambda e: json.loads(e)["fifa_outcome"]).value_counts()
    print("  FIFA outcome strings:", raw.to_dict())


def check_lineups(pairs: pd.DataFrame) -> None:
    lu = fifa("lineups")
    sb = fd.load("statsbomb", *WC, kind="lineups", match_ids="all")
    sb = team_key(sb, pairs)
    j = lu.merge(sb, on=["match_id", "side", "jersey_no"], how="left", suffixes=("", "_sb"))
    joined = j["player_id_sb"].notna()
    print(
        f"## lineups: {int(joined.sum())}/{len(lu)} FIFA squad players join StatsBomb "
        "on match + side + shirt"
    )
    st = j[joined]
    both = st["position_group"].notna() & st["position_group_sb"].notna()
    same_group = st["position_group"].astype(str) == st["position_group_sb"].astype(str)
    print(
        f"  starters agree: {int((st['is_starter'] == st['is_starter_sb']).sum())}/{len(st)}; "
        f"position group agrees for {int((same_group & both).sum())}/{int(both.sum())} players "
        "StatsBomb gives one (it has none for unused substitutes)"
    )
    missing = j[~joined]
    print(
        f"  not in StatsBomb's lineups: {len(missing)} FIFA squad players, "
        f"{int(missing['is_starter'].sum())} of them starters"
    )
    cols = ["match_id", "team_name", "jersey_no", "player_name"]
    print(missing[cols].head(5).to_string(index=False))

    def surname_found(fifa_name: str, sb_name: str) -> bool:
        caps = [t for t in fifa_name.split() if t.upper() == t or t.startswith("Mc")]
        return all(slug(t) in slug(sb_name) for t in caps or fifa_name.split()[:1])

    pairs_ = zip(st["player_name"], st["player_name_sb"], strict=True)
    ok = [surname_found(str(a), str(b)) for a, b in pairs_]
    print(f"  FIFA surname found in the StatsBomb name (accents folded): {sum(ok)}/{len(st)}")
    odd = st[[not o for o in ok]][["team_name", "jersey_no", "player_name", "player_name_sb"]]
    print(odd.head(8).to_string(index=False))


def check_sums() -> None:
    tm = fifa("team_metrics")
    p = tm[tm["metric"] == "Possession"]
    s = (
        p[p["split"].isna()].groupby("match_id")["value"].sum()
        + p[(p["split"] == "In Contest") & (p["side"] == "home")].set_index("match_id")["value"]
    )
    print(f"## possession home + away + in contest: min {s.min():.1f}, max {s.max():.1f} (%)")
    ph = tm[tm["section"] == "Phases of Play"]
    sums = ph.groupby(["match_id", "side", "split"])["value"].sum()
    print(f"## phases of play, sum per team and block: {sums.min():.0f}-{sums.max():.0f} %")
    pm = fifa("player_metrics")
    dist = (
        pm[(pm["section"] == "Physical Data") & (pm["metric"] == "Total Distance")]
        .groupby(["match_id", "team_id"])["value"]
        .sum()
        / 1000
    )
    team = tm[tm["metric"] == "Total Distance Covered"].set_index(["match_id", "team_id"])["value"]
    diff = (dist - team.loc[dist.index]).abs()
    print(
        "## players' total distance vs team 'Total Distance Covered': "
        f"median |diff| {diff.median():.2f} km, max {diff.max():.2f} km "
        f"over {len(diff)} team-matches"
    )
    zones = (
        pm[(pm["section"] == "Physical Data") & (pm["metric"] == "Distance")]
        .groupby(["match_id", "player_id"])["value"]
        .sum()
    )
    tot = pm[(pm["section"] == "Physical Data") & (pm["metric"] == "Total Distance")].set_index(
        ["match_id", "player_id"]
    )["value"]
    zd = (zones - tot.loc[zones.index]).abs()
    print(
        "## zones 1-5 sum vs total distance per player: "
        f"max |diff| {zd.max():.1f} m over {len(zd)} players"
    )


def check_pff() -> None:
    pm = fifa("player_metrics")
    fifa_dist = pm[(pm["section"] == "Physical Data") & (pm["metric"] == "Total Distance")]
    sb_pairs = fd.matches("pff", *WC)
    fm = fd.matches("fifa", *WC)
    for pff_id, label in MOROCCO_PFF.items():
        row = sb_pairs[sb_pairs["match_id"] == f"pff:{pff_id}"].iloc[0]
        # by teams: PFF games with derived metadata have no date (10512)
        f = fm[(fm["home_team"] == row["home_team"]) & (fm["away_team"] == row["away_team"])].iloc[
            0
        ]
        t = time.time()
        rows = []
        for period in (1, 2, 3, 4):
            try:
                tr = fd.load("pff", *WC, kind="tracking", match_ids=[pff_id], period=period)
            except fd.FootdataError:
                continue  # no extra time
            if tr.empty:
                continue
            teams = tr.attrs["teams"][f"pff:{pff_id}"]
            pl = tr[tr["entity"] == "player"].sort_values(["player_id", "frame"])
            for pid, g in pl.groupby("player_id"):
                row_ = {"player_id": pid, "jersey_no": g["jersey_no"].iloc[0]}
                row_["team_id"] = g["team_id"].iloc[0]
                for label_, every in (("m_30hz", 1), ("m_5hz", 6), ("m_1hz", 30)):
                    h = g.iloc[::every]
                    step = np.hypot(h["x"].diff(), h["y"].diff())
                    dt = h["timestamp_s"].diff()
                    ok = (dt > 0) & (dt < 1.5) & (step / dt < 12)  # gaps, > 43 km/h jumps
                    row_[label_] = float(step[ok].sum())
                rows.append(row_)
        d = (
            pd.DataFrame(rows)
            .groupby(["team_id", "jersey_no"], as_index=False)[["m_30hz", "m_5hz", "m_1hz"]]
            .sum()
        )
        names = {
            teams["home"]["id"]: teams["home"]["name"],
            teams["away"]["id"]: teams["away"]["name"],
        }
        d["team_name"] = d["team_id"].map(names)
        fd_ = fifa_dist[fifa_dist["match_id"] == f["match_id"]]
        j = fd_.merge(d, on=["team_name", "jersey_no"])
        print(
            f"## PFF vs FIFA distance, Morocco v {label} ({f['match_id']}, "
            f"{time.time() - t:.0f} s): {len(j)}/{len(fd_)} players joined"
        )
        for col in ("m_30hz", "m_5hz", "m_1hz"):
            ratio = j[col] / j["value"]
            print(
                f"  {col[2:]}: PFF/FIFA median {ratio.median():.3f} "
                f"(IQR {ratio.quantile(0.25):.3f}-{ratio.quantile(0.75):.3f}), "
                f"r = {np.corrcoef(j[col], j['value'])[0, 1]:.3f}"
            )
        top = j.assign(ratio=(j["m_5hz"] / j["value"]).round(3))
        cols = ["team_name", "jersey_no", "player_name", "value", "m_30hz", "m_5hz", "ratio"]
        print(
            top[cols].sort_values("value", ascending=False).head(5).round(1).to_string(index=False)
        )


def check_morocco() -> None:
    fm = fd.matches("fifa", *WC)
    mar = fm[(fm["home_team"] == "Morocco") | (fm["away_team"] == "Morocco")]
    t = time.time()
    tm = fd.load("fifa", *WC, kind="team_metrics", match_ids=mar["match_id"].tolist())
    took = time.time() - t
    print(f"## Morocco's {len(mar)} matches in one call ({took:.1f} s): {len(tm)} team-metric rows")
    keys = [
        "Completed Line Breaks",
        "Defensive Line Breaks",
        "Possession",
        "Total Distance Covered",
        "Forced Turnovers",
    ]
    k = tm[
        tm["metric"].isin(keys) & tm["split"].isna() & tm["section"].str.startswith("Match Summary")
    ]
    k = k.assign(who=np.where(k["team_name"] == "Morocco", "MAR", "opp"))
    wide = k.pivot_table(
        index="match_id", columns=["metric", "who"], values="value", aggfunc="first"
    )
    wide.index = [
        f"{r.match_id[-3:]} {r.home_team} v {r.away_team} {r.home_score}-{r.away_score}"
        for r in mar.itertuples()
    ]
    print(wide.round(1).to_string())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pff", action="store_true", help="also compare distances with PFF tracking")
    args = ap.parse_args()
    check_parse()
    pairs = paired()
    check_goals(pairs)
    check_attempts(pairs)
    check_lineups(pairs)
    check_sums()
    check_morocco()
    if args.pff:
        check_pff()


if __name__ == "__main__":
    main()
