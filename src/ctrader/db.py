"""SQLite connection and schema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    exchange   TEXT    NOT NULL,
    pair       TEXT    NOT NULL,
    interval   TEXT    NOT NULL,
    open_time  INTEGER NOT NULL,          -- UTC epoch milliseconds
    open       REAL    NOT NULL,
    high       REAL    NOT NULL,
    low        REAL    NOT NULL,
    close      REAL    NOT NULL,
    volume     REAL    NOT NULL,
    PRIMARY KEY (exchange, pair, interval, open_time)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS market_snapshots (
    exchange    TEXT    NOT NULL,
    fetched_at  INTEGER NOT NULL,         -- UTC epoch ms
    pair        TEXT    NOT NULL,
    details     TEXT    NOT NULL,         -- raw JSON from markets_details
    PRIMARY KEY (exchange, fetched_at, pair)
) WITHOUT ROWID;
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()
