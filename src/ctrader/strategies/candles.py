"""Candlestick patterns as boolean Series. A pattern at bar k uses bars k-2..k only (closed bars).

Definitions follow the classic textbook shapes (Nison), made exact so they can be tested:
body = |close - open|, range = high - low, upper/lower = the wicks. Zero-range bars never match.
  hammer / shooting star: wick on one side >= 2x body, other wick <= 15% of the range
  bullish / bearish engulfing: this body covers the previous opposite-colour body
  piercing / dark cloud: opposite bar closing beyond the previous body's midpoint
  morning / evening star: long bar, small bar, then a reversal past the first body's midpoint
  strong bull: up bar with body >= 60% of range, closing in the top quarter (breakout confirmation)
A pattern on its own is weak evidence; the strategies only act on one at a meaningful place on
the chart (a pullback in an uptrend, a support level, a breakout), never on the pattern alone.
Computed in `npind`; these wrappers return Series aligned with the input.
"""

from __future__ import annotations

import pandas as pd

from ctrader.strategies import npind


def _wrap(fn):
    def pattern(df: pd.DataFrame) -> pd.Series:
        a = [df[k].to_numpy(float) for k in ("open", "high", "low", "close")]
        return pd.Series(fn(*a), index=df.index, dtype=bool)
    pattern.__name__, pattern.__doc__ = fn.__name__, fn.__doc__
    return pattern


hammer = _wrap(npind.hammer)
shooting_star = _wrap(npind.shooting_star)
bullish_engulfing = _wrap(npind.bullish_engulfing)
bearish_engulfing = _wrap(npind.bearish_engulfing)
piercing = _wrap(npind.piercing)
dark_cloud = _wrap(npind.dark_cloud)
morning_star = _wrap(npind.morning_star)
evening_star = _wrap(npind.evening_star)
strong_bull = _wrap(npind.strong_bull)
bullish_reversal = _wrap(npind.bullish_reversal)
bearish_reversal = _wrap(npind.bearish_reversal)
