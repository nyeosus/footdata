"""FIFA post-match summary reports (World Cup 2022), parsed from the PDFs.

One PDF per match, listed with its exact path in ``catalog.yaml`` (the file names are
irregular). The parser is :mod:`footdata.fifa_report`; text is read with pypdfium2, the
optional extra ``footdata[pdf]``. Ids: ``fifa:wc2022-m51`` (FIFA match number),
``fifa:MAR`` (FIFA team code), ``fifa:MAR-19`` (team code + shirt number: the reports show
no FIFA player ids). The reports' own metric definitions are FIFA's (Enhanced Football
Intelligence); FIFA's terms allow private, non-commercial use only.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar

import pandas as pd

from footdata import pdf, schema
from footdata.adapters.base import Adapter, lineups_frame, matches_frame
from footdata.catalog import SeasonEntry
from footdata.errors import NotAvailableError, SchemaError
from footdata.fifa_report import Report, parse
from footdata.ids import make_id

# Key statistics (page 3) that map onto canonical team_stats columns.
_STATS: dict[tuple[str, object], str] = {
    ("Attempts at Goal", None): "shots",
    ("Attempts at Goal", "On Target"): "shots_on_target",
}


class FifaAdapter(Adapter):
    key: ClassVar[str] = "fifa"
    version: ClassVar[int] = 2  # 2: line-up minutes no longer read as substitutions

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._parsed: dict[str, Report] = {}

    # -- catalogue -------------------------------------------------------------------------
    def _fixtures(self, entry: SeasonEntry) -> dict[str, dict[str, Any]]:
        return {self.match_key(entry, f["match_no"]): f for f in entry.ids["fixtures"]}

    @staticmethod
    def match_key(entry: SeasonEntry, number: int) -> str:
        return f"wc{entry.season}-m{int(number):02d}"

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, mid),
                "date": f["date"],
                "home_team": f["home"],
                "away_team": f["away"],
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, f["home_code"]),
                "away_team_id": make_id(self.key, f["away_code"]),
                "home_score": f["home_score"],
                "away_score": f["away_score"],
                "home_penalties": f.get("home_penalties"),
                "away_penalties": f.get("away_penalties"),
            }
            for mid, f in self._fixtures(entry).items()
        ]
        return matches_frame(rows)

    # -- the report ------------------------------------------------------------------------
    def report(self, entry: SeasonEntry, match_id: str) -> Report:
        """The parsed report of one match (downloaded once, parsed once per session)."""
        fixture = self._fixtures(entry)[match_id]
        if match_id not in self._parsed:
            path = self.fetch(fixture["path"])
            rep = parse(pdf.words(path))
            c = rep.cover
            printed = (c.match_no, c.home_score, c.away_score)
            expected = (fixture["match_no"], fixture["home_score"], fixture["away_score"])
            if printed != expected:
                raise SchemaError(
                    f"fifa: {fixture['path']} is match {c.match_no} {c.home} {c.home_score}-"
                    f"{c.away_score} {c.away}; the catalogue expects {expected}"
                )
            self._parsed = {match_id: rep}  # one report in memory at a time
        return self._parsed[match_id]

    def _teams(self, entry: SeasonEntry, match_id: str) -> dict[str, tuple[str, str]]:
        f = self._fixtures(entry)[match_id]
        return {
            "home": (make_id(self.key, f["home_code"]), f["home"]),
            "away": (make_id(self.key, f["away_code"]), f["away"]),
        }

    def _base(self, entry: SeasonEntry, match_id: str, side: object) -> dict[str, object]:
        team_id, team_name = self._teams(entry, match_id)[str(side)]
        return {
            "match_id": make_id(self.key, match_id),
            "source": self.key,
            "team_id": team_id,
            "team_name": team_name,
            "side": side,
        }

    def _player_id(self, team_id: str, jersey: object) -> str:
        return f"{team_id}-{jersey}"

    # -- kinds -----------------------------------------------------------------------------
    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError(
            "FIFA post-match reports have no event data; try kind='shots', 'team_metrics', "
            "'player_metrics', 'lineups' or 'team_stats'"
        )

    def load_team_metrics(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        rows = [
            {**r, **self._base(entry, match_id, r["side"])}
            for r in self.report(entry, match_id).team_rows
        ]
        return _metrics(rows, "team_metrics", self.key)

    def load_player_metrics(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        rows = []
        for r in self.report(entry, match_id).player_rows:
            base = self._base(entry, match_id, r["side"])
            rows.append(
                {**r, **base, "player_id": self._player_id(str(base["team_id"]), r["jersey_no"])}
            )
        return _metrics(rows, "player_metrics", self.key)

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        rows = []
        for r in self.report(entry, match_id).lineups:
            base = self._base(entry, match_id, r["side"])
            rows.append(
                {
                    **base,
                    "player_id": self._player_id(str(base["team_id"]), r["jersey_no"]),
                    "player_name": r["player_name"],
                    "jersey_no": r["jersey_no"],
                    "is_starter": r["is_starter"],
                    "position": r["position"],
                    "position_group": r["position_group"],
                }
            )
        return lineups_frame(rows, self.key)

    def load_shots(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """FIFA's attempts at goal: minute, player, outcome, body part, delivery type.

        Minutes run on through extra time and include stoppage time, so the period is
        not known (``period``/``timestamp_s`` <NA>, as for Understat). No location, no xG.
        """
        rows = []
        for n, r in enumerate(self.report(entry, match_id).shots, 1):
            base = self._base(entry, match_id, r["side"])
            extra = {
                "fifa_outcome": r["fifa_outcome"],
                "fifa_body_part": r["fifa_body_part"],
                "fifa_delivery": r["fifa_delivery"],
                "page": r["page"],
            }
            rows.append(
                {
                    **base,
                    "shot_id": make_id(self.key, f"{match_id}-a{n:02d}"),
                    "period": None,
                    "minute": r["minute"],
                    "timestamp_s": None,
                    "player_id": self._player_id(str(base["team_id"]), r["jersey_no"]),
                    "player_name": r["player_name"],
                    "outcome": r["outcome"],
                    "x": None,
                    "y": None,
                    "xg": None,
                    "body_part": r["body_part"],
                    "situation": r["situation"],
                    "extra": json.dumps(extra, ensure_ascii=False),
                }
            )
        df = pd.DataFrame(rows, columns=[*schema.SHOT_COLUMNS])
        for col in ("period", "timestamp_s", "x", "y", "xg"):
            df[col] = pd.Series([None] * len(df), dtype="object").astype(schema.SHOT_COLUMNS[col])
        return schema.conform(df, "shots", source=self.key)

    def load_team_stats(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        """Goals (cover), attempts and attempts on target (key statistics); the rest of the
        key statistics go in ``extra``. All of them are in ``kind='team_metrics'``."""
        rep = self.report(entry, match_id)
        goals = {"home": rep.cover.home_score, "away": rep.cover.away_score}
        rows = []
        for side in ("home", "away"):
            row: dict[str, object] = {**self._base(entry, match_id, side), "goals": goals[side]}
            extra: dict[str, object] = {}
            for r in rep.team_rows:
                if r["side"] != side or not str(r["section"]).startswith("Match Summary"):
                    continue
                col = _STATS.get((str(r["metric"]), r["split"]))
                if col:
                    row[col] = r["value"]
                else:
                    name = str(r["metric"]) + (f" ({r['split']})" if r["split"] else "")
                    extra[name] = r["value"]
            row["extra"] = json.dumps(extra, ensure_ascii=False)
            rows.append(row)
        df = pd.DataFrame([{c: r.get(c) for c in schema.TEAM_STATS_COLUMNS} for r in rows])
        for col, dtype in schema.TEAM_STATS_COLUMNS.items():
            if dtype in ("Int64", "float64"):
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return schema.conform(df, "team_stats", source=self.key)


def _metrics(rows: list[dict[str, object]], kind: str, source: str) -> pd.DataFrame:
    cols = schema.columns(kind)
    df = pd.DataFrame([{c: r.get(c) for c in cols} for r in rows], columns=list(cols))
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return schema.conform(df, kind, source=source)
