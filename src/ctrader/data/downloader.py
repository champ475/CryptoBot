"""Backfill and incremental update of candles, plus derived intervals (e.g. 4h from 1h)."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable

import pandas as pd

from ctrader.data import INTERVAL_MS
from ctrader.data.coindcx_client import CandleSource
from ctrader.data.store import last_open_time, load_candles, upsert_candles

log = logging.getLogger(__name__)

EARLIEST_MS = 1_483_228_800_000  # 2017-01-01 UTC; nothing on CoinDCX is older
EMPTY_WINDOWS_TO_STOP = 3         # consecutive empty windows going backwards => before listing


def _closed_only(candles: list[dict], step: int, now_ms: int) -> list[dict]:
    """Drop the still-forming candle: its values change until the period ends."""
    return [c for c in candles if c["time"] + step <= now_ms]


def backfill(
    conn: sqlite3.Connection,
    source: CandleSource,
    exchange: str,
    pair: str,
    interval: str,
    limit: int = 1000,
    now_ms: int | None = None,
    min_start_ms: int = EARLIEST_MS,
) -> int:
    """Walk backwards from now (or from the oldest stored candle) until history runs out."""
    step = INTERVAL_MS[interval]
    now_ms = now_ms or int(time.time() * 1000)
    new_rows = 0

    # Newest slice first, so a fresh DB always has recent data even if backfill is interrupted.
    recent = _closed_only(source.get_candles(pair, interval, None, None, limit), step, now_ms)
    new_rows += upsert_candles(conn, exchange, pair, interval, recent)

    row = conn.execute(
        "SELECT MIN(open_time) FROM candles WHERE exchange=? AND pair=? AND interval=?",
        (exchange, pair, interval),
    ).fetchone()
    end = row[0] - 1 if row and row[0] is not None else now_ms
    empty = 0
    while end > min_start_ms and empty < EMPTY_WINDOWS_TO_STOP:
        start = max(end - limit * step, min_start_ms)
        got = _closed_only(source.get_candles(pair, interval, start, end, limit), step, now_ms)
        if got:
            empty = 0
            new_rows += upsert_candles(conn, exchange, pair, interval, got)
            end = min(c["time"] for c in got) - 1
        else:
            empty += 1
            end = start - 1
    return new_rows


def update(
    conn: sqlite3.Connection,
    source: CandleSource,
    exchange: str,
    pair: str,
    interval: str,
    limit: int = 1000,
    now_ms: int | None = None,
) -> int:
    """Fetch candles newer than the latest stored one. Falls back to backfill if empty."""
    step = INTERVAL_MS[interval]
    now_ms = now_ms or int(time.time() * 1000)
    last = last_open_time(conn, exchange, pair, interval)
    if last is None:
        return backfill(conn, source, exchange, pair, interval, limit, now_ms)
    new_rows = 0
    start = last + step
    while start + step <= now_ms:
        end = min(start + limit * step, now_ms)
        got = _closed_only(source.get_candles(pair, interval, start, end, limit), step, now_ms)
        if not got:
            break
        new_rows += upsert_candles(conn, exchange, pair, interval, got)
        start = max(c["time"] for c in got) + step
    return new_rows


def sync_recent(
    conn: sqlite3.Connection,
    source: CandleSource,
    exchange: str,
    pairs: list[str],
    interval: str,
    limit: int = 1000,
    now_ms: int | None = None,
) -> dict[str, int]:
    """Live mode: store only the newest `limit` CLOSED candles per pair (one request each).
    Never walks back through history, so a 1m paper run needs no bulk download. A gap left by
    downtime longer than `limit` bars is kept as a gap (never filled)."""
    step = INTERVAL_MS[interval]
    now_ms = now_ms or int(time.time() * 1000)
    out: dict[str, int] = {}
    for pair in pairs:
        try:
            got = _closed_only(source.get_candles(pair, interval, None, None, limit), step, now_ms)
            out[pair] = upsert_candles(conn, exchange, pair, interval, got)
        except Exception as exc:  # noqa: BLE001  one bad pair must not stop the rest
            log.error("%s %s live sync failed: %s", pair, interval, exc)
            out[pair] = -1
    return out


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Aggregate OHLCV to a coarser interval aligned to UTC; drops incomplete bins."""
    src_step = df.index.to_series().diff().median()
    per_bin = int(pd.Timedelta(rule) / src_step)
    agg = df.resample(rule, origin="epoch", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    counts = df["close"].resample(rule, origin="epoch", label="left", closed="left").count()
    return agg[counts == per_bin]


def derive_interval(
    conn: sqlite3.Connection, exchange: str, pair: str, source_interval: str, rule: str, name: str
) -> int:
    """Build `name` candles (e.g. 4h) from stored `source_interval` candles."""
    df = load_candles(conn, exchange, pair, source_interval)
    if df.empty:
        return 0
    out = resample_ohlcv(df, rule)
    candles = [
        {
            "time": round(ts.timestamp() * 1000),
            "open": r.open,
            "high": r.high,
            "low": r.low,
            "close": r.close,
            "volume": r.volume,
        }
        for ts, r in out.iterrows()
    ]
    return upsert_candles(conn, exchange, pair, name, candles)


def sync_all(
    conn: sqlite3.Connection,
    source: CandleSource,
    exchange: str,
    pairs: list[str],
    native_intervals: list[str],
    derived: dict[str, tuple[str, str]],
    limit: int = 1000,
    progress: Callable[[str], None] = lambda s: None,
) -> dict[tuple[str, str], int]:
    """Download/update every pair x interval, then build derived intervals."""
    result: dict[tuple[str, str], int] = {}
    for pair in pairs:
        for interval in native_intervals:
            try:
                n = update(conn, source, exchange, pair, interval, limit)
            except Exception as exc:  # noqa: BLE001  keep going: one bad pair must not stop the rest
                log.error("%s %s failed: %s", pair, interval, exc)
                n = -1
            result[(pair, interval)] = n
            progress(f"{pair} {interval}: {n} new rows")
        for name, (src, rule) in derived.items():
            n = derive_interval(conn, exchange, pair, src, rule, name)
            result[(pair, name)] = n
            progress(f"{pair} {name} (derived from {src}): {n} new rows")
    return result
