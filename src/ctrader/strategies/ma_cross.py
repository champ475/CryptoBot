"""Moving-average crossover trend filter: long while fast SMA > slow SMA, else cash."""

from __future__ import annotations

import pandas as pd

from ctrader.strategies.base import Strategy
from ctrader.strategies.indicators import sma


class MaCross(Strategy):
    """Per pair: in the market while SMA(fast) > SMA(slow) at the close. Stateless.

    With several pairs in `history` each pair gets an equal 1/N slot, held only while its own
    signal is on (unused slots stay in cash). Pairs with fewer than `slow` bars stay in cash.
    """

    name = "ma_cross"

    def __init__(self, fast: int = 20, slow: int = 100):
        fast, slow = int(fast), int(slow)
        if fast < 1 or fast >= slow:
            raise ValueError(f"need 1 <= fast < slow, got fast={fast} slow={slow}")
        self.fast, self.slow = fast, slow

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float]:
        if not history:
            return {}
        slot = 1.0 / len(history)
        out = {}
        for pair, df in history.items():
            if len(df) < self.slow:
                continue
            close = df["close"].iloc[-self.slow:]  # the slow window is all either SMA needs
            if sma(close, self.fast).iloc[-1] > sma(close, self.slow).iloc[-1]:
                out[pair] = slot
        return out
