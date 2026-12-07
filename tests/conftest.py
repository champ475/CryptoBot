import sqlite3

import numpy as np
import pandas as pd
import pytest

from ctrader.app.paper_app import PaperApp, init_run
from ctrader.config import CostSettings, Settings
from ctrader.data import store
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


# ---------------- paper trading (live app) helpers ----------------
DAY = 86_400_000
BTC = "B-BTC_USDT"


class FakePrices:
    def __init__(self, px):
        self.px = px

    def quote(self, pairs):
        return {p: self.px for p in pairs}, {p: 2.0 for p in pairs}


class Spy:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)
        return True

    def get_updates(self, offset=None, timeout=0):
        return []


def fill(conn, n=60, start="2024-01-01", px0=100.0):
    start_ms = int(pd.Timestamp(start, tz="UTC").timestamp() * 1000)
    store.upsert_candles(conn, "coindcx", BTC, "1d", [
        {"time": start_ms + i * DAY, "open": px0 + i, "high": px0 + i + 2, "low": px0 + i - 1,
         "close": px0 + i + 1, "volume": 5.0} for i in range(n)])
    return start_ms + (n - 1) * DAY       # open_time of the newest bar


@pytest.fixture
def live(conn, tmp_path):
    last_bar = fill(conn)
    s = Settings()
    s.backtest.reports_dir = str(tmp_path / "reports")   # exports must never touch the real repo
    s.paper.run_delay_s = 120
    clock = {"now": (last_bar + DAY) / 1000 + 300}
    prices = FakePrices(161.0)
    init_run(conn, s, rate=100.0)
    spy = Spy()

    def make():
        return PaperApp(conn, s, notifier=spy, now_fn=lambda: clock["now"], prices=prices,
                        sync=False)

    return {"conn": conn, "s": s, "clock": clock, "prices": prices, "spy": spy, "make": make,
            "last_bar": last_bar}
