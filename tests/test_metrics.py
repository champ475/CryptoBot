import math

import pandas as pd
import pytest

from ctrader.backtest.engine import BacktestResult
from ctrader.backtest.metrics import compute_metrics, max_drawdown, periods_per_year


def result(equity, trades=None, init=100.0, invested=None):
    idx = pd.date_range("2024-01-01", periods=len(equity), freq="D", tz="UTC")
    df = pd.DataFrame({"equity": equity, "cash": 0.0,
                       "invested": invested if invested is not None else equity}, index=idx)
    cols = ["time", "pair", "side", "qty", "ref_price", "price", "notional", "fee", "tds",
            "realised_gain", "tax"]
    t = pd.DataFrame(trades or [], columns=cols)
    return BacktestResult(df, t, ["B-X_USDT"], "USDT", init)


def sell(gain, fee=1.0, tds=1.0, notional=100.0, tax=None):
    return ["t", "B-X_USDT", "sell", 1, 1, 1, notional, fee, tds, gain,
            max(gain, 0) * 0.3 if tax is None else tax]


def test_periods_per_year():
    assert periods_per_year("1d") == 365 and periods_per_year("4h") == 2190
    with pytest.raises(ValueError):
        periods_per_year("5m")


def test_max_drawdown_single_50pct_drop():
    dd, bars = max_drawdown(pd.Series([100, 120, 60, 80, 120, 130.0]))
    assert dd == pytest.approx(-0.5)
    assert bars == 2  # 60 and 80 are underwater; 120 regains the peak


def test_constant_growth():
    # +1%/day for 365 days from 100
    eq = [100 * 1.01 ** (i + 1) for i in range(365)]
    m = compute_metrics(result(eq), "1d")
    assert m["total_return"] == pytest.approx(1.01**365 - 1)
    assert m["cagr"] == pytest.approx(1.01**365 - 1, rel=0.01)
    assert m["max_drawdown"] == 0
    assert math.isnan(m["calmar"])           # undefined, not 0 or inf
    assert math.isnan(m["sharpe"]) or m["sharpe"] > 100  # near-zero vol (float noise)
    assert m["exposure_pct"] == pytest.approx(100.0)


def test_drawdown_and_calmar():
    eq = [100, 120, 60, 90, 130.0]
    m = compute_metrics(result(eq), "1d")
    assert m["max_drawdown"] == pytest.approx(-0.5)
    assert m["calmar"] == pytest.approx(m["cagr"] / 0.5)


def test_trade_stats_and_costs():
    trades = [sell(100), sell(50), sell(-30), sell(-20)]
    m = compute_metrics(result([100, 110, 120.0], trades), "1d")
    assert m["round_trips"] == 4
    assert m["win_rate"] == pytest.approx(0.5)
    assert m["profit_factor"] == pytest.approx(150 / 50)
    assert m["fees_paid"] == 4 and m["tds_paid"] == 4
    assert m["tax_due"] == pytest.approx(45.0)
    assert m["post_tax_final_equity"] == pytest.approx(120 - 45)
    assert m["post_tax_total_return"] == pytest.approx(-0.25)


def test_no_trades_does_not_crash():
    m = compute_metrics(result([100, 100, 100.0]), "1d")
    assert m["trades"] == 0 and m["total_return"] == 0
    assert math.isnan(m["win_rate"]) and math.isnan(m["profit_factor"])
    assert m["tax_due"] == 0


def test_profit_factor_inf_when_no_losses():
    m = compute_metrics(result([100, 110.0], [sell(10)]), "1d")
    assert m["profit_factor"] == math.inf


def test_exposure():
    m = compute_metrics(result([100, 100, 100, 100.0], invested=[0, 0, 100, 100.0]), "1d")
    assert m["exposure_pct"] == pytest.approx(50.0)


def test_turnover():
    # 2 trades x 1000 notional, mean equity 1000, 1-year span -> (2000/2)/1000 = 1.0 per year
    eq = [1000.0] * 365
    m = compute_metrics(result(eq, [sell(0, notional=1000), sell(0, notional=1000)], init=1000.0), "1d")
    assert m["turnover_per_year"] == pytest.approx(1.0, rel=0.01)
