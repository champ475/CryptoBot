"""Trend + pullback: buy a dip inside an uptrend, confirmed by a bullish reversal candle."""

from __future__ import annotations

import numpy as np

from ctrader.strategies import npind
from ctrader.strategies.chart_base import ChartStrategy


class TrendPullback(ChartStrategy):
    """Uptrend: close above its `trend`-bar average and that average rising.
    Pullback: RSI(14) dipped below `rsi_buy` within the last 3 bars.
    Candle (if `candles`): a bullish reversal pattern (hammer, engulfing, piercing, morning star)
    on this bar; the stop goes just under the pattern's low, so a failed reversal exits fast.
    Target: the highest high of the last `swing` bars (the top the dip came from).
    Extra exits: the trend breaks (close under the average), or, if `candles`, a bearish reversal
    pattern appears while the trade is in profit beyond its costs.
    """

    name = "trend_pullback"

    def __init__(self, trend: int = 200, rsi_buy: float = 35, swing: int = 50, **kw):
        self.trend, self.rsi_buy, self.swing = int(trend), float(rsi_buy), int(swing)
        if self.trend < 10 or self.swing < 2:
            raise ValueError("need trend >= 10 and swing >= 2")
        super().__init__(**kw)

    def lookback(self) -> int:
        return max(self.trend + self.trend // 10, self.swing, 17, self.atr_n) + 5

    def indicators(self, x):
        c = x["close"]
        avg = npind.sma(c, self.trend)
        return {
            "up": (c > avg) & (avg > npind.shift(avg, self.trend // 10)),
            "avg": avg,
            "dip": npind.roll(npind.rsi(c, 14), 3, "min") < self.rsi_buy,
            "swing_high": npind.roll(x["high"], self.swing, "max"),
            "low3": npind.roll(x["low"], 3, "min"),
        }

    def entry(self, x, k):
        if not (x["up"][k] and x["dip"][k]):
            return None
        if self.candles:
            if not x["bull"][k]:
                return None
            return x["swing_high"][k], x["low3"][k] - 0.25 * x["atr"][k]
        return x["swing_high"][k], None

    def exit(self, x, k, pos):
        c = x["close"][k]
        if np.isfinite(x["avg"][k]) and c < x["avg"][k]:
            return "trend broke"
        if self.candles and x["bear"][k] and c > pos.entry * (1 + 2 * self.cost_pct / 100):
            return "bearish candle, profit locked"
        return None
