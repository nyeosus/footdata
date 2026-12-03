"""Public API tests (offline, against tests/fixtures/)."""

from __future__ import annotations

from pathlib import Path

import pytest

import footdata as fd
from footdata import schema
from footdata.adapters.impect import ImpectAdapter

pytestmark = pytest.mark.usefixtures("fixture_sources")


def test_available_lists_all_three_sources() -> None:
    df = fd.available()
    assert {"statsbomb", "wyscout", "impect"} <= set(df["source"])
    assert {"competition", "season", "kinds", "coverage", "licence"} <= set(df.columns)


def test_matches() -> None:
    df = fd.matches("statsbomb", "World Cup", "2018")
    assert df["match_id"].tolist() == ["statsbomb:7525"]


def test_load_requires_explicit_match_ids() -> None:
    with pytest.raises(fd.FootdataError, match="match_ids='all'"):
        fd.load("statsbomb", "World Cup", "2018")


def test_load_with_namespaced_and_bare_ids() -> None:
    a = fd.load("statsbomb", "World Cup", "2018", match_ids=["statsbomb:7525"])
    b = fd.load("statsbomb", "World Cup", 2018, match_ids=[7525])
    assert a.equals(b)


def test_load_rejects_ids_from_other_source() -> None:
    with pytest.raises(ValueError, match="belongs to source"):
        fd.load("statsbomb", "World Cup", "2018", match_ids=["wyscout:2057954"])


def test_load_rejects_unknown_match() -> None:
    with pytest.raises(fd.FootdataError, match="Not in statsbomb"):
        fd.load("statsbomb", "World Cup", "2018", match_ids=[999])


def test_load_attrs() -> None:
    df = fd.load("wyscout", "World Cup", "2018", match_ids="all")
    assert df.attrs["source"] == "wyscout"
    assert "CC BY 4.0" in df.attrs["licence"]
    assert df.attrs["schema_version"] == schema.SCHEMA_VERSION
    assert (df.attrs["competition"], df.attrs["season"]) == ("FIFA World Cup", "2018")


def test_switching_source_keeps_columns_and_dtypes() -> None:
    sb = fd.load("statsbomb", "World Cup", "2018", match_ids="all")
    wy = fd.load("wyscout", "World Cup", "2018", match_ids="all")
    assert list(sb.columns) == list(wy.columns)
    assert sb.dtypes.drop("source").equals(wy.dtypes.drop("source"))


def test_second_load_comes_from_normalised_cache(
    isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = fd.load("impect", "Bundesliga", "2023/24", match_ids="all")
    files = list((isolated_cache / "normalised").rglob("*.parquet"))
    assert len(files) == 1 and f"s{schema.SCHEMA_VERSION}-a{ImpectAdapter.version}" in str(files[0])

    def boom(*args: object) -> None:
        raise AssertionError("events were re-parsed instead of read from the cache")

    monkeypatch.setattr(ImpectAdapter, "load_events", boom)
    second = fd.load("impect", "Bundesliga", "2023/24", match_ids="all")
    assert first.equals(second)
    schema.validate(second, "events")


def test_kind_not_offered() -> None:
    with pytest.raises(fd.NotAvailableError, match="freeze_frames"):
        fd.load("wyscout", "World Cup", "2018", kind="freeze_frames", match_ids="all")


def test_freeze_frames_via_api() -> None:
    ff = fd.load("statsbomb", "World Cup", "2022", kind="freeze_frames", match_ids="all")
    schema.validate(ff, "freeze_frames")
    assert ff.attrs["kind"] == "freeze_frames"
