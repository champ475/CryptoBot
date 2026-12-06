from conftest import make_candles

from ctrader.data.store import last_open_time, load_candles, upsert_candles

H = 3_600_000
T0 = 1_600_000_000_000 - (1_600_000_000_000 % H)


def test_upsert_is_idempotent(conn):
    candles = make_candles(T0, H, 10)
    assert upsert_candles(conn, "x", "B-BTC_USDT", "1h", candles) == 10
    assert upsert_candles(conn, "x", "B-BTC_USDT", "1h", candles) == 0
    assert conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0] == 10


def test_load_returns_sorted_utc_frame(conn):
    upsert_candles(conn, "x", "P", "1h", list(reversed(make_candles(T0, H, 5))))
    df = load_candles(conn, "x", "P", "1h")
    assert len(df) == 5
    assert df.index.is_monotonic_increasing
    assert str(df.index.tz) == "UTC"
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


def test_last_open_time(conn):
    assert last_open_time(conn, "x", "P", "1h") is None
    upsert_candles(conn, "x", "P", "1h", make_candles(T0, H, 3))
    assert last_open_time(conn, "x", "P", "1h") == T0 + 2 * H


def test_series_are_isolated_by_pair_and_interval(conn):
    upsert_candles(conn, "x", "A", "1h", make_candles(T0, H, 3))
    upsert_candles(conn, "x", "B", "1h", make_candles(T0, H, 4))
    assert len(load_candles(conn, "x", "A", "1h")) == 3
    assert len(load_candles(conn, "x", "B", "1h")) == 4
    assert load_candles(conn, "x", "A", "1d").empty
