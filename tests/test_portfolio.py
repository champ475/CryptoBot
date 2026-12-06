import pandas as pd
import pytest

from ctrader.backtest.portfolio import InsufficientFunds, InsufficientPosition, Portfolio
from ctrader.config import CostSettings

T = pd.Timestamp("2024-01-01", tz="UTC")
CFG = CostSettings(slippage_bps=0)


def test_buy_then_sell_exact_inr():
    pf = Portfolio(100_000, CFG)
    pf.buy(T, "I-X_INR", 100.0, 100.0)  # notional 10,000 fee 59
    assert pf.cash == pytest.approx(100_000 - 10_059)
    s = pf.sell(T, "I-X_INR", 100.0, 110.0)  # notional 11,000 fee 64.9 tds 110
    assert s.fee == pytest.approx(64.9)
    assert s.tds == pytest.approx(110.0)
    assert s.realised_gain == pytest.approx(11_000 - 64.9 - 10_059)
    assert s.tax == pytest.approx(0.3 * s.realised_gain)
    assert pf.cash == pytest.approx(100_000 - 10_059 + 11_000 - 64.9 - 110)
    assert pf.qty("I-X_INR") == 0


def test_partial_sell_uses_average_cost():
    pf = Portfolio(1e6, CostSettings(slippage_bps=0, fee_pct_by_quote={"USDT": 0.0}))
    pf.buy(T, "B-X_USDT", 10, 100)
    pf.buy(T, "B-X_USDT", 10, 200)  # avg cost 150
    s = pf.sell(T, "B-X_USDT", 5, 180)
    assert s.realised_gain == pytest.approx(5 * 30)
    assert pf.positions["B-X_USDT"].qty == 15
    assert pf.positions["B-X_USDT"].avg_cost == pytest.approx(150)


def test_loss_has_no_tax_and_no_offset():
    pf = Portfolio(1e6, CostSettings(slippage_bps=0, fee_pct_by_quote={"USDT": 0.0}))
    pf.buy(T, "B-X_USDT", 10, 100)
    s = pf.sell(T, "B-X_USDT", 10, 80)
    assert s.realised_gain == pytest.approx(-200)
    assert s.tax == 0


def test_slippage_applied():
    pf = Portfolio(1e6, CostSettings(slippage_bps=10, fee_pct_by_quote={"USDT": 0.0}))
    b = pf.buy(T, "B-X_USDT", 1, 100)
    assert b.price == pytest.approx(100.1) and b.ref_price == 100
    s = pf.sell(T, "B-X_USDT", 1, 100)
    assert s.price == pytest.approx(99.9)


def test_guards():
    pf = Portfolio(100, CFG)
    with pytest.raises(InsufficientFunds):
        pf.buy(T, "B-X_USDT", 10, 100)
    with pytest.raises(InsufficientPosition):
        pf.sell(T, "B-X_USDT", 1, 100)


def test_equity_and_trade_frame():
    pf = Portfolio(1000, CostSettings(slippage_bps=0, fee_pct_by_quote={"USDT": 0.0}))
    assert pf.trades_frame().empty
    pf.buy(T, "B-X_USDT", 5, 100)
    assert pf.equity({"B-X_USDT": 120}) == pytest.approx(500 + 600)
    df = pf.trades_frame()
    assert list(df.columns)[:3] == ["time", "pair", "side"] and len(df) == 1


def test_buy_tolerates_one_float_step_when_cash_is_in_the_millions():
    from conftest import ZERO

    from ctrader.backtest.portfolio import InsufficientFunds, Portfolio

    cash = 8_383_616.53
    pf = Portfolio(cash=cash, cfg=ZERO)
    pf.buy("t", "B-X_USDT", cash / 100.0 * (1 + 2e-16), 100.0)  # total one float step above cash
    assert pf.cash >= 0.0 and pf.cash < 1e-6
    with pytest.raises(InsufficientFunds):
        Portfolio(cash=100.0, cfg=ZERO).buy("t", "B-X_USDT", 1.1, 100.0)
