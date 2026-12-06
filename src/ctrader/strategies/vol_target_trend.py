"""Volatility-targeted trend: long above an SMA, sized so realised volatility matches a target."""

from __future__ import annotations

import math

import pandas as pd

from ctrader.strategies.base import Strategy


class VolTargetTrend(Strategy):
    """Per pair: if close > SMA(sma), hold weight min(1, target_vol / realised_vol), else cash.

    realised_vol is the annualised (365-bar basis for 1d data) standard deviation of the last
    `vol_window` bar returns. Several pairs share equal 1/N slots (each slot scaled separately).
    Stateless; weight changes smaller than the engine's min_rebalance_weight are not traded.
    """

    name = "vol_target_trend"

    def __init__(self, sma: int = 100, target_vol: float = 0.5, vol_window: int = 20,
                 periods_per_year: float = 365.0):
        sma, vol_window = int(sma), int(vol_window)
        if sma < 2 or vol_window < 2 or target_vol <= 0:
            raise ValueError(f"need sma>=2, vol_window>=2, target_vol>0; got {sma}, {vol_window}, {target_vol}")
        self.sma, self.vol_window, self.target_vol = sma, vol_window, float(target_vol)
        self.ann = math.sqrt(periods_per_year)

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float]:
        if not history:
            return {}
        slot = 1.0 / len(history)
        need = max(self.sma, self.vol_window + 1)
        out = {}
        for pair, df in history.items():
            if len(df) < need:
                continue
            close = df["close"].iloc[-need:]
            if not close.iloc[-1] > close.iloc[-self.sma:].mean():
                continue
            vol = close.pct_change().iloc[-self.vol_window:].std(ddof=1) * self.ann
            w = 1.0 if not vol > 0 else min(1.0, self.target_vol / vol)
            out[pair] = slot * w
        return out
