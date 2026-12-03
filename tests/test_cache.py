from pathlib import Path

import pandas as pd
import pytest

from footdata import cache
from footdata.errors import FootdataError
from footdata.schema import SCHEMA_VERSION


def test_set_cache_dir_wins_over_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FOOTDATA_CACHE", str(tmp_path / "env"))
    cache.set_cache_dir(tmp_path / "explicit")
    assert cache.cache_dir() == tmp_path / "explicit"


def test_env_var_used_when_no_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache.set_cache_dir(None)
    monkeypatch.setenv("FOOTDATA_CACHE", str(tmp_path / "env"))
    assert cache.cache_dir() == tmp_path / "env"


def test_default_is_home_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    cache.set_cache_dir(None)
    assert cache.cache_dir() == Path.home() / ".cache" / "footdata"


def test_fetch_prefers_local_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True)
    (repo / "data" / "x.json").write_text("{}")
    cache.set_local_path("statsbomb", repo)
    assert cache.fetch("statsbomb", "data/x.json", "https://invalid/") == repo / "data" / "x.json"


def test_fetch_uses_raw_cache(isolated_cache: Path) -> None:
    target = isolated_cache / "raw" / "wyscout" / "a" / "b.json"
    target.parent.mkdir(parents=True)
    target.write_text("[]")
    assert cache.fetch("wyscout", "a/b.json", "https://invalid/") == target


def test_fetch_refuses_network_when_offline() -> None:
    with pytest.raises(FootdataError, match="FOOTDATA_OFFLINE"):
        cache.fetch("wyscout", "missing.json", "https://invalid/")


def test_set_local_path_must_exist(tmp_path: Path) -> None:
    with pytest.raises(FootdataError, match="does not exist"):
        cache.set_local_path("statsbomb", tmp_path / "nope")


def test_normalised_path_includes_versions(isolated_cache: Path) -> None:
    p = cache.normalised_path("statsbomb", "events", "statsbomb:123", adapter_version=2)
    assert p == (
        isolated_cache
        / "normalised"
        / f"s{SCHEMA_VERSION}-a2"
        / "statsbomb"
        / "events"
        / "statsbomb_123.parquet"
    )


def test_parquet_roundtrip(isolated_cache: Path) -> None:
    p = isolated_cache / "x.parquet"
    assert cache.read_normalised(p) is None
    cache.write_normalised(pd.DataFrame({"a": [1, 2]}), p)
    out = cache.read_normalised(p)
    assert out is not None and out["a"].tolist() == [1, 2]


def _tracking_chunk(period: int, start: float, n: int) -> pd.DataFrame:
    from footdata import schema

    rows = [
        {
            "match_id": "idsse:M1",
            "source": "idsse",
            "period": period,
            "frame": i,
            "timestamp_s": start + i * 0.04,
            "entity": "ball",
            "team_id": None,
            "player_id": None,
            "player_name": None,
            "jersey_no": None,
            "x": 50.0,
            "y": 30.0,
            "z": 0.1,
            "ball_state": "alive",
            "ball_owning_team_id": None,
        }
        for i in range(n)
    ]
    return schema.conform(pd.DataFrame(rows), "tracking", source="idsse")


def test_tracking_roundtrip_and_window(isolated_cache: Path) -> None:
    target = cache.tracking_dir("idsse", "idsse:M1", adapter_version=1)
    assert cache.read_tracking(target) is None
    chunks = [
        _tracking_chunk(1, 0.0, 100),
        _tracking_chunk(1, 4.0, 100),
        _tracking_chunk(2, 0.0, 50),
    ]
    assert cache.write_tracking(iter(chunks), target) == 250
    assert cache.has_tracking(target)
    assert sorted(p.name for p in target.glob("*.parquet")) == [
        "period=1.parquet",
        "period=2.parquet",
    ]
    full = cache.read_tracking(target)
    assert full is not None and len(full) == 250
    window = cache.read_tracking(target, period=1, start_s=1.0, end_s=2.0)
    assert window is not None and window["timestamp_s"].between(0.99, 2.01).all()
    assert len(window) in (25, 26)  # inclusive bounds; float32 storage may move the edge frame


def test_interrupted_tracking_write_is_not_served(isolated_cache: Path) -> None:
    target = cache.tracking_dir("idsse", "idsse:M2", adapter_version=1)

    def broken():  # type: ignore[no-untyped-def]
        yield _tracking_chunk(1, 0.0, 10)
        raise RuntimeError("parser crashed")

    with pytest.raises(RuntimeError):
        cache.write_tracking(broken(), target)
    assert not cache.has_tracking(target)
    assert cache.read_tracking(target) is None


def test_download_resumes_after_dropped_connection(tmp_path: Path) -> None:
    """A transfer cut halfway is resumed with an HTTP Range request (localhost only)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    payload = bytes(range(256)) * 4000  # ~1 MB
    calls: list[str | None] = []

    class Flaky(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            rng = self.headers.get("Range")
            calls.append(rng)
            start = int(rng.split("=")[1].rstrip("-")) if rng else 0
            body = payload[start:]
            self.send_response(206 if rng else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if len(calls) == 1:  # first attempt: send half, then drop the connection
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.connection.shutdown(2)
                return
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Flaky)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        target = tmp_path / "big.bin"
        cache._download(f"http://127.0.0.1:{server.server_port}/big.bin", target)
    finally:
        server.shutdown()
    assert target.read_bytes() == payload
    assert calls[0] is None and calls[1] is not None and calls[1].startswith("bytes=")
    assert not (tmp_path / ".big.bin.part").exists()
