"""Volatility squeeze then breakout, confirmed by a decisive candle, with a trailing stop."""

from __future__ import annotations

from ctrader.strategies import npind
from ctrader.strategies.chart_base import ChartStrategy


class SqueezeBreakout(ChartStrategy):
    """Squeeze: in the last 5 bars the 20-bar Bollinger width was in the lowest 20% of its last
    `squeeze_n` values (the market went quiet). Breakout: close above the highest high of the
    previous `breakout` bars. Candle (if `candles`): the breakout bar is a strong bullish candle
    (wide body, closing near its high), which filters weak breakouts.
    Target: the measured move (breakout level + the height of the range it broke out of).
    Stop: `stop_atr` x ATR under the close, then trailing at `trail_atr` x ATR under the highest
    close. Extra exit (if `candles`): a bearish reversal candle.
    """

    name = "squeeze_breakout"

    def __init__(self, breakout: int = 20, squeeze_n: int = 120, trail_atr: float = 3.0, **kw):
        self.breakout, self.squeeze_n = int(breakout), int(squeeze_n)
        if self.breakout < 2 or self.squeeze_n < 20:
            raise ValueError("need breakout >= 2 and squeeze_n >= 20")
        super().__init__(trail_atr=trail_atr, **kw)

    def lookback(self) -> int:
        return max(self.squeeze_n + 25, self.breakout + 1, self.atr_n) + 5

    def indicators(self, x):
        width = npind.bollinger_width(x["close"], 20)
        quiet = npind.roll(width, 5, "min") <= npind.roll(width, self.squeeze_n, "quantile", 0.2)
        level = npind.shift(npind.roll(x["high"], self.breakout, "max"))
        floor = npind.shift(npind.roll(x["low"], self.breakout, "min"))
        return {
            "squeeze": quiet,
            "level": level,
            "measured": level + (level - floor),
            "strong": npind.strong_bull(x["open"], x["high"], x["low"], x["close"]),
        }

    def entry(self, x, k):
        if not (x["squeeze"][k] and x["close"][k] > x["level"][k]):
            return None
        if self.candles and not x["strong"][k]:
            return None
        return x["measured"][k], None

    def exit(self, x, k, pos):
        return "bearish candle" if self.candles and x["bear"][k] else None
