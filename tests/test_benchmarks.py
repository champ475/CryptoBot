import sqlite3

import numpy as np
import pytest
from conftest import bars

from ctrader.backtest import costs
from ctrader.backtest.benchmarks import common_window, pick_btc, run_benchmarks
from ctrader.backtest.engine import run_backtest
from ctrader.config import CostSettings
from ctrader.strategies.reference import BuyAndHold


def test_pick_btc():
    assert pick_btc(["B-ETH_USDT", "B-BTC_USDT"]) == "B-BTC_USDT"
    assert pick_btc(["I-BTC_INR"]) == "I-BTC_INR"
    assert pick_btc(["B-ETH_USDT", "B-SOL_USDT"]) == "B-ETH_USDT"
    assert pick_btc(["B-WBTC_USDT", "B-ETH_USDT"]) == "B-ETH_USDT"  # not a BTC pair


def test_common_window_trims_to_latest_start():
    a, b = bars([1] * 10), bars([1] * 4, start="2024-01-07")
    w = common_window({"B-A_USDT": a, "B-B_USDT": b})
    assert w["B-A_USDT"].index[0] == b.index[0]


def test_buy_hold_equals_price_return_minus_analytic_costs():
    """Buy at first traded open, liquidate at last close. Zero slippage, USDT costs."""
    cfg = CostSettings(slippage_bps=0, tds_sell_pct=1.0)
    rng = np.random.default_rng(7)
    o = 100 * np.cumprod(1 + rng.normal(0.001, 0.02, 300))
    c = o * (1 + rng.normal(0, 0.005, 300))
    df = bars(o, c)
    res = run_backtest(BuyAndHold(), {"B-BTC_USDT": df}, cfg, 100_000, liquidate_at_end=True)
    fr = costs.fee_rate("USDT", cfg)
    qty = 100_000 / (df["open"].iloc[1] * (1 + fr))      # decided bar 0, bought at bar-1 open
    gross = qty * df["close"].iloc[-1]
    expected = gross * (1 - fr - 0.01)
    assert res.equity["equity"].iloc[-1] == pytest.approx(expected, rel=1e-9)
    assert res.equity["invested"].iloc[-1] == 0


def test_benchmarks_pay_exit_costs_and_cover_universe():
    cfg = CostSettings()
    out = run_benchmarks({"B-BTC_USDT": bars([100] * 20), "B-ETH_USDT": bars([10] * 20)}, cfg, 1000)
    assert set(out) == {"buy_and_hold B-BTC_USDT", "equal_weight_hold"}
    for r in out.values():
        assert (r.trades["side"] == "sell").any()
        assert r.equity["equity"].iloc[-1] < 1000   # flat prices, so only costs remain


def test_buy_hold_matches_stored_btc_history():
    """Real data: full-history buy-and-hold reproduces price return minus costs."""
    from ctrader.config import load_settings
    from ctrader.data.store import load_clean_candles

    s = load_settings()
    if not s.db_path.exists():
        pytest.skip("no local DB")
    conn = sqlite3.connect(s.db_path)
    df = load_clean_candles(conn, s.data.exchange, "B-BTC_USDT", "1d")
    conn.close()
    if len(df) < 500:
        pytest.skip("BTC history not downloaded")
    cfg = s.costs
    res = run_backtest(BuyAndHold(), {"B-BTC_USDT": df}, cfg, 100_000, liquidate_at_end=True)
    fr = costs.fee_rate("USDT", cfg)
    buy_px = costs.apply_slippage(df["open"].iloc[1], "buy", cfg.slippage_bps)
    sell_px = costs.apply_slippage(df["close"].iloc[-1], "sell", cfg.slippage_bps)
    qty = 100_000 / (buy_px * (1 + fr))
    expected = qty * sell_px * (1 - fr - cfg.tds_sell_pct / 100)
    assert res.equity["equity"].iloc[-1] == pytest.approx(expected, rel=1e-6)
    price_return = df["close"].iloc[-1] / df["open"].iloc[1] - 1
    assert (res.equity["equity"].iloc[-1] / 100_000 - 1) < price_return  # costs only reduce
