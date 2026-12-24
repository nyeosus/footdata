"""Source adapters and their registry."""

from __future__ import annotations

from footdata.adapters.base import Adapter
from footdata.adapters.fifa import FifaAdapter
from footdata.adapters.footballdata import FootballDataAdapter
from footdata.adapters.idsse import IdsseAdapter
from footdata.adapters.impect import ImpectAdapter
from footdata.adapters.metrica import MetricaAdapter
from footdata.adapters.openfootball import OpenFootballAdapter
from footdata.adapters.pff import PffAdapter
from footdata.adapters.statsbomb import StatsBombAdapter
from footdata.adapters.understat import UnderstatAdapter
from footdata.adapters.wyscout import WyscoutAdapter
from footdata.catalog import load_catalog

ADAPTERS: dict[str, type[Adapter]] = {
    a.key: a
    for a in (
        StatsBombAdapter,
        WyscoutAdapter,
        ImpectAdapter,
        IdsseAdapter,
        MetricaAdapter,
        PffAdapter,
        FootballDataAdapter,
        OpenFootballAdapter,
        UnderstatAdapter,
        FifaAdapter,
    )
}


def get_adapter(source: str) -> Adapter:
    info = load_catalog().source(source)  # raises a helpful error for unknown sources
    return ADAPTERS[info.key](info)


__all__ = ["ADAPTERS", "Adapter", "get_adapter"]
