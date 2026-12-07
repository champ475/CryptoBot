"""Fast numpy versions of the finite-window indicators and candlestick patterns.

Every rolling value is computed from its own window (sliding_window_view), never from running
sums, so a value at bar k is bit-identical whatever older history was loaded. Inputs are float
arrays aligned by bar; outputs have the same length, NaN (or False) where the window is not full.
The pandas helpers in `indicators.py` and `candles.py` wrap these, so tests cover both.
"""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

NAN = np.nan


def shift(a: np.ndarray, k: int = 1) -> np.ndarray:
    a = np.asarray(a, float)
    out = np.full(a.shape, NAN)
    if k < len(a):
        out[k:] = a[: len(a) - k]
    return out


def roll(a: np.ndarray, n: int, fn: str = "mean", q: float | None = None) -> np.ndarray:
    a = np.asarray(a, float)
    out = np.full(a.shape, NAN)
    if n <= len(a):
        w = sliding_window_view(a, n)
        if fn == "quantile":
            out[n - 1:] = np.quantile(w, q, axis=1, method="linear")
        else:
            out[n - 1:] = getattr(np, fn)(w, axis=1)
    return out


def sma(c, n):
    return roll(c, n, "mean")


def true_range(h, lo, c):
    pc = shift(c)
    tr = np.maximum(h - lo, np.maximum(np.abs(h - pc), np.abs(lo - pc)))
    tr[0] = NAN          # no previous close: unknown, so no value depends on unseen history
    return tr


def atr(h, lo, c, n=14):
    return roll(true_range(h, lo, c), n)


def rsi(c, n=14):
    d = np.diff(np.asarray(c, float), prepend=NAN)
    gain = roll(np.clip(d, 0, None), n)
    loss = roll(np.clip(-d, 0, None), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 100.0 - 100.0 / (1.0 + gain / loss)
    out = np.where(loss > 0, out, 100.0)
    return np.where(np.isnan(gain), NAN, out)


def macd_hist(c, fast=12, slow=26, signal=9):
    line = sma(c, fast) - sma(c, slow)
    return line - roll(line, signal)


def adx(h, lo, c, n=14):
    up = np.diff(np.asarray(h, float), prepend=NAN)
    down = -np.diff(np.asarray(lo, float), prepend=NAN)
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    plus_dm[0] = minus_dm[0] = NAN
    tr = roll(true_range(h, lo, c), n, "sum")
    with np.errstate(divide="ignore", invalid="ignore"):
        plus_di = 100.0 * roll(plus_dm, n, "sum") / tr
        minus_di = 100.0 * roll(minus_dm, n, "sum") / tr
        dx = 100.0 * np.abs(plus_di - minus_di) / (plus_di + minus_di)
    return roll(dx, n), plus_di, minus_di


def bollinger_width(c, n=20, k=2.0):
    return 2.0 * k * roll(c, n, "std") / sma(c, n)


# ---- candlestick patterns (bars k-2..k only) ----

def _parts(o, h, lo, c):
    body = np.abs(c - o)
    rng = np.where(h > lo, h - lo, NAN)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - lo
    return body, rng, upper, lower


def hammer(o, h, lo, c):
    body, rng, upper, lower = _parts(o, h, lo, c)
    return (lower >= 2 * body) & (upper <= 0.15 * rng) & (body >= 0.05 * rng)


def shooting_star(o, h, lo, c):
    body, rng, upper, lower = _parts(o, h, lo, c)
    return (upper >= 2 * body) & (lower <= 0.15 * rng) & (body >= 0.05 * rng)


def bullish_engulfing(o, h, lo, c):
    body = np.abs(c - o)
    o1, c1 = shift(o), shift(c)
    return (c1 < o1) & (c > o) & (o <= c1) & (c >= o1) & (body > shift(body))


def bearish_engulfing(o, h, lo, c):
    body = np.abs(c - o)
    o1, c1 = shift(o), shift(c)
    return (c1 > o1) & (c < o) & (o >= c1) & (c <= o1) & (body > shift(body))


def piercing(o, h, lo, c):
    o1, c1 = shift(o), shift(c)
    return (c1 < o1) & (c > o) & (o <= c1) & (c > (o1 + c1) / 2) & (c < o1)


def dark_cloud(o, h, lo, c):
    o1, c1 = shift(o), shift(c)
    return (c1 > o1) & (c < o) & (o >= c1) & (c < (o1 + c1) / 2) & (c > o1)


def morning_star(o, h, lo, c):
    body, rng, _, _ = _parts(o, h, lo, c)
    o2, c2, b2, r2 = shift(o, 2), shift(c, 2), shift(body, 2), shift(rng, 2)
    return ((c2 < o2) & (b2 >= 0.5 * r2) & (shift(body) <= 0.3 * b2)
            & (c > o) & (c > (o2 + c2) / 2))


def evening_star(o, h, lo, c):
    body, rng, _, _ = _parts(o, h, lo, c)
    o2, c2, b2, r2 = shift(o, 2), shift(c, 2), shift(body, 2), shift(rng, 2)
    return ((c2 > o2) & (b2 >= 0.5 * r2) & (shift(body) <= 0.3 * b2)
            & (c < o) & (c < (o2 + c2) / 2))


def strong_bull(o, h, lo, c):
    body, rng, upper, _ = _parts(o, h, lo, c)
    return (c > o) & (body >= 0.6 * rng) & (upper <= 0.25 * rng)


def bullish_reversal(o, h, lo, c):
    return (hammer(o, h, lo, c) | bullish_engulfing(o, h, lo, c) | piercing(o, h, lo, c)
            | morning_star(o, h, lo, c))


def bearish_reversal(o, h, lo, c):
    return (shooting_star(o, h, lo, c) | bearish_engulfing(o, h, lo, c) | dark_cloud(o, h, lo, c)
            | evening_star(o, h, lo, c))
