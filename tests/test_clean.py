from conftest import make_candles

from ctrader.config import load_settings
from ctrader.data.store import load_candles, load_clean_candles, upsert_candles

H = 3_600_000
D = 24 * H
T0 = 1_600_000_000_000 - (1_600_000_000_000 % D)


def test_clean_loader_drops_corrupt_rows(conn):
    c = make_candles(T0, D, 10)
    c[2]["open"], c[2]["high"], c[2]["low"], c[2]["close"] = 484390.0, 1.1, 1.0, 1.03  # wrong asset
    c[5]["time"] += 86_399_000  # 23:59:59 style misaligned timestamp
    c[7]["close"] = 0
    upsert_candles(conn, "x", "P", "1d", c)
    assert len(load_candles(conn, "x", "P", "1d")) == 10
    assert len(load_clean_candles(conn, "x", "P", "1d")) == 7


def test_clean_loader_keeps_good_data_untouched(conn):
    upsert_candles(conn, "x", "P", "1d", make_candles(T0, D, 20))
    assert len(load_clean_candles(conn, "x", "P", "1d")) == 20


def test_config_loads_real_fee_schedule():
    s = load_settings()
    assert s.costs.fee_pct_by_quote["INR"] == 0.50
    assert s.costs.fee_pct_by_quote["USDT"] == 0.17
    assert s.costs.gst_on_fee_pct == 18.0
    assert s.costs.tds_sell_pct == 1.0
    assert "B-BTC_USDT" in s.data.pairs
