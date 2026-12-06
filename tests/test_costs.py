import json

import pytest

from ctrader.backtest import costs
from ctrader.backtest.costs import MarketRules
from ctrader.config import CostSettings

CFG = CostSettings()  # INR 0.50, USDT 0.17, GST 18, TDS 1, tax 30


def test_quote_of():
    assert costs.quote_of("B-BTC_USDT") == "USDT"
    assert costs.quote_of("I-ETH_INR") == "INR"
    with pytest.raises(ValueError):
        costs.quote_of("BTCUSDT")


def test_fee_includes_gst():
    assert costs.fee_rate("INR", CFG) == pytest.approx(0.0059)
    assert costs.fee_rate("USDT", CFG) == pytest.approx(0.002006)
    assert costs.fee(100_000, "INR", CFG) == pytest.approx(590.0)


def test_unknown_quote_raises():
    with pytest.raises(ValueError):
        costs.fee(100, "EUR", CFG)


def test_slippage_moves_against_trader():
    assert costs.apply_slippage(100, "buy", 5) == pytest.approx(100.05)
    assert costs.apply_slippage(100, "sell", 5) == pytest.approx(99.95)
    assert costs.apply_slippage(100, "buy", 0) == 100
    with pytest.raises(ValueError):
        costs.apply_slippage(100, "hold", 5)


def test_tds():
    assert costs.tds(50_000, CFG) == pytest.approx(500.0)


def test_tax_only_on_positive_gain():
    assert costs.tax_on_gain(1000, CFG) == pytest.approx(300.0)
    assert costs.tax_on_gain(0, CFG) == 0
    assert costs.tax_on_gain(-500, CFG) == 0


def test_round_qty_floors_with_float_tolerance():
    assert costs.round_qty(0.3, 0.1) == pytest.approx(0.3)  # 0.3/0.1 = 2.999..
    assert costs.round_qty(1.23456, 0.01) == pytest.approx(1.23)
    assert costs.round_qty(0.000019, 1e-5) == pytest.approx(1e-5)
    assert costs.round_qty(0.000009, 1e-5) == 0
    assert costs.round_qty(1.2345, None) == 1.2345
    assert costs.round_qty(7.9, 1) == 7


def test_min_notional():
    rules = MarketRules(min_notional=5, min_quantity=1e-5, step=1e-5)
    assert costs.meets_min_notional(0.001, 50_000, rules)  # 50 >= 5
    assert not costs.meets_min_notional(0.00001, 50_000, rules)  # 0.5 < 5
    assert not costs.meets_min_notional(0, 100, rules)
    assert costs.meets_min_notional(0.5, 100, None)


def test_load_market_rules(conn):
    assert costs.load_market_rules(conn, "coindcx", "B-BTC_USDT") is None
    d = {"pair": "B-BTC_USDT", "min_notional": 5, "min_quantity": 1e-5, "step": 1e-5}
    conn.execute(
        "INSERT INTO market_snapshots VALUES (?,?,?,?)", ("coindcx", 1, "B-BTC_USDT", json.dumps(d))
    )
    d["min_notional"] = 10
    conn.execute(
        "INSERT INTO market_snapshots VALUES (?,?,?,?)", ("coindcx", 2, "B-BTC_USDT", json.dumps(d))
    )
    rules = costs.load_market_rules(conn, "coindcx", "B-BTC_USDT")
    assert rules == MarketRules(min_notional=10, min_quantity=1e-5, step=1e-5)  # latest wins
