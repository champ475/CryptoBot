"""Strategy registry: name -> class."""

from __future__ import annotations

from ctrader.strategies.base import Strategy
from ctrader.strategies.reference import BuyAndHold, EqualWeightHold

REGISTRY: dict[str, type[Strategy]] = {
    BuyAndHold.name: BuyAndHold,
    EqualWeightHold.name: EqualWeightHold,
}


def get_strategy(name: str, **params) -> Strategy:
    if name not in REGISTRY:
        raise KeyError(f"Unknown strategy {name!r}. Available: {', '.join(sorted(REGISTRY))}")
    return REGISTRY[name](**params)
