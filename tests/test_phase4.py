"""Phase 4: FIFA post-match summary reports (World Cup 2022), offline.

The PDF fixture is synthetic (``tests/fixtures/fifa/make_fixture.py``): FIFA's terms
forbid redistributing its reports. Parser tests that need no PDF engine build words by
hand; the rest skip without the optional extra ``footdata[pdf]``.
"""

from __future__ import annotations

import builtins
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import footdata as fd
from footdata import cache, fifa_report, pdf, schema
from footdata.adapters.fifa import FifaAdapter
from footdata.catalog import SeasonEntry, load_catalog
from footdata.errors import FootdataError, NotAvailableError, SchemaError
from footdata.pdf import Word

FIXTURES = Path(__file__).parent / "fixtures"
REPORT = FIXTURES / "fifa" / "data" / "report.pdf"
HAS_PDFIUM = True
try:
    import pypdfium2  # noqa: F401
except ImportError:  # pragma: no cover
    HAS_PDFIUM = False
needs_pdf = pytest.mark.skipif(not HAS_PDFIUM, reason="needs the extra footdata[pdf]")

FIXTURE = {
    "match_no": 7,
    "date": "2022-12-01",
    "stage": "Group Z",
    "home": "Northland",
    "away": "Southland",
    "home_code": "NTH",
    "away_code": "STH",
    "home_score": 2,
    "away_score": 1,
    "path": "data/report.pdf",
}


def _adapter(fixture: dict[str, Any] = FIXTURE) -> tuple[FifaAdapter, SeasonEntry]:
    cache.set_local_path("fifa", FIXTURES / "fifa")
    kinds = ("shots", "team_stats", "team_metrics", "player_metrics", "lineups")
    entry = SeasonEntry("fifa", "FIFA World Cup", "2022", kinds, 1, "", {"fixtures": [fixture]})
    return FifaAdapter(load_catalog().source("fifa")), entry


def _w(text: str, x0: float, top: float, page: int = 1, size: float = 12.0) -> Word:
    return Word(page, x0, x0 + 6 * len(text), top, top + size, text, size)


# -- catalogue -----------------------------------------------------------------------------
def test_catalog_lists_64_world_cup_2022_reports() -> None:
    avail = fd.available("fifa")
    assert avail[["competition", "season", "matches"]].values.tolist() == [
        ["FIFA World Cup", "2022", 64]
    ]
    m = fd.matches("fifa", "World Cup", "2022")
    assert len(m) == 64 and m["match_id"].is_unique
    assert m["match_id"].iloc[0] == "fifa:wc2022-m01"
    entry = load_catalog().source("fifa").seasons[0]
    fixtures = entry.ids["fixtures"]
    assert sorted(f["match_no"] for f in fixtures) == list(range(1, 65))
    assert len({f["path"] for f in fixtures}) == 64
    assert all(len(f[k]) == 3 for f in fixtures for k in ("home_code", "away_code"))
    assert m["home_penalties"].notna().sum() == 5  # JPN-CRO, MAR-ESP, CRO-BRA, NED-ARG, final
    final = m[m["match_id"] == "fifa:wc2022-m64"].iloc[0]
    assert (final["home_team_id"], final["home_score"], final["home_penalties"]) == (
        "fifa:ARG",
        3,
        4,
    )


def test_url_path_escapes_spaces() -> None:
    assert cache._url_path("w/M01 QAT v ECU 1.1.pdf") == "w/M01%20QAT%20v%20ECU%201.1.pdf"


# -- parser without a PDF engine -------------------------------------------------------------
def test_number_and_names() -> None:
    assert fifa_report.number("54%") == 54.0
    assert fifa_report.number("1,234") == 1234.0
    assert fifa_report.number("1.41s") == 1.41
    assert fifa_report.number("-") is None
    assert fifa_report.split_name(["MBAPPEKylian"]) == "MBAPPE Kylian"
    assert fifa_report.split_name(["DE", "LA", "CRUZ", "Juan"]) == "DE LA CRUZ Juan"


def test_cover_from_words() -> None:
    ws = [
        _w("Northland", 54, 231, size=48),
        _w("2", 300, 231, size=48),
        _w("-", 330, 231, size=48),
        _w("1", 360, 231, size=48),
        _w("Southland", 400, 231, size=48),
        *[_w(t, x, 322) for t, x in (("Final", 55), ("-", 110), ("Match", 130), ("64", 190))],
        _w("18", 54, 350),
        _w("December", 80, 350),
        _w("2022", 160, 350),
        _w("18:00", 54, 376),
        _w("Kick", 100, 376),
        _w("Off", 140, 376),
        _w("Lusail", 55, 404),
        _w("Stadium", 110, 404),
    ]
    c = fifa_report.parse_cover(ws)
    assert (c.home, c.home_score, c.away_score, c.away) == ("Northland", 2, 1, "Southland")
    assert (c.stage, c.match_no, c.date, c.kick_off) == ("Final", 64, "18 December 2022", "18:00")
    with pytest.raises(SchemaError, match="cover"):
        fifa_report.parse_cover(ws[5:])


def test_page_title_names_the_team() -> None:
    sides = {"Morocco": "home", "Croatia": "away"}
    ws = [_w("Physical", 13, 35, 5), _w("Data", 90, 35, 5), _w("Morocco", 790, 36, 5)]
    assert fifa_report.page_title(ws, sides) == ("Physical Data", "Morocco")
    both = [_w("Morocco", 13, 35, 4), _w("Phases", 100, 35, 4), _w("Croatia", 700, 35, 4)]
    assert fifa_report.page_title(both, sides) == ("Phases", None)


def test_every_attempt_outcome_is_canonical() -> None:
    allowed = set(schema.SHOT_OUTCOMES) | {None}
    assert set(fifa_report.SHOT_OUTCOMES.values()) <= allowed
    key = fifa_report._vocab("Incomplete Player On-Ball Error")
    assert fifa_report._OUTCOME_BY_KEY[key] is None


# -- the synthetic PDF -----------------------------------------------------------------------
@needs_pdf
def test_pdf_words_join_letters_and_split_words() -> None:
    texts = [w.text for w in pdf.words(REPORT, [1])]
    assert texts[:5] == ["Northland", "2", "-", "1", "Southland"]
    assert pdf.page_count(REPORT) == 5


@needs_pdf
def test_parse_synthetic_report() -> None:
    rep = fifa_report.parse(pdf.words(REPORT))
    c = rep.cover
    assert (c.match_no, c.stage, c.stadium) == (7, "Group Z", "Test Stadium")
    assert rep.skipped == []
    assert len(rep.lineups) == 11
    lou = next(p for p in rep.lineups if p["jersey_no"] == 10)
    assert (lou["player_name"], lou["position_group"], lou["is_starter"]) == (
        "McLEAN Lou",
        "MID",
        True,
    )
    ann = next(p for p in rep.lineups if p["jersey_no"] == 9 and p["side"] == "home")
    assert (ann["player_name"], ann["minutes"]) == ("NORTH Ann", ["12'", "67'", "70'"])
    away = [p["player_name"] for p in rep.lineups if p["side"] == "away"]
    assert "DE LA CRUZ Juan" in away  # mirrored right-hand column
    assert [s["outcome"] for s in rep.shots] == ["goal", "off_target", "blocked", "goal", "saved"]
    assert [s["situation"] for s in rep.shots] == [None, None, "corner", "penalty", None]
    team = {(r["side"], r["metric"], r["split"]): r["value"] for r in rep.team_rows}
    assert team[("home", "Attempts at Goal", "On Target")] == 3
    assert team[("away", "Total Distance Covered", None)] == 108.2
    assert team[("home", "Possession", "In Contest")] == 10.0
    ann = {
        (r["metric"], r["split"]): r["value"]
        for r in rep.player_rows
        if r["jersey_no"] == 9 and r["section"] == "Physical Data"
    }
    assert ann[("Total Distance", None)] == 9307.8
    assert ann[("Distance", "Zone 5: 25+ km/h")] == 250.0
    assert ann[("Top Speed", None)] == 33.9


@needs_pdf
def test_changed_grid_layout_names_the_page() -> None:
    ws = [w for w in pdf.words(REPORT) if not (w.page == 5 and w.text == "Sprints")]
    with pytest.raises(SchemaError, match="page 5"):
        fifa_report.parse(ws)


@needs_pdf
def test_unknown_attempt_outcome_raises() -> None:
    ws = [
        Word(w.page, w.x0, w.x1, w.top, w.bottom, "Mystery", w.size)
        if (w.page, w.text) == (4, "Incomplete")
        else w
        for w in pdf.words(REPORT)
    ]
    with pytest.raises(SchemaError, match="unknown attempt outcome"):
        fifa_report.parse(ws)


# -- adapter ---------------------------------------------------------------------------------
@needs_pdf
def test_adapter_kinds_are_canonical() -> None:
    adapter, entry = _adapter()
    mid = "wc2022-m07"
    for kind in ("shots", "team_stats", "team_metrics", "player_metrics", "lineups"):
        df = adapter.load(kind, entry, mid)
        schema.validate(df, kind)
        assert (df["source"] == "fifa").all()
    shots = adapter.load("shots", entry, mid)
    assert shots["player_id"].tolist()[0] == "fifa:NTH-9"
    assert shots["period"].isna().all() and shots["xg"].isna().all()
    assert json.loads(shots["extra"].iloc[2])["fifa_outcome"] == "Incomplete Blocked"
    ts = adapter.load("team_stats", entry, mid)
    assert ts[["team_id", "goals", "shots", "shots_on_target"]].values.tolist() == [
        ["fifa:NTH", 2, 5, 3],
        ["fifa:STH", 1, 4, 2],
    ]
    assert json.loads(ts["extra"].iloc[0])["Possession"] == 40.0
    pm = adapter.load("player_metrics", entry, mid)
    assert set(pm["unit"].dropna().astype(str)) <= set(schema.UNITS)
    lu = adapter.load("lineups", entry, mid)
    assert lu.loc[lu["jersey_no"] == 19, "player_id"].item() == "fifa:NTH-19"


@needs_pdf
def test_team_stats_dtypes_match_other_sources() -> None:
    adapter, entry = _adapter()
    fifa = adapter.load("team_stats", entry, "wc2022-m07")
    cache.set_local_path("footballdata", FIXTURES / "footballdata")
    other = fd.load("football-data", "EPL", "2017/18", kind="team_stats", match_ids="all")
    assert list(fifa.columns) == list(other.columns)
    assert fifa.drop(columns="source").dtypes.equals(other.drop(columns="source").dtypes)


@needs_pdf
def test_cover_must_match_the_catalogue() -> None:
    adapter, entry = _adapter({**FIXTURE, "home_score": 3})
    with pytest.raises(SchemaError, match="catalogue expects"):
        adapter.load("team_stats", entry, "wc2022-m07")


def test_events_not_available() -> None:
    adapter, entry = _adapter()
    with pytest.raises(NotAvailableError, match="no event data"):
        adapter.load_events(entry, "wc2022-m07")
    with pytest.raises(NotAvailableError):
        fd.load("fifa", "World Cup", "2022", kind="events", match_ids=["wc2022-m07"])


def test_install_hint_without_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def no_pdfium(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("pypdfium2"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pdfium)
    with pytest.raises(FootdataError, match=r"footdata\[pdf\]"):
        pdf.words(REPORT)


def test_metric_kinds_in_schema() -> None:
    for kind in ("team_metrics", "player_metrics"):
        empty = schema.empty(kind)
        schema.validate(empty, kind)
        assert str(empty["unit"].dtype) == "category"
    assert isinstance(schema.empty("player_metrics"), pd.DataFrame)
