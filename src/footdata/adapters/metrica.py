"""Metrica Sports sample data (https://github.com/metrica-sports/sample-data).

Three anonymised matches at 25 fps. Games 1-2: tracking as two CSVs (home/away);
their events are CSV too, which kloppy can't parse. Game 3: EPTS tracking + JSON events.
The repository states no licence: personal, non-commercial use only.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator

import pandas as pd
from kloppy import metrica

from footdata.adapters import _kloppy
from footdata.adapters.base import Adapter, matches_frame
from footdata.catalog import SeasonEntry
from footdata.errors import NotAvailableError
from footdata.ids import make_id


class MetricaAdapter(Adapter):
    key = "metrica"
    version = 1

    def _fixture(self, entry: SeasonEntry, match_id: str) -> dict[str, str]:
        for f in entry.ids["fixtures"]:
            if str(f["id"]) == str(match_id):
                return {k: str(v) for k, v in f.items()}
        raise NotAvailableError(f"Metrica has no sample game {match_id!r} (games: 1, 2, 3)")

    def _path(self, game: str, name: str) -> str:
        return str(self.fetch(f"data/Sample_Game_{game}/Sample_Game_{game}_{name}"))

    def list_matches(self, entry: SeasonEntry) -> pd.DataFrame:
        rows: list[dict[str, object]] = [
            {
                "match_id": make_id(self.key, f["id"]),
                "date": f.get("date"),
                "home_team": f["home"],
                "away_team": f["away"],
                "competition": entry.competition,
                "season": entry.season,
                "home_team_id": make_id(self.key, "home"),
                "away_team_id": make_id(self.key, "away"),
            }
            for f in entry.ids["fixtures"]
        ]
        return matches_frame(rows)

    def load_events(self, entry: SeasonEntry, match_id: str) -> pd.DataFrame:
        if self._fixture(entry, match_id)["format"] != "epts":
            raise NotAvailableError(
                f"Metrica game {match_id} ships its events as CSV, which kloppy can't parse; "
                "events are available for game 3 only"
            )
        dataset = metrica.load_event(
            event_data=self._path(match_id, "events.json"),
            meta_data=self._path(match_id, "metadata.xml"),
        )
        return _kloppy.events_frame(_kloppy.to_canonical(dataset), self.key, match_id)

    def load_tracking(self, entry: SeasonEntry, match_id: str) -> Iterator[pd.DataFrame]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            if self._fixture(entry, match_id)["format"] == "epts":
                dataset = metrica.load_tracking_epts(
                    meta_data=self._path(match_id, "metadata.xml"),
                    raw_data=self._path(match_id, "tracking.txt"),
                )
            else:
                dataset = metrica.load_tracking_csv(
                    home_data=self._path(match_id, "RawTrackingData_Home_Team.csv"),
                    away_data=self._path(match_id, "RawTrackingData_Away_Team.csv"),
                )
        yield from _kloppy.tracking_chunks(
            _kloppy.to_canonical_tracking(dataset), self.key, match_id
        )
