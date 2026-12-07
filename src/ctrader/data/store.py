"""Candle persistence in SQLite and loading into DataFrames."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

import pandas as pd

_COLS = ["open", "high", "low", "close", "volume"]


def upsert_candles(
    conn: sqlite3.Connection, exchange: str, pair: str, interval: str, candles: Iterable[dict]
) -> int:
    """Insert candles, ignoring ones already stored. Returns number of NEW rows."""
    rows = [
        (
            exchange,
            pair,
            interval,
            int(c["time"]),
            float(c["open"]),
            float(c["high"]),
            float(c["low"]),
            float(c["close"]),
            float(c["volume"]),
        )
        for c in candles
    ]
    if not rows:
        return 0
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO candles "
        "(exchange, pair, interval, open_time, open, high, low, close, volume) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        rows,
    )
    conn.commit()
    return conn.total_changes - before


def last_open_time(conn: sqlite3.Connection, exchange: str, pair: str, interval: str) -> int | None:
    row = conn.execute(
        "SELECT MAX(open_time) FROM candles WHERE exchange=? AND pair=? AND interval=?",
        (exchange, pair, interval),
    ).fetchone()
    return row[0]


def load_candles(
    conn: sqlite3.Connection, exchange: str, pair: str, interval: str, since_ms: int | None = None
) -> pd.DataFrame:
    """Load candles as a DataFrame indexed by UTC open time (optionally only from `since_ms`)."""
    df = pd.read_sql_query(
        "SELECT open_time, open, high, low, close, volume FROM candles "
        "WHERE exchange=? AND pair=? AND interval=? AND open_time >= ? ORDER BY open_time",
        conn,
        params=(exchange, pair, interval, since_ms or 0),
    )
    df.index = pd.to_datetime(df.pop("open_time"), unit="ms", utc=True)
    df.index.name = "open_time"
    return df[_COLS]


def load_clean_candles(
    conn: sqlite3.Connection, exchange: str, pair: str, interval: str, since_ms: int | None = None
) -> pd.DataFrame:
    """Like load_candles but with corrupt rows removed. USE THIS in backtests and strategies."""
    from ctrader.data.validate import bad_row_mask  # local import avoids a cycle

    df = load_candles(conn, exchange, pair, interval, since_ms)
    if df.empty:
        return df
    return df[~bad_row_mask(df, interval)]


def summary(conn: sqlite3.Connection, exchange: str) -> pd.DataFrame:
    df = pd.read_sql_query(
        "SELECT pair, interval, COUNT(*) AS rows, MIN(open_time) AS first_ms, "
        "MAX(open_time) AS last_ms FROM candles WHERE exchange=? "
        "GROUP BY pair, interval ORDER BY pair, interval",
        conn,
        params=(exchange,),
    )
    df["first"] = pd.to_datetime(df.pop("first_ms"), unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    df["last"] = pd.to_datetime(df.pop("last_ms"), unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M")
    return df
