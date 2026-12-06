"""Reference strategies used as benchmarks and engine fixtures. Not trading ideas."""

from __future__ import annotations

import pandas as pd

from ctrader.strategies.base import Strategy


class BuyAndHold(Strategy):
    """Fully invested in the first pair, forever."""

    name = "buy_and_hold"

    def __init__(self, pair: str | None = None):
        self.pair = pair

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float]:
        pair = self.pair or next(iter(history))
        return {pair: 1.0} if pair in history else {}


class EqualWeightHold(Strategy):
    """Buy an equal-weight basket once (first call) and never rebalance."""

    name = "equal_weight"
    multi_asset = True

    def __init__(self):
        self._done = False

    def reset(self) -> None:
        self._done = False

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float] | None:
        if self._done or not history:
            return None
        self._done = True
        return {p: 1.0 / len(history) for p in history}
