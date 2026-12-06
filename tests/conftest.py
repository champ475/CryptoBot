import sqlite3

import numpy as np
import pandas as pd
import pytest

from ctrader.config import CostSettings
from ctrader.db import init_schema


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    init_schema(c)
    yield c
    c.close()


def make_candles(start_ms: int, step_ms: int, n: int, base: float = 100.0) -> list[dict]:
    out = []
    for i in range(n):
        p = base + i
        out.append(
            {
                "time": start_ms + i * step_ms,
                "open": p,
                "high": p + 2,
                "low": p - 1,
                "close": p + 1,
                "volume": 10.0,
            }
        )
    return out


class FakeSource:
    """Serves candles from an in-memory list, mimicking CoinDCX window/limit semantics."""

    def __init__(self, candles: list[dict]):
        self.candles = sorted(candles, key=lambda c: c["time"])
        self.calls = 0

    def get_candles(self, pair, interval, start_ms, end_ms, limit):
        self.calls += 1
        sel = [
            c
            for c in self.candles
            if (start_ms is None or c["time"] >= start_ms) and (end_ms is None or c["time"] <= end_ms)
        ]
        return sel[-limit:]  # newest `limit` candles in the window, as the real API does


ZERO = CostSettings(
    fee_pct_by_quote={"INR": 0.0, "USDT": 0.0}, gst_on_fee_pct=0, slippage_bps=0,
    tds_sell_pct=0, tax_gain_pct=0,
)


def bars(opens, closes=None, start="2024-01-01"):
    closes = closes if closes is not None else opens
    idx = pd.date_range(start, periods=len(opens), freq="D", tz="UTC", name="open_time")
    o = np.asarray(opens, float)
    c = np.asarray(closes, float)
    return pd.DataFrame(
        {"open": o, "high": np.maximum(o, c) + 1, "low": np.minimum(o, c) - 1, "close": c,
         "volume": 1.0}, index=idx)
