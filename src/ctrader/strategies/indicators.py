"""Indicator helpers. Every value at bar k uses bars <= k only (closed bars, no look-ahead)."""

from __future__ import annotations

import pandas as pd

from ctrader.strategies import npind


def sma(close: pd.Series, n: int) -> pd.Series:
    """Simple moving average of the last n closes, including the current bar. NaN until n bars."""
    return close.rolling(n).mean()


def prior_high(high: pd.Series, n: int) -> pd.Series:
    """Highest high of the n bars BEFORE each bar (the current bar is excluded)."""
    return high.rolling(n).max().shift(1)


def prior_low(low: pd.Series, n: int) -> pd.Series:
    """Lowest low of the n bars BEFORE each bar (the current bar is excluded)."""
    return low.rolling(n).min().shift(1)


# ---- finite-window indicators ---------------------------------------------------------------
# Fixed-length rolling windows only (no recursive EMA/Wilder smoothing): the value at bar k depends
# on the last few bars only, NOT on how much older history was loaded, so a strategy decides
# identically on a full backtest history and on a short live window. Computed in `npind`.


def _s(values, like: pd.Series | pd.DataFrame) -> pd.Series:
    return pd.Series(values, index=like.index)


def _hlc(df: pd.DataFrame):
    return (df["high"].to_numpy(float), df["low"].to_numpy(float), df["close"].to_numpy(float))


def true_range(df: pd.DataFrame) -> pd.Series:
    return _s(npind.true_range(*_hlc(df)), df)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Average true range: simple mean of the last n true ranges."""
    return _s(npind.atr(*_hlc(df), n), df)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """RSI with simple-average gains and losses (Cutler's RSI). 0..100; 100 if no losses."""
    return _s(npind.rsi(close.to_numpy(float), n), close)


def macd_hist(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    """MACD histogram built from simple averages: (SMA fast - SMA slow) minus its signal SMA."""
    return _s(npind.macd_hist(close.to_numpy(float), fast, slow, signal), close)


def adx(df: pd.DataFrame, n: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    """(ADX, +DI, -DI) with simple n-bar averages instead of Wilder smoothing."""
    return tuple(_s(v, df) for v in npind.adx(*_hlc(df), n))


def bollinger_width(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.Series:
    """Band width (upper - lower) / middle of n-bar Bollinger Bands."""
    return _s(npind.bollinger_width(close.to_numpy(float), n, k), close)
