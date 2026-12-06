"""Indicator helpers. Every value at bar k uses bars <= k only (closed bars, no look-ahead)."""

from __future__ import annotations

import pandas as pd


def sma(close: pd.Series, n: int) -> pd.Series:
    """Simple moving average of the last n closes, including the current bar. NaN until n bars."""
    return close.rolling(n).mean()


def prior_high(high: pd.Series, n: int) -> pd.Series:
    """Highest high of the n bars BEFORE each bar (the current bar is excluded)."""
    return high.rolling(n).max().shift(1)


def prior_low(low: pd.Series, n: int) -> pd.Series:
    """Lowest low of the n bars BEFORE each bar (the current bar is excluded)."""
    return low.rolling(n).min().shift(1)
