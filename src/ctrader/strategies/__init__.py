"""Strategy registry: name -> class."""

from __future__ import annotations

from ctrader.strategies.base import Strategy
from ctrader.strategies.donchian import Donchian
from ctrader.strategies.ma_cross import MaCross
from ctrader.strategies.reference import BuyAndHold, EqualWeightHold

REGISTRY: dict[str, type[Strategy]] = {
    BuyAndHold.name: BuyAndHold,
    EqualWeightHold.name: EqualWeightHold,
    MaCross.name: MaCross,
    Donchian.name: Donchian,
}


def get_strategy(name: str, **params) -> Strategy:
    if name not in REGISTRY:
        raise KeyError(f"Unknown strategy {name!r}. Available: {', '.join(sorted(REGISTRY))}")
    return REGISTRY[name](**params)
