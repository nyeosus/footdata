"""PFF FC (Gradient Sports) FIFA World Cup 2022 broadcast tracking.

The dataset is free but needs a sign-up, so footdata never downloads it: point it at
your copy with ``fd.set_local_path("pff", folder)`` or ``FOOTDATA_PFF_PATH``. Files
are found by game id anywhere under that folder (both the original layout and the
Feb 2025 per-game subfolders): ``{id}.jsonl.bz2`` tracking, plus metadata and roster
``{id}.json`` files in folders whose names contain "metadata" / "roster". A missing
metadata or roster file is derived from the game's event data.

kloppy reads a whole tracking file into memory (``readlines``). To bound memory,
footdata first streams the ``.bz2`` and splits its lines by period (a plain line
filter, not a parser), then lets kloppy parse one period at a time.
"""

from __future__ import annotations

import bz2
import gzip
import json
import os
import re
import shutil
import warnings
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
from kloppy import pff

from footdata import cache
from footdata.adapters import _kloppy
from footdata.adapters.base import Adapter, lineups_frame, matches_frame
from footdata.catalog import SeasonEntry
from footdata.errors import NotAvailableError
from footdata.ids import make_id

ENV_PATH = "FOOTDATA_PFF_PATH"
_PFF_GROUPS = {
    **dict.fromkeys(["GK"], "GK"),
    **dict.fromkeys(["CB", "LCB", "RCB", "LB", "RB", "LWB", "RWB", "D"], "DEF"),
    **dict.fromkeys(["DM", "CM", "AM", "LM", "RM", "M"], "MID"),
    **dict.fromkeys(["LW", "RW", "CF", "ST", "F"], "FWD"),
}
_PERIOD = re.compile(rb'"period"\s*:\s*(\d+|null)')

_SIGN_UP = (
    "PFF FC data is not downloaded by footdata (free, but sign-up required). "
    "Request the FIFA World Cup 2022 dataset from PFF FC / Gradient Sports "
    "(https://www.blog.fc.pff.com/), download it, then call "
    'fd.set_local_path("pff", "/path/to/folder") or set FOOTDATA_PFF_PATH.'
)


class PffAdapter(Adapter):
    key = "pff"
    version = 3  # v2: lineups; v3: extra-time coordinates (kloppy flip on a centred pitch)

    # -- locating files ------------------------------------------------------------
    def root(self) -> Path:
        local = cache.local_path(self.key)
        if local is None and os.environ.get(ENV_PATH):
            local = Path(os.environ[ENV_PATH]).expanduser()
        if local is None or not local.is_dir():
            raise NotAvailableError(_SIGN_UP)
        return local

    def _find(self, game_id: str, kind: str) -> Path:
        root = self.root()
        if kind == "tracking":
            hits = [*root.rglob(f"{game_id}.jsonl.bz2"), *root.rglob(f"pff_{game_id}.jsonl.bz2")]
        else:
            hits = [
                p
                for p in [*root.rglob(f"{game_id}.json"), *root.rglob(f"pff_{kind}_{game_id}.json")]
                if kind in str(p.relative_to(root)).lower()
            ]
        if not hits:
            raise NotAvailableError(f"PFF: no {kind} file for game {game_id} under {root}")
        return min(hits, key=lambda p: _version_rank(p, root))

    def _ids(self, kind: str, suffix: str) -> set[str]:
        root = self.root()
        return {
            p.name[: -len(suffix)].removeprefix("pff_").removeprefix(f"pff_{kind}_")
            for p in root.rglob(f"*{suffix}")
            if kind in str(p.relative_to(root)).lower() and p.name[0].isdigit()
        }

    def metadata_path(self, game_id: str) -> Path:
        """The game's metadata file, or one derived from PFF's own files if it's missing.

        Some games ship without ``Metadata/{id}.json``. Its content is then rebuilt from the
        same game's ``Event Data/{id}.json`` (``stadiumMetadata``: pitch size and starting
        side; ``gameEvents``: team ids, names, home flag) with the frame rate measured from
        the tracking file. Checked identical to the real metadata on every game that has
        both. The derived file lives in footdata's cache, never in your PFF folder.
        """
        try:
            return self._find(game_id, "metadata")
        except NotAvailableError:
            pass
        target = cache.cache_dir() / "raw" / self.key / "derived-metadata" / f"{game_id}.json"
        if not target.exists():
            derived = derive_metadata(
                game_id, self._find(game_id, "event"), self._find(game_id, "tracking")
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(derived, indent=1), encoding="utf-8")
        return target

    def roster_path(self, game_id: str) -> Path:
        """The game's roster file, or one derived from PFF's event data if it's missing.

        Some games ship without ``Rosters/{id}.json`` (e.g. Morocco v Croatia, 3820), and
        kloppy can't name tracked players without it. The roster is then rebuilt from the
        same game's ``Event Data/{id}.json``: every player who was on the pitch appears in
        its ``homePlayers`` / ``awayPlayers`` lists (id, shirt number, position), names come
        from the events' ``...PlayerId`` / ``...PlayerName`` pairs, and starters are the
        players on the pitch at the first event. Unused substitutes are missing (they never
        appear in tracking either). Checked against the real roster on all 17 games of the
        2022 download with both files: ids, shirt numbers, teams and starters identical;
        names differ only in accents (e.g. "Álvaro Morata" vs "Alvaro Morata"); older
        event files carry no position, so it is ``None``. The derived file lives in
        footdata's cache, never in your PFF folder.
        """
        try:
            return self._find(game_id, "roster")
        except NotAvailableError:
            pass
        target = cache.cache_dir() / "raw" / self.key / "derived-roster" / f"{game_id}.json"
        if not target.exists():
            derived = derive_roster(game_id, self._find(game_id, "event"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(derived, indent=1), encoding="utf-8")
        return target

    # -- contract ------------------------------------------------------------------
    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        rows: list[dict[str, object]] = []
        derivable = self._ids("event", ".json") & self._ids("tracking", ".jsonl.bz2")
        skipped: list[str] = []
        for game_id in sorted(self._ids("metadata", ".json") | derivable):
            try:
                path = self.metadata_path(game_id)
            except NotAvailableError:
                skipped.append(game_id)  # e.g. only an event file older than stadiumMetadata
                continue
            meta = json.loads(path.read_text(encoding="utf-8"))
            meta = meta[0] if isinstance(meta, list) else meta
            rows.append(
                {
                    "match_id": make_id(self.key, meta["id"]),
                    "date": meta.get("date"),
                    "home_team": meta["homeTeam"]["name"],
                    "away_team": meta["awayTeam"]["name"],
                    "competition": entry.competition,
                    "season": entry.season,
                    "home_team_id": make_id(self.key, meta["homeTeam"]["id"]),
                    "away_team_id": make_id(self.key, meta["awayTeam"]["id"]),
                    # no score in the fixture metadata; re-check with real PFF data
                }
            )
        if skipped:
            warnings.warn(
                f"PFF: {len(skipped)} game(s) skipped, no metadata and none derivable "
                f"(event data too old or missing): {', '.join(skipped)}",
                stacklevel=2,
            )
        if not rows:
            raise NotAvailableError(f"PFF: no metadata files found under {self.root()}")
        return matches_frame(rows)

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        raise NotAvailableError("kloppy has no parser for PFF FC event data")

    def load_lineups(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        meta = json.loads(self.metadata_path(match_id).read_text(encoding="utf-8"))
        meta = meta[0] if isinstance(meta, list) else meta
        sides = {str(meta["homeTeam"]["id"]): "home", str(meta["awayTeam"]["id"]): "away"}
        roster = json.loads(self.roster_path(match_id).read_text(encoding="utf-8"))
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, match_id),
                "team_id": make_id(self.key, p["team"]["id"]),
                "team_name": p["team"].get("name"),
                "side": sides.get(str(p["team"]["id"])),
                "player_id": make_id(self.key, p["player"]["id"]),
                "player_name": p["player"].get("nickname"),
                "jersey_no": int(p["shirtNumber"]) if p.get("shirtNumber") else None,
                "is_starter": bool(p.get("started")),
                "position": p.get("positionGroupType"),
                "position_group": _PFF_GROUPS.get(str(p.get("positionGroupType"))),
            }
            for p in roster
        ]
        return lineups_frame(rows, self.key)

    def load_tracking(self, entry: SeasonEntry, match_id: str) -> Iterator[pd.DataFrame]:
        meta = self.metadata_path(match_id)
        roster = self.roster_path(match_id)
        split_dir = cache.cache_dir() / "raw" / self.key / "split" / match_id
        try:
            for period, period_file in split_by_period(self._find(match_id, "tracking"), split_dir):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    # PFF's own pitch-centred metres: kloppy 3.19 turns extra time round
                    # by negating x and y, which is only right on a centred pitch (in its
                    # default 0-1 system the frames land a pitch length away)
                    dataset = pff.load_tracking(
                        meta_data=str(meta),
                        roster_meta_data=str(roster),
                        raw_data=str(period_file),
                        coordinates="pff",
                    )
                for chunk in _kloppy.tracking_chunks(
                    _kloppy.to_canonical_tracking(dataset), self.key, match_id
                ):
                    # drop the anchor frames borrowed from other periods
                    part = chunk[chunk["period"] == period].reset_index(drop=True)
                    part.attrs = chunk.attrs
                    yield part
        finally:
            shutil.rmtree(split_dir, ignore_errors=True)


def split_by_period(tracking: Path, out_dir: Path) -> list[tuple[int, Path]]:
    """Stream a PFF ``.jsonl.bz2`` and write one gzip file per period (lines unchanged).

    kloppy infers orientation from the first frame of period 1 (and, in extra time,
    of period 3), so each period's file is prefixed with those "anchor" lines; the
    caller keeps only the target period's rows. Lines without a period (pre-match,
    breaks) are skipped. gzip level 1 keeps this fast; kloppy reads ``.gz`` itself.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[int, gzip.GzipFile] = {}
    anchors: dict[int, bytes] = {}
    try:
        with bz2.open(tracking, "rb") as src:
            for raw in src:
                m = _PERIOD.search(raw)
                if m is None or m.group(1) == b"null":
                    continue
                line = raw if raw.endswith(b"\n") else raw + b"\n"
                period = int(m.group(1))
                if period in (1, 3) and period not in anchors:
                    anchors[period] = line
                if period not in outputs:
                    out = gzip.open(  # noqa: SIM115 - closed in finally
                        out_dir / f"period={period}.jsonl.gz", "wb", compresslevel=1
                    )
                    if period != 1 and 1 in anchors:
                        out.write(anchors[1])
                    if period > 3 and 3 in anchors:
                        out.write(anchors[3])
                    outputs[period] = out
                outputs[period].write(line)
    finally:
        for f in outputs.values():
            f.close()
    return [(p, out_dir / f"period={p}.jsonl.gz") for p in sorted(outputs)]


def measure_fps(tracking: Path, frames: int = 4000) -> float:
    """Frame rate from the tracking file itself: frame numbers over elapsed time."""
    points: list[tuple[int, float]] = []
    with bz2.open(tracking, "rt") as src:
        for line in src:
            d = json.loads(line)
            if d.get("period") == 1 and d.get("periodElapsedTime") is not None:
                points.append((int(d["frameNum"]), float(d["periodElapsedTime"])))
                if len(points) >= frames:
                    break
    if len(points) < 2 or points[-1][1] <= points[0][1]:
        raise NotAvailableError(f"PFF: can't measure the frame rate of {tracking.name}")
    (f0, t0), (f1, t1) = points[0], points[-1]
    return round((f1 - f0) / (t1 - t0), 2)


def derive_metadata(game_id: str, events: Path, tracking: Path) -> list[dict[str, object]]:
    """kloppy-style metadata for a game PFF shipped without a Metadata file."""
    data = json.loads(events.read_text(encoding="utf-8"))
    stadium = next((e["stadiumMetadata"] for e in data if e.get("stadiumMetadata")), None)
    if stadium is None:
        raise NotAvailableError(
            f"PFF: {events.relative_to(events.parents[1])} has no stadiumMetadata "
            "(added by PFF on 1 May 2025); can't derive the missing metadata"
        )
    teams: dict[str, dict[str, str]] = {}
    for event in data:
        ge = event.get("gameEvents") or {}
        if ge.get("teamId") is not None and ge.get("homeTeam") is not None:
            teams["home" if ge["homeTeam"] else "away"] = {
                "id": str(ge["teamId"]),
                "name": ge["teamName"],
            }
        if len(teams) == 2:
            break
    if len(teams) != 2:
        raise NotAvailableError(f"PFF: can't tell home/away teams from {events.name}")
    return [
        {
            "id": str(game_id),
            "date": None,
            "week": None,
            "fps": measure_fps(tracking),
            "homeTeam": teams["home"],
            "awayTeam": teams["away"],
            "homeTeamStartLeft": stadium.get("homeTeamStartLeft"),
            "homeTeamStartLeftExtraTime": stadium.get("homeTeamStartLeftExtraTime"),
            "stadium": {
                "id": str(stadium.get("stadiumId")),
                "name": stadium.get("stadiumName"),
                "pitches": [{"length": stadium["pitchLength"], "width": stadium["pitchWidth"]}],
            },
            "_footdata": (
                f"Derived by footdata: PFF shipped no Metadata/{game_id}.json. Teams, pitch "
                f"and starting side from Event Data/{game_id}.json; fps measured from tracking."
            ),
        }
    ]


def derive_roster(game_id: str, events: Path) -> list[dict[str, object]]:
    """kloppy-style roster for a game PFF shipped without a Rosters file (see
    :meth:`PffAdapter.roster_path`)."""
    data = json.loads(events.read_text(encoding="utf-8"))
    sides = ("homePlayers", "awayPlayers")
    if not any(e.get(side) for e in data for side in sides):
        raise NotAvailableError(
            f"PFF: {events.name} lists no players on the pitch; can't derive the missing roster"
        )
    # Each side's team: the team its players act for (gameEvents playerId + teamId). This
    # also works for older event files without the homeTeam flag.
    acts: dict[str, str] = {}
    team_names: dict[str, str] = {}
    for e in data:
        ge = e.get("gameEvents") or {}
        if ge.get("playerId") is not None and ge.get("teamId") is not None:
            acts[str(ge["playerId"])] = str(ge["teamId"])
            team_names[str(ge["teamId"])] = str(ge.get("teamName"))
    votes: dict[str, dict[str, int]] = {side: {} for side in sides}
    for e in data:
        for side in sides:
            for p in e.get(side) or []:
                team = acts.get(str(p["playerId"]))
                if team is not None:
                    votes[side][team] = votes[side].get(team, 0) + 1
    if not all(votes.values()):
        raise NotAvailableError(f"PFF: can't tell which team is which side in {events.name}")
    teams = {side: max(v.items(), key=lambda kv: kv[1])[0] for side, v in votes.items()}
    if teams["homePlayers"] == teams["awayPlayers"]:
        raise NotAvailableError(f"PFF: home and away players look like one team in {events.name}")

    # Names from every player id / name pair: playerId, passerPlayerId, playerOnId, ...
    names: dict[str, str] = {}
    for e in data:
        for block in (e.get("gameEvents") or {}, e.get("possessionEvents") or {}):
            for key, value in block.items():
                if value is None or not key.endswith("Id") or "layer" not in key:
                    continue
                name = block.get(key[:-2] + "Name")
                if name:
                    names.setdefault(str(value), name)

    roster: dict[str, dict[str, object]] = {}
    starters: set[str] | None = None
    for e in data:
        on_pitch = [(side, p) for side in sides for p in e.get(side) or []]
        if on_pitch and starters is None:
            starters = {str(p["playerId"]) for _, p in on_pitch}
        for side, p in on_pitch:
            pid = str(p["playerId"])
            if pid not in roster:
                roster[pid] = {
                    "player": {"id": pid, "nickname": names.get(pid)},
                    "positionGroupType": p.get("positionGroupType"),
                    "shirtNumber": str(p["jerseyNum"]),
                    "started": pid in (starters or set()),
                    "team": {"id": teams[side], "name": team_names.get(teams[side])},
                }
    return list(roster.values())


def _version_rank(path: Path, root: Path) -> tuple[int, float]:
    """Prefer the current file: fewest folders deep, then the newest dated snapshot folder.

    PFF downloads can contain older versions of event files in dated subfolders such as
    ``Event Data/March 14, 2025/``; the top-level file is the current one.
    """
    from datetime import datetime

    parts = path.relative_to(root).parts
    newest = 0.0
    for part in parts[:-1]:
        try:
            newest = max(newest, datetime.strptime(part, "%B %d, %Y").timestamp())
        except ValueError:
            continue
    return len(parts), -newest
