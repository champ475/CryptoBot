"""DCA with a trend filter: scale in by fixed steps on a calendar while above an SMA, exit below it."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd

from ctrader.strategies.base import Strategy


class DcaTrend(Strategy):
    """Per pair: while close > SMA(sma), add `step` of the slot every `interval` bars (calendar
    cadence: first bar of each epoch-aligned bucket) up to a full slot; the moment close <= SMA
    the position goes to zero and the count restarts.

    Stateless: the weight is step x (number of schedule bars since the current above-SMA run
    began), capped at 1, recomputed from the history on every call. Several pairs share equal
    1/N slots.
    """

    name = "dca_trend"

    def __init__(self, sma: int = 100, step: float = 0.1, interval: int = 7):
        sma, interval = int(sma), int(interval)
        if sma < 2 or interval < 1 or not 0 < step <= 1:
            raise ValueError(f"need sma>=2, interval>=1, 0<step<=1; got {sma}, {interval}, {step}")
        self.sma, self.step, self.interval = sma, float(step), interval
        self._steps_to_full = math.ceil(1.0 / self.step - 1e-9)

    def _weight(self, df: pd.DataFrame) -> float:
        # only the tail matters: a run longer than it saturates at a full position anyway
        keep = self.sma + (self._steps_to_full + 1) * self.interval + 2
        tail = df.iloc[-keep:]
        if len(tail) < self.sma + 1:
            return 0.0
        close = tail["close"]
        above = (close > close.rolling(self.sma).mean()).to_numpy()
        if not above[-1]:
            return 0.0
        # bars before the SMA exists compare False, so a run older than the tail starts at the
        # first SMA bar and still has >= steps_to_full schedule bars: it saturates correctly
        falses = np.flatnonzero(~above)
        first = falses[-1] + 1 if len(falses) else 0
        idx = tail.index
        recent = idx[-10:]
        bar_s = min((b - a).total_seconds() for a, b in itertools.pairwise(recent))
        secs = ((idx - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1)).to_numpy()
        bucket = secs // int(self.interval * bar_s)
        starts = np.flatnonzero(np.diff(bucket, prepend=bucket[0] - 1) != 0)
        count = int((starts >= first).sum())
        return min(1.0, self.step * count)

    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float]:
        if not history:
            return {}
        slot = 1.0 / len(history)
        out = {}
        for pair, df in history.items():
            w = self._weight(df) if len(df) > 1 else 0.0
            if w > 0:
                out[pair] = slot * w
        return out
