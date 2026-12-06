from conftest import FakeSource, make_candles

from ctrader.data.downloader import backfill, derive_interval, update
from ctrader.data.store import load_candles, upsert_candles
from ctrader.data.validate import validate_candles

H = 3_600_000
D = 24 * H
T0 = 1_600_000_000_000 - (1_600_000_000_000 % D)  # day-aligned


def test_backfill_pages_through_all_history(conn):
    candles = make_candles(T0, H, 2500)  # needs 3 pages at limit=1000
    now = T0 + 2500 * H + 5
    src = FakeSource(candles)
    n = backfill(conn, src, "x", "P", "1h", limit=1000, now_ms=now, min_start_ms=T0 - 10 * D)
    assert n == 2500
    df = load_candles(conn, "x", "P", "1h")
    assert len(df) == 2500 and validate_candles(df, "1h").ok


def test_backfill_twice_adds_nothing(conn):
    candles = make_candles(T0, H, 1200)
    now = T0 + 1200 * H + 5
    src = FakeSource(candles)
    backfill(conn, src, "x", "P", "1h", now_ms=now, min_start_ms=T0 - 5 * D)
    assert backfill(conn, src, "x", "P", "1h", now_ms=now, min_start_ms=T0 - 5 * D) == 0


def test_forming_candle_is_never_stored(conn):
    candles = make_candles(T0, H, 10)
    now = T0 + 9 * H + 1000  # last candle (index 9) is still forming
    backfill(conn, FakeSource(candles), "x", "P", "1h", now_ms=now, min_start_ms=T0 - D)
    assert len(load_candles(conn, "x", "P", "1h")) == 9


def test_update_fetches_only_new_candles(conn):
    candles = make_candles(T0, H, 100)
    upsert_candles(conn, "x", "P", "1h", candles[:60])
    now = T0 + 100 * H + 5
    n = update(conn, FakeSource(candles), "x", "P", "1h", now_ms=now)
    assert n == 40
    assert len(load_candles(conn, "x", "P", "1h")) == 100


def test_derive_4h_from_1h_drops_incomplete_bins(conn):
    # start at 01:00 so the first 4h bin (00:00-04:00) is incomplete; 11 candles -> 2 full bins
    upsert_candles(conn, "x", "P", "1h", make_candles(T0 + H, H, 11))
    assert derive_interval(conn, "x", "P", "1h", "4h", "4h") == 2
    df = load_candles(conn, "x", "P", "4h")
    assert len(df) == 2
    first = df.iloc[0]
    assert first["open"] == 100 + 3        # 04:00 candle is the 4th source candle (index 3)
    assert first["close"] == 100 + 6 + 1   # last source candle in bin: close = p+1
    assert first["high"] == 100 + 6 + 2
    assert first["volume"] == 40.0
