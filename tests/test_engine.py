import numpy as np
import pandas as pd
import pytest
from conftest import ZERO, bars

from ctrader.backtest.costs import MarketRules
from ctrader.backtest.engine import run_backtest
from ctrader.config import CostSettings
from ctrader.strategies.base import Strategy
from ctrader.strategies.reference import BuyAndHold, EqualWeightHold


class Scripted(Strategy):
    """Returns pre-set weights keyed by the decision-bar number (1-based count of bars seen)."""

    name = "scripted"

    def __init__(self, plan):
        self.plan = plan
        self.seen = []

    def target_weights(self, history):
        n = len(next(iter(history.values())))
        self.seen.append({p: df.index[-1] for p, df in history.items()})
        return self.plan.get(n)


def test_hand_checkable_buy_100_sell_110_inr():
    """Capital 100,000 INR. Decide after bar 1, buy at bar-2 open 100; decide after bar 3,
    sell at bar-4 open 110. Costs: fee 0.5%*1.18=0.59%, slippage 0, TDS 1%, tax 30%.

    Buy: cost basis per unit incl. fee; qty = 100000/(100*1.0059) = 994.1346 units (notional 99,414.0 + fee 586.0 = 100,000)
    Sell 994.1346 units at 110: notional 109,354.81; fee 645.19; TDS 1,093.55
         cash = 109,354.81 - 645.19 - 1,093.55 = 107,616.07
    Gain = (109,354.81-645.19) - 100,000 = 8,709.61; tax = 2,612.88.
    """
    cfg = CostSettings(slippage_bps=0)
    df = bars([100, 100, 100, 110, 110])
    plan = {1: {"I-X_INR": 1.0}, 3: {"I-X_INR": 0.0}}
    res = run_backtest(Scripted(plan), {"I-X_INR": df}, cfg, 100_000, min_rebalance_weight=0.0)
    qty = 100_000 / (100 * 1.0059)
    t = res.trades
    assert list(t["side"]) == ["buy", "sell"]
    assert t.loc[0, "qty"] == pytest.approx(qty)
    assert t.loc[0, "price"] == 100
    assert t.loc[1, "price"] == 110
    notional = qty * 110
    fee = notional * 0.0059
    tds = notional * 0.01
    assert t.loc[1, "fee"] == pytest.approx(fee)
    assert t.loc[1, "tds"] == pytest.approx(tds)
    final_cash = notional - fee - tds
    assert res.equity["equity"].iloc[-1] == pytest.approx(final_cash, abs=0.005)
    assert final_cash == pytest.approx(107_616.07, abs=0.01)
    gain = (notional - fee) - 100_000
    assert t.loc[1, "realised_gain"] == pytest.approx(gain, abs=0.005)
    assert t.loc[1, "tax"] == pytest.approx(gain * 0.3, abs=0.005)
    assert t.loc[1, "tax"] == pytest.approx(2612.88, abs=0.01)


def test_fills_at_next_bar_open_and_history_never_leaks():
    df = bars([10, 11, 12, 13, 14, 15], [10.5, 11.5, 12.5, 13.5, 14.5, 15.5])
    strat = Scripted({2: {"B-X_USDT": 1.0}})
    res = run_backtest(strat, {"B-X_USDT": df}, ZERO, 1000, min_rebalance_weight=0.0)
    # decision after bar index 1 (2 bars seen) -> fill at open of bar index 2 = 12
    assert res.trades.loc[0, "time"] == df.index[2]
    assert res.trades.loc[0, "price"] == 12
    for k, seen in enumerate(strat.seen, start=1):
        assert seen["B-X_USDT"] == df.index[k - 1]  # last visible bar is the decision bar


def test_no_decision_on_last_bar_so_no_fill_there():
    df = bars([10, 10, 10])
    res = run_backtest(Scripted({1: {"B-X_USDT": 1.0}, 3: {"B-X_USDT": 0.0}}),
                       {"B-X_USDT": df}, ZERO, 1000)
    assert len(res.trades) == 1  # the sell decided at the last close never fills


def test_lookahead_fixture_alternating_bars():
    """Bars alternate +5% / -5% inside the bar (open==prev close). 'Long if the bar that just
    closed was up' is wrong every time under correct next-open fills, so it must LOSE money.
    With a same-bar-open fill (look-ahead) it would win every bar."""
    n = 40
    opens, closes = [], []
    price = 100.0
    for i in range(n):
        opens.append(price)
        price *= 1.05 if i % 2 == 0 else 0.95
        closes.append(price)
    df = bars(opens, closes)

    class FollowLastBar(Strategy):
        name = "follow"

        def target_weights(self, history):
            last = history["B-X_USDT"].iloc[-1]
            return {"B-X_USDT": 1.0 if last["close"] > last["open"] else 0.0}

    res = run_backtest(FollowLastBar(), {"B-X_USDT": df}, ZERO, 1000, min_rebalance_weight=0.0)
    assert res.equity["equity"].iloc[-1] < 1000
    bh = run_backtest(BuyAndHold(), {"B-X_USDT": df}, ZERO, 1000)
    assert res.equity["equity"].iloc[-1] <= bh.equity["equity"].iloc[-1] * 1.01


def test_buy_scaled_down_when_cash_short_after_fees():
    cfg = CostSettings(slippage_bps=0)
    df = bars([100] * 4)
    res = run_backtest(Scripted({1: {"I-X_INR": 1.0}}), {"I-X_INR": df}, cfg, 10_000)
    assert res.equity["cash"].iloc[-1] == pytest.approx(0, abs=1e-6)
    assert (res.equity["cash"] >= -1e-9).all()


def test_min_notional_skips_tiny_order_and_step_rounds_down():
    df = bars([100] * 4)
    rules = {"B-X_USDT": MarketRules(min_notional=5, min_quantity=0.01, step=0.01)}
    res = run_backtest(Scripted({1: {"B-X_USDT": 1.0}}), {"B-X_USDT": df}, ZERO, 4.0,
                       market_rules=rules)
    assert res.trades.empty  # 4.0 < min notional 5
    res = run_backtest(Scripted({1: {"B-X_USDT": 1.0}}), {"B-X_USDT": df}, ZERO, 1000.5,
                       market_rules=rules)
    assert res.trades.loc[0, "qty"] == pytest.approx(10.00)  # 10.005 floored to 0.01 step


def test_tds_reduces_cash_on_sell():
    cfg = CostSettings(fee_pct_by_quote={"USDT": 0.0}, slippage_bps=0, tds_sell_pct=1.0)
    df = bars([100] * 5)
    res = run_backtest(Scripted({1: {"B-X_USDT": 1.0}, 3: {"B-X_USDT": 0.0}}),
                       {"B-X_USDT": df}, cfg, 1000, min_rebalance_weight=0.0)
    assert res.equity["equity"].iloc[-1] == pytest.approx(990.0)


def test_multi_asset_equal_weight_and_hold():
    a = bars([100] * 5)
    b = bars([50] * 5)
    res = run_backtest(EqualWeightHold(), {"B-A_USDT": a, "B-B_USDT": b}, ZERO, 1000)
    t = res.trades.set_index("pair")
    assert t.loc["B-A_USDT", "qty"] == pytest.approx(5.0)
    assert t.loc["B-B_USDT", "qty"] == pytest.approx(10.0)
    assert len(res.trades) == 2  # holds, never rebalances


def test_pair_without_bar_stays_pending_then_fills():
    a = bars([100] * 6)
    b = bars([50] * 3, start="2024-01-04")  # b only trades from bar index 3
    plan = {1: {"B-A_USDT": 0.5, "B-B_USDT": 0.5}}
    res = run_backtest(Scripted(plan), {"B-A_USDT": a, "B-B_USDT": b}, ZERO, 1000,
                       min_rebalance_weight=0.0)
    t = res.trades.set_index("pair")
    assert t.loc["B-A_USDT", "time"] == a.index[1]
    assert t.loc["B-B_USDT", "time"] == b.index[0]


def test_trade_start_warmup_not_traded_or_recorded():
    df = bars([100] * 10)
    start = df.index[5]
    res = run_backtest(BuyAndHold(), {"B-X_USDT": df}, ZERO, 1000, trade_start=start)
    assert res.equity.index[0] == start
    assert res.trades.loc[0, "time"] == start  # decided at bar 4 close, filled at bar 5 open


def test_validation_errors():
    df = bars([100] * 4)
    with pytest.raises(ValueError, match="sum to"):
        run_backtest(Scripted({1: {"B-X_USDT": 1.5}}), {"B-X_USDT": df}, ZERO, 100)
    with pytest.raises(ValueError, match="unknown"):
        run_backtest(Scripted({1: {"B-Y_USDT": 1.0}}), {"B-X_USDT": df}, ZERO, 100)
    with pytest.raises(ValueError, match="Negative"):
        run_backtest(Scripted({1: {"B-X_USDT": -0.1}}), {"B-X_USDT": df}, ZERO, 100)
    with pytest.raises(ValueError, match="Mixed quote"):
        run_backtest(BuyAndHold(), {"B-X_USDT": df, "I-X_INR": df}, ZERO, 100)


def test_deterministic():
    rng = np.random.default_rng(1)
    o = 100 * np.cumprod(1 + rng.normal(0, 0.02, 200))
    df = bars(o, o * 1.001)
    cfg = CostSettings()
    r1 = run_backtest(BuyAndHold(), {"B-X_USDT": df}, cfg, 1000)
    r2 = run_backtest(BuyAndHold(), {"B-X_USDT": df}, cfg, 1000)
    pd.testing.assert_frame_equal(r1.equity, r2.equity)
