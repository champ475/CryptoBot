"""Donchian channel breakout: enter on a new N-bar high close, exit on an M-bar low close."""

from __future__ import annotations

import pandas as pd

from ctrader.strategies.base import Strategy
from ctrader.strategies.indicators import prior_high, prior_low


class Donchian(Strategy):
    """Per pair: go long when the close exceeds the highest high of the previous `entry` bars;
    go flat when the close falls below the lowest low of the previous `exit` bars.

    The position is a state machine that only depends on bars up to the current close. It is
    advanced incrementally, and catches up over any bars it has not yet seen (the engine's first
    call arrives with warm-up history), so the result is the same however it is called.
    Several pairs share equal 1/N slots, as in MaCross.
    """

    name = "donchian"

    def __init__(self, entry: int = 55, exit: int = 20):
        entry, exit_ = int(entry), int(exit)
        if entry < 2 or exit_ < 1:
            raise ValueError(f"need entry >= 2 and exit >= 1, got entry={entry} exit={exit_}")
        self.entry, self.exit = entry, exit_
        self._long: dict[str, bool] = {}
        self._seen: dict[str, int] = {}

    def reset(self) -> None:
        self._long, self._seen = {}, {}

    def _advance(self, pair: str, df: pd.DataFrame) -> bool:
        n = len(df)
        seen = self._seen.get(pair, 0)
        if n < seen:  # history shrank: not a prefix of what we processed, start over
            seen, self._long[pair] = 0, False
        state = self._long.get(pair, False)
        if n > seen:
            lookback = max(self.entry, self.exit) + 1
            first = max(0, seen - lookback)
            tail = df.iloc[first:]
            hi = prior_high(tail["high"], self.entry).to_numpy()
            lo = prior_low(tail["low"], self.exit).to_numpy()
            close = tail["close"].to_numpy()
            for k in range(seen - first, len(tail)):
                if not state and close[k] > hi[k]:   # NaN compares False: no signal in warm-up
                    state = True
                elif state and close[k] < lo[k]:
                    state = False
        self._long[pair], self._seen[pair] = state, n
        return state

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float]:
        if not history:
            return {}
        slot = 1.0 / len(history)
        return {p: slot for p, df in history.items() if self._advance(p, df)}
