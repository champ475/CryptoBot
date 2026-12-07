"""Candlestick reversal at support: a bullish pattern where the chart has bounced before."""

from __future__ import annotations

from ctrader.strategies import npind
from ctrader.strategies.chart_base import ChartStrategy


class CandleReversal(ChartStrategy):
    """Support: the lowest low of the last `n` bars. The setup needs all of:
      * the last 3 bars touched support (low within 0.5 ATR of it),
      * RSI(14) under `rsi_max` within the last 3 bars (sold off, not drifting),
      * a bullish reversal candle on this bar (always required: this is the candle strategy).
    Target: the middle of the `n`-bar range (a conservative bounce). Stop: under the pattern low.
    Extra exit: a bearish reversal candle once the trade is in profit beyond its costs.
    """

    name = "candle_reversal"

    def __init__(self, n: int = 20, rsi_max: float = 40, **kw):
        self.n, self.rsi_max = int(n), float(rsi_max)
        if self.n < 5:
            raise ValueError("need n >= 5")
        super().__init__(**kw)

    def lookback(self) -> int:
        return max(self.n, 17, self.atr_n) + 5

    def indicators(self, x):
        support = npind.roll(x["low"], self.n, "min")
        top = npind.roll(x["high"], self.n, "max")
        return {
            "support": support,
            "mid": (support + top) / 2,
            "low3": npind.roll(x["low"], 3, "min"),
            "oversold": npind.roll(npind.rsi(x["close"], 14), 3, "min") < self.rsi_max,
        }

    def entry(self, x, k):
        a = x["atr"][k]
        if not (x["bull"][k] and x["oversold"][k] and x["low3"][k] <= x["support"][k] + 0.5 * a):
            return None
        return x["mid"][k], x["low3"][k] - 0.25 * a

    def exit(self, x, k, pos):
        if x["bear"][k] and x["close"][k] > pos.entry * (1 + 2 * self.cost_pct / 100):
            return "bearish candle, profit locked"
        return None
