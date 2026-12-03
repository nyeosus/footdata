from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from footdata import cache

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[Path]:
    """Every test gets an empty cache dir; non-network tests may not download."""
    monkeypatch.delenv("FOOTDATA_CACHE", raising=False)
    monkeypatch.delenv("FOOTDATA_PFF_PATH", raising=False)
    if request.node.get_closest_marker("network") is None:
        monkeypatch.setenv(cache.OFFLINE_ENV, "1")
    cache.set_cache_dir(tmp_path / "cache")
    yield tmp_path / "cache"
    cache.set_cache_dir(None)
    for source in list(cache._local_paths):
        cache.set_local_path(source, None)


@pytest.fixture
def fixture_sources() -> Iterator[None]:
    """Point every adapter at the trimmed sample repos in tests/fixtures/."""
    for source in ("statsbomb", "wyscout", "impect", "idsse", "metrica", "pff"):
        cache.set_local_path(source, FIXTURES / source)
    yield
