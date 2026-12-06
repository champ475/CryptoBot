"""Cross-sectional momentum rotation: hold the top-N pairs by lookback return, rebalance on a calendar."""

from __future__ import annotations

import itertools

import pandas as pd

from ctrader.strategies.base import Strategy


class MomentumRotation(Strategy):
    """Every `rebalance` bars, rank pairs by return over the last `lookback` bars and hold the
    top `top_n` equally (1/top_n each). A pair needs a positive lookback return to qualify
    (absolute momentum), so slots with no qualifying pair stay in cash.

    Rebalance dates are a fixed calendar: time is cut into buckets of `rebalance` bars counted
    from the Unix epoch, and the strategy acts on the first bar of each new bucket. That makes
    the dates independent of where a backtest or walk-forward window starts. Between
    rebalances it returns None (positions untouched, weights drift with prices).
    Ties are broken by pair name so the result is deterministic.
    """

    name = "momentum_rotation"
    multi_asset = True

    def __init__(self, lookback: int = 60, top_n: int = 2, rebalance: int = 14):
        lookback, top_n, rebalance = int(lookback), int(top_n), int(rebalance)
        if lookback < 1 or top_n < 1 or rebalance < 1:
            raise ValueError(
                f"lookback, top_n, rebalance must be >= 1, got {lookback}, {top_n}, {rebalance}")
        self.lookback, self.top_n, self.rebalance = lookback, top_n, rebalance

    def _is_rebalance_bar(self, history: dict[str, pd.DataFrame]) -> bool:
        # reference series: the pair with the newest bar (ties: first by name)
        ref = max(sorted(history), key=lambda p: history[p].index[-1])
        idx = history[ref].index
        if len(idx) < 2:
            return False
        recent = idx[-10:]
        bar_s = min((b - a).total_seconds() for a, b in itertools.pairwise(recent))
        period = self.rebalance * bar_s
        return idx[-1].timestamp() // period != idx[-2].timestamp() // period

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float] | None:
        history = {p: df for p, df in history.items() if len(df)}
        if not history or not self._is_rebalance_bar(history):
            return None
        scored = []
        for pair in sorted(history):
            close = history[pair]["close"]
            if len(close) <= self.lookback:
                continue  # not enough history to measure momentum yet
            ret = close.iloc[-1] / close.iloc[-1 - self.lookback] - 1.0
            if ret > 0:
                scored.append((ret, pair))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return {pair: 1.0 / self.top_n for _, pair in scored[: self.top_n]}
