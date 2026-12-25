"""Namespaced identifiers.

Every id footdata returns is prefixed with its source, e.g. ``"statsbomb:3788741"``.
This module builds and splits them and slugs names (``slug``); linking ids across
providers lives in ``footdata.links`` (phase 5).
"""

from __future__ import annotations

import re
import unicodedata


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


# Letters NFKD doesn't split into a base letter plus an accent.
_LETTERS = str.maketrans(
    {"ø": "o", "Ø": "o", "ł": "l", "Ł": "l", "ß": "ss", "æ": "ae", "Æ": "ae", "ı": "i", "đ": "d"}
)


def slug(name: str) -> str:
    """ASCII id part for sources without ids: ``"Nott'm Forest"`` -> ``"nott-m-forest"``,
    ``"Nürnberg"`` -> ``"nurnberg"``, ``"Kasımpaşa"`` -> ``"kasimpasa"``."""
    text = unicodedata.normalize("NFKD", name.translate(_LETTERS))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")
