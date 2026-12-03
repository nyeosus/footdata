"""Expand the provider-specific ``extra`` JSON column into regular columns."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

import pandas as pd

from footdata.errors import FootdataError

_MISSING = object()


def _parse(value: Any) -> dict[str, Any] | None:
    if value is None or value is pd.NA or (isinstance(value, float) and pd.isna(value)):
        return None
    parsed = json.loads(value) if isinstance(value, str) else value
    return parsed if isinstance(parsed, dict) else None


def _get(obj: dict[str, Any] | None, path: list[str]) -> Any:
    cur: Any = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return _MISSING
        cur = cur[key]
    return cur


def _column(prefix: str, path: str) -> str:
    return prefix + path.replace(".", "_")


def expand_extra(
    df: pd.DataFrame,
    fields: Iterable[str] | None = None,
    prefix: str = "x_",
    max_level: int | None = None,
) -> pd.DataFrame:
    """Return ``df`` plus columns expanded from its ``extra`` JSON (``df`` is not modified).

    ``fields`` takes dotted paths such as ``["shot.statsbomb_xg", "pass.height.name"]`` and
    pulls only those keys (fast on big frames). Without ``fields`` everything is expanded
    with ``pandas.json_normalize`` (``max_level`` limits the nesting depth). New columns
    are named ``prefix`` + the path with dots replaced by underscores, e.g.
    ``x_shot_statsbomb_xg``. Missing keys and rows without ``extra`` give ``<NA>``; lists
    (e.g. Wyscout ``tags``) stay as lists. Works on frames mixing several sources.
    """
    if "extra" not in df.columns:
        raise FootdataError("expand_extra needs a frame with an 'extra' column (e.g. events)")
    parsed = [_parse(v) for v in df["extra"]]

    if fields is not None:
        paths = list(dict.fromkeys(fields))
        data: dict[str, list[Any]] = {}
        for path in paths:
            keys = path.split(".")
            values = [_get(obj, keys) for obj in parsed]
            data[_column(prefix, path)] = [None if v is _MISSING else v for v in values]
        new = pd.DataFrame(data, index=df.index)
    else:
        flat = pd.json_normalize([obj or {} for obj in parsed], max_level=max_level)
        flat.index = df.index
        flat.columns = [_column(prefix, str(c)) for c in flat.columns]
        new = flat

    clashes = sorted(set(new.columns) & set(df.columns))
    if clashes:
        raise FootdataError(
            f"expand_extra would overwrite existing columns {clashes}; pass a different prefix"
        )
    new = new.convert_dtypes()
    for col in new.columns:  # object columns (e.g. lists) keep None: make missing <NA>
        if new[col].dtype == object:
            new[col] = new[col].astype(object).where(new[col].notna(), pd.NA)
    out = df.copy()
    for col in new.columns:
        out[col] = new[col]
    return out
