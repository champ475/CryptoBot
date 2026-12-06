import sqlite3

import pytest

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
