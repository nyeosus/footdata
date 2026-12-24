"""football-data.co.uk: results, match statistics and betting odds as CSV files.

One file per league and season (``mmz4281/1516/E0.csv``); other countries have one file
with every season (``new/ARG.csv``, catalog ``extra_league: true``). Columns are documented in
https://www.football-data.co.uk/notes.txt and vary by season: early seasons have results
only, statistics and the set of bookmakers change over the years. Whatever a season has
is returned; the rest is ``<NA>``.

Terms: free for private individuals; not for commercial or automated AI-training
products (see the catalog licence). Test fixtures are synthetic.
"""

from __future__ import annotations

import io
import json
from typing import Any

import pandas as pd

from footdata.adapters.base import Adapter, matches_frame
from footdata.catalog import SeasonEntry, normalise_season
from footdata.errors import FootdataError
from footdata.ids import make_id, slug

# Bookmaker codes used in column prefixes (notes.txt).
BOOKMAKERS: dict[str, str] = {
    "B365": "bet365",
    "BW": "bet&win",
    "IW": "interwetten",
    "LB": "ladbrokes",
    "PS": "pinnacle",
    "P": "pinnacle",  # over/under and Asian handicap columns use P, 1X2 uses PS
    "WH": "william hill",
    "VC": "vc bet",
    "SJ": "stan james",
    "GB": "gamebookers",
    "BS": "blue square",
    "SB": "sportingbet",
    "SO": "sporting odds",
    "1XB": "1xbet",
    "BFE": "betfair exchange",
    "Max": "market maximum",
    "Avg": "market average",
    "BbMx": "betbrain maximum",
    "BbAv": "betbrain average",
}

# Per side: canonical team_stats column -> CSV column (home, away).
_STATS: dict[str, tuple[str, str]] = {
    "goals": ("FTHG", "FTAG"),
    "goals_ht": ("HTHG", "HTAG"),
    "shots": ("HS", "AS"),
    "shots_on_target": ("HST", "AST"),
    "corners": ("HC", "AC"),
    "fouls": ("HF", "AF"),
    "yellow_cards": ("HY", "AY"),
    "red_cards": ("HR", "AR"),
    "xg": ("HxG", "AxG"),
}
# Kept in `extra` when present.
_EXTRA: dict[str, tuple[str, str]] = {
    "offsides": ("HO", "AO"),
    "woodwork": ("HHW", "AHW"),
    "free_kicks_conceded": ("HFKC", "AFKC"),
    "booking_points": ("HBP", "ABP"),
}
_MATCH_EXTRA = {
    "Referee": "referee",
    "Time": "kickoff",
    "FTR": "result",
    "Attendance": "attendance",
}


def season_code(season: str) -> str:
    """``"2015/16"`` -> ``"1516"`` (football-data's folder name)."""
    return f"{season[2:4]}{season[-2:]}"


def read_csv(raw: bytes) -> pd.DataFrame:
    """Parse one football-data CSV (utf-8, older files latin-1; ragged trailing commas)."""
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    df = pd.read_csv(io.StringIO(text), index_col=False, on_bad_lines="skip", low_memory=False)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]
    # Very old files name the teams HT/AT.
    df = df.rename(
        columns={"HT": "HomeTeam", "AT": "AwayTeam", "Home": "HomeTeam", "Away": "AwayTeam"}
    )
    df = df.rename(columns={"HG": "FTHG", "AG": "FTAG", "Res": "FTR"})
    if not {"HomeTeam", "AwayTeam", "Date"} <= set(df.columns):
        raise FootdataError(f"footballdata: unexpected CSV header {list(df.columns)[:8]}")
    df = df.dropna(subset=["HomeTeam", "AwayTeam", "Date"]).reset_index(drop=True)
    for col in ("HomeTeam", "AwayTeam"):
        df[col] = df[col].astype(str).str.strip()
    df["Date"] = _parse_dates(df["Date"].astype(str).str.strip())
    return df


def _parse_dates(values: pd.Series) -> pd.Series:
    four = pd.to_datetime(values, format="%d/%m/%Y", errors="coerce")
    two = pd.to_datetime(values, format="%d/%m/%y", errors="coerce")
    out = four.fillna(two)
    if out.isna().any():
        bad = values[out.isna()].head(3).tolist()
        raise FootdataError(f"footballdata: cannot read dates {bad}")
    return out


class FootballDataAdapter(Adapter):
    key = "footballdata"
    version = 2
    season_kinds = frozenset({"team_stats", "odds"})

    def _season(self, entry: SeasonEntry) -> pd.DataFrame:
        division = entry.ids["division"]
        if entry.ids.get("extra_league"):
            # Other countries: one file new/{CODE}.csv with every season, Season column
            # "2012/2013" (split years) or "2024" (calendar years).
            df = read_csv(self.fetch_season(f"new/{division}.csv", entry).read_bytes())
            if "Season" not in df.columns:
                raise FootdataError(f"footballdata: new/{division}.csv has no Season column")
            seasons = df["Season"].astype(str).str.strip().map(normalise_season)
            df = df[seasons == entry.season].reset_index(drop=True)
        else:
            path = self.fetch_season(f"mmz4281/{season_code(entry.season)}/{division}.csv", entry)
            df = read_csv(path.read_bytes())
        df["match_id"] = [
            make_id(self.key, f"{division}-{d:%Y%m%d}-{slug(h)}-{slug(a)}")
            for d, h, a in zip(df["Date"], df["HomeTeam"], df["AwayTeam"], strict=True)
        ]
        dupes = df["match_id"].duplicated()
        if dupes.any():
            raise FootdataError(
                f"footballdata: duplicate matches {df.loc[dupes, 'match_id'].tolist()[:3]}"
            )
        return df

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        df = self._season(entry)
        rows: list[dict[str, object]] = [
            {
                "match_id": r["match_id"],
                "date": r["Date"],
                "home_team": r["HomeTeam"],
                "away_team": r["AwayTeam"],
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, slug(r["HomeTeam"])),
                "away_team_id": make_id(self.key, slug(r["AwayTeam"])),
                # league matches: full-time score is the final score, no extra time
                "home_score": _int(r.get("FTHG")),
                "away_score": _int(r.get("FTAG")),
            }
            for r in df.to_dict("records")
        ]
        return matches_frame(rows)

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:  # pragma: no cover
        raise FootdataError("footballdata has no event data")  # catalog never offers events

    def load_season(self, kind: str, entry: SeasonEntry) -> pd.DataFrame:
        df = self._season(entry)
        if kind == "team_stats":
            return self._team_stats(df)
        if kind == "odds":
            return self._odds(df)
        return super().load_season(kind, entry)

    def _team_stats(self, df: pd.DataFrame) -> pd.DataFrame:
        rows: list[dict[str, object]] = []
        for r in df.to_dict("records"):
            match_extra = {k: r[c] for c, k in _MATCH_EXTRA.items() if _present(r.get(c))}
            for side, i, team in (("home", 0, r["HomeTeam"]), ("away", 1, r["AwayTeam"])):
                row: dict[str, object] = {
                    "match_id": r["match_id"],
                    "source": self.key,
                    "team_id": make_id(self.key, slug(team)),
                    "team_name": team,
                    "side": side,
                    "np_xg": None,
                    "ppda": None,
                    "deep_completions": None,
                }
                for col, pair in _STATS.items():
                    row[col] = _num(r.get(pair[i]))
                extra = {
                    k: _num(r.get(pair[i]))
                    for k, pair in _EXTRA.items()
                    if _present(r.get(pair[i]))
                }
                row["extra"] = json.dumps({**match_extra, **extra}, default=str)
                rows.append(row)
        out = pd.DataFrame(rows)
        for col in (
            "goals",
            "goals_ht",
            "shots",
            "shots_on_target",
            "corners",
            "fouls",
            "yellow_cards",
            "red_cards",
        ):
            out[col] = pd.to_numeric(out[col], errors="coerce").round().astype("Int64")
        return out

    def _odds(self, df: pd.DataFrame) -> pd.DataFrame:
        cols = set(df.columns)
        specs: list[tuple[str, str, str, str, bool, str | None]] = []
        # (column, bookmaker code, market, selection, is_closing, line column)
        for bk in BOOKMAKERS:
            for closing, c in ((False, ""), (True, "C")):
                for sel, letter in (("home", "H"), ("draw", "D"), ("away", "A")):
                    specs.append((f"{bk}{c}{letter}", bk, "1x2", sel, closing, None))
                for sel, sign in (("over", ">"), ("under", "<")):
                    specs.append((f"{bk}{c}{sign}2.5", bk, "over_under", sel, closing, "2.5"))
                # AHh is the home team's handicap (AHCh at close; Betbrain has its own)
                ah_line = "AHCh" if closing else ("BbAHh" if bk.startswith("Bb") else "AHh")
                for sel, letter in (("home", "H"), ("away", "A")):
                    specs.append(
                        (f"{bk}{c}AH{letter}", bk, "asian_handicap", sel, closing, ah_line)
                    )
        frames = []
        for col, bk, market, sel, closing, line_col in specs:
            if col not in cols or (market == "1x2" and bk == "P" and "PSH" in cols):
                continue
            if line_col == "2.5":
                line: Any = 2.5
            elif line_col in cols:
                line = pd.to_numeric(df[line_col], errors="coerce")
            else:
                line = float("nan")
            part = pd.DataFrame(
                {
                    "match_id": df["match_id"],
                    "source": self.key,
                    "bookmaker": BOOKMAKERS[bk],
                    "market": market,
                    "selection": sel,
                    "line": line,
                    "odds": pd.to_numeric(df[col], errors="coerce"),
                    "is_closing": closing,
                }
            )
            frames.append(part[part["odds"].notna()])
        if not frames:
            return pd.DataFrame(
                {
                    c: []
                    for c in (
                        "match_id",
                        "source",
                        "bookmaker",
                        "market",
                        "selection",
                        "line",
                        "odds",
                        "is_closing",
                    )
                }
            )
        return pd.concat(frames, ignore_index=True)


def _present(value: Any) -> bool:
    return value is not None and not (isinstance(value, float) and pd.isna(value)) and value != ""


def _num(value: Any) -> float | None:
    if not _present(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    v = _num(value)
    return None if v is None else int(v)
