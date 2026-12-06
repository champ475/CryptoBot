"""Strategy registry: name -> class."""

from __future__ import annotations

from ctrader.strategies.base import Strategy
from ctrader.strategies.dca_trend import DcaTrend
from ctrader.strategies.donchian import Donchian
from ctrader.strategies.ma_cross import MaCross
from ctrader.strategies.momentum_rotation import MomentumRotation
from ctrader.strategies.reference import BuyAndHold, EqualWeightHold
from ctrader.strategies.vol_target_trend import VolTargetTrend

REGISTRY: dict[str, type[Strategy]] = {
    BuyAndHold.name: BuyAndHold,
    EqualWeightHold.name: EqualWeightHold,
    MaCross.name: MaCross,
    Donchian.name: Donchian,
    MomentumRotation.name: MomentumRotation,
    DcaTrend.name: DcaTrend,
    VolTargetTrend.name: VolTargetTrend,
}


def get_strategy(name: str, **params) -> Strategy:
    if name not in REGISTRY:
        raise KeyError(f"Unknown strategy {name!r}. Available: {', '.join(sorted(REGISTRY))}")
    return REGISTRY[name](**params)
