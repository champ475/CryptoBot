"""Shared machinery for the chart-reading strategies (trend_pullback, candle_reversal,
squeeze_breakout, confluence).

Each subclass reads the chart (indicators + candlestick patterns) and proposes an entry with a
price target and a stop. This base class then:
  * applies the **cost gate**: a trade is taken only if the after-tax profit at the target is
    larger than the trading cost (fee + GST + slippage, both sides) times `min_edge`, and the
    target is at least `min_rr` times further away than the stop;
  * applies the **BTC filter**: a non-BTC coin is bought only while BTC closes above its
    `btc_sma`-bar average (only when B-BTC_USDT is part of the same run);
  * manages the position bar by bar: exit at the stop, at the target, on the optional trailing
    stop (highest close since entry - `trail_atr` x ATR), or on the subclass's own exit rule.

Decisions use closed bars only; the engine fills at the next bar's open. Bars are tracked by
timestamp (not by count) and every indicator uses a fixed-length window, so the strategy decides
identically on a full backtest history and on the short sliding window of live 1-minute candles.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ctrader.strategies import npind
from ctrader.strategies.base import Strategy

BTC = "B-BTC_USDT"


def flag(v) -> bool:
    """Accept True/False, 1/0 and 'true'/'false'/'on'/'off' (grids arrive as strings or ints)."""
    if isinstance(v, str):
        return v.strip().lower() in {"1", "true", "yes", "on"}
    return bool(v)


@dataclass
class Position:
    long: bool = False
    entry: float = math.nan
    stop: float = math.nan
    target: float = math.nan
    peak: float = math.nan


class ChartStrategy(Strategy):
    supports_window = True   # safe to run on a sliding window of recent candles (live 1m mode)

    def __init__(self, candles=True, stop_atr: float = 2.0, trail_atr: float = 0.0,
                 atr_n: int = 14, min_rr: float = 1.5, cost_pct: float = 0.50,
                 tax_pct: float = 30.0, min_edge: float = 1.0, btc_filter=True,
                 btc_sma: int = 200):
        self.candles = flag(candles)
        self.stop_atr, self.trail_atr = float(stop_atr), float(trail_atr)
        self.atr_n, self.min_rr = int(atr_n), float(min_rr)
        self.cost_pct, self.tax_pct, self.min_edge = float(cost_pct), float(tax_pct), float(min_edge)
        self.btc_filter, self.btc_sma = flag(btc_filter), int(btc_sma)
        if self.stop_atr <= 0 or self.atr_n < 2 or self.min_rr < 0 or self.cost_pct < 0:
            raise ValueError("need stop_atr > 0, atr_n >= 2, min_rr >= 0, cost_pct >= 0")
        self.reset()

    # ---- subclass hooks ----
    def lookback(self) -> int:
        """Bars of history needed before the newest indicator value is valid."""
        raise NotImplementedError

    def indicators(self, x: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        """Extra indicator arrays. `x` holds open/high/low/close/atr/bull/bear arrays (numpy,
        oldest first, the last element is the just-closed bar); use `npind` functions."""
        raise NotImplementedError

    def entry(self, x: dict[str, np.ndarray], k: int) -> tuple[float, float | None] | None:
        """(target price, stop price or None for close - stop_atr x ATR), or None for no entry."""
        raise NotImplementedError

    def exit(self, x: dict[str, np.ndarray], k: int, pos: Position) -> str | None:
        """Optional extra exit rule; return a short reason to exit."""
        return None

    # ---- state ----
    def reset(self) -> None:
        self._pos: dict[str, Position] = {}
        self._last: dict[str, pd.Timestamp] = {}
        self.notes: list[str] = []

    def position(self, pair: str) -> Position:
        return self._pos.get(pair, Position())

    # ---- the cost gate ----
    def gate(self, close: float, target: float, stop: float) -> tuple[bool, str]:
        move = (target / close - 1.0) * 100.0
        risk = (1.0 - stop / close) * 100.0
        if not (move > 0 and risk > 0):
            return False, f"no room (target {move:+.2f}%, stop {-risk:+.2f}%)"
        net = (move - self.cost_pct) * (1.0 - self.tax_pct / 100.0)   # after-tax profit at target
        need = self.cost_pct * self.min_edge
        if net <= need:
            return False, (f"cost gate: target +{move:.2f}% leaves {net:.2f}% after costs and tax, "
                           f"not above the {need:.2f}% cost")
        if move < self.min_rr * risk:
            return False, f"reward/risk {move / risk:.2f} < {self.min_rr:g}"
        return True, f"target +{move:.2f}% (net {net:.2f}% after costs+tax), stop -{risk:.2f}%"

    # ---- main loop ----
    def _btc_regime(self, history: dict[str, pd.DataFrame], pair: str,
                    index: pd.DatetimeIndex) -> np.ndarray | None:
        if not self.btc_filter or pair == BTC or BTC not in history:
            return None
        btc = history[BTC]["close"]
        pos = int(btc.index.searchsorted(index[0]))
        tail = btc.iloc[max(0, pos - self.btc_sma):]
        c = tail.to_numpy(float)
        ok = pd.Series(c > npind.sma(c, self.btc_sma), index=tail.index).reindex(index)
        return ok.fillna(False).to_numpy(dtype=bool)   # missing BTC bar => not ok (conservative)

    def _advance(self, pair: str, df: pd.DataFrame, history) -> bool:
        pos = self._pos.get(pair, Position())
        last = self._last.get(pair)
        first = 0 if last is None else int(df.index.searchsorted(last, side="right"))
        n = len(df)
        if first >= n:
            return pos.long
        start = max(0, first - self.lookback())
        tail = df.iloc[start:]
        o, h, lo, c = (tail[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        x = {"open": o, "high": h, "low": lo, "close": c, "atr": npind.atr(h, lo, c, self.atr_n),
             "bull": npind.bullish_reversal(o, h, lo, c),
             "bear": npind.bearish_reversal(o, h, lo, c)}
        x.update(self.indicators(x))
        k0 = first - start
        regime = self._btc_regime(history, pair, tail.index[k0:])
        for k in range(k0, len(tail)):
            newest = start + k == n - 1
            c, a = x["close"][k], x["atr"][k]
            note = None
            if pos.long:
                pos.peak = max(pos.peak, c)
                if self.trail_atr > 0 and np.isfinite(a):
                    pos.stop = max(pos.stop, pos.peak - self.trail_atr * a)
                why = ("stop" if c <= pos.stop else "target" if c >= pos.target
                       else self.exit(x, k, pos))
                if why:
                    note = f"exit ({why}) at {c:.6g}"
                    pos = Position()
            else:
                sig = self.entry(x, k)
                if sig is not None:
                    target, stop = sig
                    if stop is None:
                        stop = c - self.stop_atr * a
                    if regime is not None and not regime[k - k0]:
                        note = "entry signal ignored: BTC below its average"
                    elif not (np.isfinite(target) and np.isfinite(stop)):
                        note = None
                    else:
                        ok, why = self.gate(c, target, stop)
                        if ok:
                            pos = Position(True, c, stop, target, c)
                            note = f"BUY signal at {c:.6g}: {why}"
                        else:
                            note = f"entry signal skipped, {why}"
            if note and newest:
                self.notes.append(f"{pair}: {note}")
        self._pos[pair], self._last[pair] = pos, df.index[-1]
        return pos.long

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float]:
        self.notes = []
        if not history:
            return {}
        slot = 1.0 / len(history)
        held = [p for p, df in history.items() if not df.empty and self._advance(p, df, history)]
        return {p: slot for p in held}
