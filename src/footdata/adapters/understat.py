"""Understat (https://understat.com): shots with xG and team match stats, big five leagues.

Fetched with soccerdata (optional extra: ``pip install 'footdata[scrapers]'``), which
handles Understat's request requirements and caches its downloads under
``{footdata cache}/soccerdata``. Shots are read from the raw match JSON soccerdata
caches, because its own shot table drops headers (``Head``) and penalties (``Penalty``).

Understat records minutes, not periods or seconds: ``period``/``timestamp_s`` are <NA>.
Coordinates: Understat's ``X``/``Y`` are fractions of the pitch with the shooting team
attacking towards X = 1; scaled to 105 x 68.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

from footdata import cache, schema
from footdata.adapters.base import Adapter, freshness, matches_frame
from footdata.catalog import SeasonEntry
from footdata.errors import FootdataError, NotAvailableError
from footdata.ids import make_id

LEAGUES = {
    "Premier League": "ENG-Premier League",
    "La Liga": "ESP-La Liga",
    "Serie A": "ITA-Serie A",
    "1. Bundesliga": "GER-Bundesliga",
    "Ligue 1": "FRA-Ligue 1",
}
RESULTS = {
    "Goal": "goal",
    "OwnGoal": "own_goal",
    "BlockedShot": "blocked",
    "SavedShot": "saved",
    "MissedShots": "off_target",
    "ShotOnPost": "post",
}
BODY_PARTS = {
    "RightFoot": "right_foot",
    "LeftFoot": "left_foot",
    "Head": "head",
    "OtherBodyParts": "other",
}
SITUATIONS = {
    "OpenPlay": "open_play",
    "FromCorner": "corner",
    "SetPiece": "set_piece",
    "DirectFreekick": "free_kick",
    "Penalty": "penalty",
}
INSTALL_HINT = "Understat needs the optional extra: pip install 'footdata[scrapers]'"


class UnderstatAdapter(Adapter):
    key = "understat"
    version = 2
    season_kinds = frozenset({"team_stats"})

    # -- soccerdata access (the one seam tests replace) ---------------------------
    def _reader(self, entry: SeasonEntry) -> Any:
        data_root = cache.cache_dir() / "soccerdata"
        os.environ.setdefault("SOCCERDATA_DIR", str(data_root))
        os.environ.setdefault("SOCCERDATA_LOGLEVEL", "WARNING")
        try:
            import soccerdata  # noqa: PLC0415 - optional dependency, imported on use
        except ImportError as exc:
            raise FootdataError(INSTALL_HINT) from exc
        if os.environ.get(cache.OFFLINE_ENV):
            raise FootdataError(
                f"understat needs the network and {cache.OFFLINE_ENV} is set; refusing to download"
            )
        start = entry.season[:4]
        _drop_stale_files(data_root / "data" / "Understat", entry)
        return soccerdata.Understat(
            leagues=LEAGUES[entry.competition],
            seasons=f"{start}-{entry.season[-2:]}",
            data_dir=data_root / "data" / "Understat",
        )

    def _call(self, reader: Any, method: str, **kwargs: Any) -> pd.DataFrame:
        try:
            out: pd.DataFrame = getattr(reader, method)(**kwargs)
        except json.JSONDecodeError as exc:
            # Understat answered with an HTML page (maintenance, blocking). soccerdata has
            # cached that page as data: remove it so the next attempt downloads again.
            _drop_invalid_json(Path(reader.data_dir))
            raise FootdataError(
                "understat: the site returned a page instead of data (it may be down for "
                "maintenance: check https://understat.com); try again later"
            ) from exc
        return out.reset_index()

    def _schedule(self, entry: SeasonEntry, reader: Any) -> pd.DataFrame:
        """The season's schedule, read once per adapter (a whole-season load asks per match)."""
        key = (entry.competition, entry.season)
        memo: dict[tuple[str, str], pd.DataFrame] = self.__dict__.setdefault("_schedules", {})
        if key not in memo:
            memo[key] = self._call(reader, "read_schedule")
        return memo[key]

    # -- contract ----------------------------------------------------------------
    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        sched = self._schedule(entry, self._reader(entry))
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, int(r["game_id"])),
                "date": r["date"],
                "home_team": r["home_team"],
                "away_team": r["away_team"],
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, int(r["home_team_id"])),
                "away_team_id": make_id(self.key, int(r["away_team_id"])),
                "home_score": _int(r.get("home_goals")) if _played(r) else None,
                "away_score": _int(r.get("away_goals")) if _played(r) else None,
            }
            for r in sched.to_dict("records")
        ]
        return matches_frame(rows)

    def loadable(self, kind: str, matches: pd.DataFrame) -> pd.DataFrame:
        """``match_ids="all"`` skips fixtures not played yet."""
        return matches[matches["home_score"].notna()]

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:  # pragma: no cover
        raise FootdataError("understat has no event data")  # catalog never offers events

    def load_shots(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        reader = self._reader(entry)
        sched = self._schedule(entry, reader)
        match = sched[sched["game_id"].astype(int) == int(match_id)]
        if not match.empty and not _played(match.iloc[0].to_dict()):
            # soccerdata would cache the empty page of an unplayed match for good
            raise NotAvailableError(f"understat: match {match_id} has not been played yet")
        # Makes soccerdata download (and cache) the match; its table is then re-read raw.
        self._call(reader, "read_shot_events", match_id=int(match_id))
        raw_path = Path(reader.data_dir) / f"match_{int(match_id)}.json"
        if not raw_path.exists():
            raise FootdataError(f"understat: soccerdata kept no raw file for match {match_id}")
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        teams = _team_ids(raw)
        rows: list[dict[str, object]] = []
        for side_shots in (raw.get("shots") or {}).values():
            for s in side_shots:
                side = s.get("h_a")
                team_name = s.get(f"{side}_team")
                rows.append(
                    {
                        "match_id": make_id(self.key, int(match_id)),
                        "shot_id": make_id(self.key, s["id"]),
                        "source": self.key,
                        "period": None,
                        "minute": _int(s.get("minute")),
                        "timestamp_s": None,
                        "team_id": make_id(self.key, teams[side]) if side in teams else None,
                        "team_name": team_name,
                        "player_id": make_id(self.key, s["player_id"])
                        if s.get("player_id")
                        else None,
                        "player_name": s.get("player"),
                        "outcome": RESULTS.get(str(s.get("result"))),
                        "x": _scaled(s.get("X"), schema.PITCH_LENGTH),
                        "y": _scaled(s.get("Y"), schema.PITCH_WIDTH),
                        "xg": _float(s.get("xG")),
                        "body_part": BODY_PARTS.get(str(s.get("shotType"))),
                        "situation": SITUATIONS.get(str(s.get("situation"))),
                        "extra": json.dumps(s, ensure_ascii=False),
                    }
                )
        df = pd.DataFrame(rows, columns=list(schema.SHOT_COLUMNS))
        df = df.sort_values(["minute", "shot_id"], kind="stable")
        return schema.conform(df, "shots", source=self.key)

    def load_season(self, kind: str, entry: SeasonEntry) -> pd.DataFrame:
        if kind != "team_stats":
            return super().load_season(kind, entry)
        stats = self._call(self._reader(entry), "read_team_match_stats")
        rows: list[dict[str, object]] = []
        for r in stats.to_dict("records"):
            for side in ("home", "away"):
                extra = {
                    k: r.get(f"{side}_{k}")
                    for k in ("points", "expected_points", "np_xg_difference")
                    if _present(r.get(f"{side}_{k}"))
                }
                rows.append(
                    {
                        "match_id": make_id(self.key, int(r["game_id"])),
                        "source": self.key,
                        "team_id": make_id(self.key, int(r[f"{side}_team_id"])),
                        "team_name": r[f"{side}_team"],
                        "side": side,
                        "goals": _int(r.get(f"{side}_goals")),
                        "goals_ht": None,
                        "shots": None,
                        "shots_on_target": None,
                        "corners": None,
                        "fouls": None,
                        "yellow_cards": None,
                        "red_cards": None,
                        "xg": _float(r.get(f"{side}_xg")),
                        "np_xg": _float(r.get(f"{side}_np_xg")),
                        "ppda": _float(r.get(f"{side}_ppda")),
                        "deep_completions": _int(r.get(f"{side}_deep_completions")),
                        "extra": json.dumps(extra, default=str),
                    }
                )
        return pd.DataFrame(rows, columns=list(schema.TEAM_STATS_COLUMNS))


def _team_ids(raw: dict[str, Any]) -> dict[str, int]:
    """Understat team ids by side ('h'/'a') from the raw rosters."""
    out: dict[str, int] = {}
    for side, roster in (raw.get("rosters") or {}).items():
        first = next(iter(roster.values()), None) if isinstance(roster, dict) else None
        if first and first.get("team_id") is not None:
            out[side] = int(first["team_id"])
    return out


def _played(row: dict[str, Any]) -> bool:
    """Whether a schedule row has a result (soccerdata's ``is_result``; assumed if absent)."""
    value = row.get("is_result", True)
    return bool(value) if _present(value) else False


def _drop_stale_files(folder: Path, entry: SeasonEntry) -> None:
    """Delete soccerdata files it would keep although out of date.

    soccerdata never refreshes its league list, and keeps a season file it saved while the
    season was being played once that season is over. Deleted files are downloaded again.
    """
    max_age_s, not_before = freshness(entry)
    for path in (folder / "leagues.json", *folder.glob(f"league_*_season_{entry.season[:4]}.json")):
        if path.exists() and cache.is_stale(path, max_age_s, not_before):
            path.unlink()


def _drop_invalid_json(folder: Path) -> None:
    for path in folder.glob("*.json"):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            path.unlink(missing_ok=True)


def _present(value: Any) -> bool:
    if value is None or value is pd.NA:
        return False
    return not (isinstance(value, float) and pd.isna(value))


def _float(value: Any) -> float | None:
    return float(value) if _present(value) else None


def _scaled(value: Any, size: float) -> float | None:
    v = _float(value)
    return None if v is None else v * size


def _int(value: Any) -> int | None:
    return int(float(value)) if _present(value) else None
