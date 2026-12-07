"""Confluence score: buy when enough independent chart signals agree, candles included."""

from __future__ import annotations

import numpy as np

from ctrader.strategies import npind
from ctrader.strategies.chart_base import ChartStrategy


class Confluence(ChartStrategy):
    """One point each for: close above the `trend`-bar average; the `trend/4` average above the
    `trend` average; MACD histogram above 0; RSI(14) above 50; ADX(14) above 20 with +DI above -DI;
    and, if `candles`, a bullish candle (a reversal pattern or a strong bull bar in the last 3
    bars, with no bearish reversal pattern in them). Buy at `k_enter` points or more.
    Target: `tp_atr` x ATR above the close. Stop: `stop_atr` x ATR, trailing at `trail_atr` x ATR.
    Extra exits: the score falls to `k_enter - 2` or below, or (if `candles`) a bearish reversal
    candle closes under the 20-bar average.
    """

    name = "confluence"

    def __init__(self, k_enter: int = 4, trend: int = 200, tp_atr: float = 4.0,
                 trail_atr: float = 3.0, **kw):
        self.k_enter, self.trend, self.tp_atr = int(k_enter), int(trend), float(tp_atr)
        if self.trend < 20 or self.k_enter < 1:
            raise ValueError("need trend >= 20 and k_enter >= 1")
        super().__init__(trail_atr=trail_atr, **kw)

    def lookback(self) -> int:
        return max(self.trend, 26 + 9, 3 * 14, self.atr_n) + 5

    def indicators(self, x):
        o, h, lo, c = x["open"], x["high"], x["low"], x["close"]
        avg = npind.sma(c, self.trend)
        a, plus_di, minus_di = npind.adx(h, lo, c, 14)
        points = [c > avg, npind.sma(c, self.trend // 4) > avg, npind.macd_hist(c) > 0,
                  npind.rsi(c, 14) > 50, (a > 20) & (plus_di > minus_di)]
        if self.candles:
            bull = (x["bull"] | npind.strong_bull(o, h, lo, c)).astype(float)
            points.append((npind.roll(bull, 3, "max") > 0)
                          & (npind.roll(x["bear"].astype(float), 3, "max") == 0))
        score = np.sum(points, axis=0)
        valid = np.isfinite(avg) & np.isfinite(a)
        return {"score": np.where(valid, score, 0), "avg20": npind.sma(c, 20)}

    def entry(self, x, k):
        if x["score"][k] < self.k_enter:
            return None
        return x["close"][k] + self.tp_atr * x["atr"][k], None

    def exit(self, x, k, pos):
        if x["score"][k] <= self.k_enter - 2:
            return "signals faded"
        c = x["close"][k]
        if self.candles and x["bear"][k] and np.isfinite(x["avg20"][k]) and c < x["avg20"][k]:
            return "bearish candle under the 20-bar average"
        return None
