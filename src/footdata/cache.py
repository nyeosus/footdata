"""On-disk cache: raw provider files and normalised Parquet, kept separately.

Layout under the cache dir::

    raw/{source}/{path as in the provider repo}
    normalised/s{SCHEMA_VERSION}-a{adapter version}/{source}/{kind}/{match}.parquet

Cache dir resolution: ``set_cache_dir()`` > ``$FOOTDATA_CACHE`` > ``~/.cache/footdata``.
A source can be pointed at an existing local copy of its repo with ``set_local_path()``;
files found there are used directly and never copied or downloaded.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import warnings
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from footdata.errors import FootdataError, NotAvailableError
from footdata.schema import SCHEMA_VERSION

_cache_dir_override: Path | None = None
_local_paths: dict[str, Path] = {}
_colab_warned = False

USER_AGENT = "footdata (python urllib)"
OFFLINE_ENV = "FOOTDATA_OFFLINE"


def set_cache_dir(path: str | os.PathLike[str] | None) -> None:
    """Use ``path`` as the cache dir for this session (``None`` restores the default)."""
    global _cache_dir_override, _colab_warned
    _cache_dir_override = Path(path).expanduser() if path is not None else None
    _colab_warned = False


def set_local_path(source: str, path: str | os.PathLike[str] | None) -> None:
    """Read ``source``'s raw files from a local clone of its repo (``None`` to undo).

    ``path`` is the repo root, e.g. a clone of statsbomb/open-data (containing ``data/``).
    """
    if path is None:
        _local_paths.pop(source, None)
        return
    root = Path(path).expanduser()
    if not root.is_dir():
        raise FootdataError(f"Local path for {source!r} does not exist: {root}")
    _local_paths[source] = root


def cache_dir() -> Path:
    if _cache_dir_override is not None:
        root = _cache_dir_override
    elif env := os.environ.get("FOOTDATA_CACHE"):
        root = Path(env).expanduser()
    else:
        root = Path.home() / ".cache" / "footdata"
    _maybe_warn_colab(root)
    return root


def _maybe_warn_colab(root: Path) -> None:
    global _colab_warned
    if _colab_warned or "google.colab" not in sys.modules:
        return
    _colab_warned = True
    if not str(root.resolve()).startswith("/content/drive"):
        warnings.warn(
            f"footdata cache is at {root}, which Colab wipes when the runtime resets. "
            "Mount Google Drive and call fd.set_cache_dir('/content/drive/MyDrive/footdata') "
            "to keep downloads between sessions.",
            stacklevel=3,
        )


def is_stale(path: Path, max_age_s: float | None, not_before: float | None = None) -> bool:
    """Whether ``path`` is older than ``max_age_s`` or was written before ``not_before``."""
    written = path.stat().st_mtime
    if max_age_s is not None and time.time() - written > max_age_s:
        return True
    return not_before is not None and written < not_before


def fetch(
    source: str,
    relpath: str,
    base_url: str,
    *,
    optional: bool = False,
    max_age_s: float | None = None,
    not_before: float | None = None,
) -> Path | None:
    """Return a local path to ``relpath`` of ``source``, downloading it if needed.

    Looks in the local-path override first, then the raw cache, then downloads
    ``base_url + relpath``. With ``optional=True`` a missing remote file (HTTP 404)
    returns ``None`` instead of raising. A cached copy is re-downloaded when it is older
    than ``max_age_s`` (files of a season still being played) or was written before
    ``not_before`` (Unix time: a copy taken before its season ended); if the refresh
    fails, the cached copy is used with a warning.
    """
    if source in _local_paths:
        local = _local_paths[source] / relpath
        if local.exists():
            return local
    target = cache_dir() / "raw" / source / relpath
    if target.exists():
        if not is_stale(target, max_age_s, not_before) or os.environ.get(OFFLINE_ENV):
            return target
        # The remote file has changed: a partial download of the old one can't be resumed.
        _part_path(target).unlink(missing_ok=True)
        try:
            _download(base_url + _url_path(relpath), target)
        except (urllib.error.URLError, OSError) as exc:
            warnings.warn(
                f"{source}: could not refresh {relpath} ({exc}); using the cached copy",
                stacklevel=2,
            )
        return target
    if os.environ.get(OFFLINE_ENV):
        raise FootdataError(
            f"{source}/{relpath} is not cached and {OFFLINE_ENV} is set; refusing to download"
        )
    url = base_url + _url_path(relpath)
    try:
        _download(url, target)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            if optional:
                return None
            raise NotAvailableError(f"{source}: {relpath} not found at {url}") from exc
        raise FootdataError(f"{source}: HTTP {exc.code} downloading {url}") from exc
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise FootdataError(
            f"{source}: could not download {url}: {reason}. Re-run to resume the download."
        ) from exc
    return target


def _url_path(relpath: str) -> str:
    """``relpath`` as it goes in a URL: spaces escaped (FIFA's "M01 QAT v ECU ....pdf")."""
    return relpath.replace(" ", "%20")


DOWNLOAD_RETRIES = 3
_CHUNK = 1 << 20  # 1 MiB
_PROGRESS_MIN_BYTES = 50 << 20  # show progress for files over 50 MB


def _part_path(target: Path) -> Path:
    return target.with_name(f".{target.name}.part")


def _download(url: str, target: Path) -> None:
    """Download ``url`` to ``target`` atomically, resuming a partial ``.part`` file.

    Large files (e.g. 372 MB IDSSE tracking XML) can stall mid-transfer; each retry
    continues from the bytes already on disk with an HTTP Range request.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    part = _part_path(target)
    for attempt in range(1, DOWNLOAD_RETRIES + 1):
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                resumed = have and resp.status == 206
                total = int(resp.headers.get("Content-Length") or 0) + (have if resumed else 0)
                with open(part, "ab" if resumed else "wb") as out:
                    done = have if resumed else 0
                    while block := resp.read(_CHUNK):
                        out.write(block)
                        done += len(block)
                        if total >= _PROGRESS_MIN_BYTES and (done >> 20) % 10 == 0:
                            print(
                                f"\r{target.name}: {done >> 20} / {total >> 20} MB",
                                end="",
                                file=sys.stderr,
                                flush=True,
                            )
            if total >= _PROGRESS_MIN_BYTES:
                print(file=sys.stderr)
            if total and done < total:
                # The server closed early without an error: never cache a truncated file.
                raise ConnectionError(f"incomplete download ({done} of {total} bytes)")
            os.chmod(part, 0o644)
            os.replace(part, target)
            return
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, OSError):
            if attempt == DOWNLOAD_RETRIES:
                raise


def normalised_path(source: str, kind: str, match: str, adapter_version: int) -> Path:
    safe_match = match.replace("/", "_").replace(":", "_")
    return (
        cache_dir()
        / "normalised"
        / f"s{SCHEMA_VERSION}-a{adapter_version}"
        / source
        / kind
        / f"{safe_match}.parquet"
    )


def read_normalised(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    return pd.read_parquet(path)


def write_normalised(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.part")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


# -- tracking ---------------------------------------------------------------------------
# One directory per match, one Parquet file per period, written in row groups as chunks
# arrive; a `_COMPLETE` marker is written last, so an interrupted parse is never served.
_FLOAT32_COLUMNS = ("x", "y", "z")  # timestamps stay float64: alignment needs exact times
_COMPLETE = "_COMPLETE"


def tracking_dir(source: str, match: str, adapter_version: int) -> Path:
    safe_match = match.replace("/", "_").replace(":", "_")
    return (
        cache_dir()
        / "normalised"
        / f"s{SCHEMA_VERSION}-a{adapter_version}"
        / source
        / "tracking"
        / safe_match
    )


def write_tracking(chunks: Iterable[pd.DataFrame], target: Path) -> int:
    """Stream canonical tracking chunks into ``target/period=<p>.parquet``; return row count."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    tmp = target.with_name(target.name + ".part")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    writers: dict[int, pq.ParquetWriter] = {}
    rows = 0
    meta: dict[str, object] = {}
    try:
        for chunk in chunks:
            meta = meta or dict(chunk.attrs)
            if chunk.empty:
                continue
            store = chunk.copy()
            for col in _FLOAT32_COLUMNS:
                store[col] = store[col].astype("float32")
            for period, part in store.groupby("period", observed=True):
                table = pa.Table.from_pandas(part, preserve_index=False)
                key = int(period)
                if key not in writers:
                    writers[key] = pq.ParquetWriter(tmp / f"period={key}.parquet", table.schema)
                writers[key].write_table(table.cast(writers[key].schema))
                rows += len(part)
    finally:
        for writer in writers.values():
            writer.close()
    (tmp / "meta.json").write_text(json.dumps(meta, ensure_ascii=False))
    (tmp / _COMPLETE).write_text(str(rows))
    if target.exists():
        shutil.rmtree(target)
    os.replace(tmp, target)
    return rows


def has_tracking(target: Path) -> bool:
    return (target / _COMPLETE).exists()


def read_tracking(
    target: Path,
    period: int | None = None,
    start_s: float | None = None,
    end_s: float | None = None,
) -> pd.DataFrame | None:
    """Read a window of cached tracking, using Parquet row-group statistics to skip data."""
    import pyarrow.parquet as pq

    if not has_tracking(target):
        return None
    files = sorted(target.glob("period=*.parquet"))
    if period is not None:
        files = [f for f in files if f.stem == f"period={period}"]
    filters: list[tuple[str, str, float]] = []
    if start_s is not None:
        filters.append(("timestamp_s", ">=", start_s))
    if end_s is not None:
        filters.append(("timestamp_s", "<=", end_s))
    parts = [pq.read_table(f, filters=filters or None).to_pandas() for f in files]
    parts = [p for p in parts if not p.empty]
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True)


def local_path(source: str) -> Path | None:
    """The folder set with ``set_local_path(source, ...)``, if any."""
    return _local_paths.get(source)


def tracking_meta(target: Path) -> dict[str, object]:
    """Match-level facts saved at normalisation (e.g. home/away team ids and names)."""
    path = target / "meta.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
