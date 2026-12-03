"""Namespaced identifiers.

Every id footdata returns is prefixed with its source, e.g. ``"statsbomb:3788741"``.
Cross-provider mapping arrives in phase 5; until then this module only builds and
splits namespaced ids.
"""

from __future__ import annotations


def make_id(source: str, raw: object) -> str:
    """Return ``"{source}:{raw}"``."""
    return f"{source}:{raw}"


def split_id(namespaced: str) -> tuple[str, str]:
    """Split ``"statsbomb:123"`` into ``("statsbomb", "123")``."""
    source, sep, raw = namespaced.partition(":")
    if not sep or not source or not raw:
        raise ValueError(f"Not a namespaced id: {namespaced!r} (expected 'source:id')")
    return source, raw


def raw_id(namespaced_or_raw: str | int, source: str) -> str:
    """Accept either a namespaced id for ``source`` or a bare provider id; return the bare id."""
    value = str(namespaced_or_raw)
    if ":" in value:
        src, raw = split_id(value)
        if src != source:
            raise ValueError(f"Id {value!r} belongs to source {src!r}, not {source!r}")
        return raw
    return value
