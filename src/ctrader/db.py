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

-- Phase 4 paper trading. run_id lets several paper runs live in one database.
CREATE TABLE IF NOT EXISTS paper_runs (
    run_id         TEXT PRIMARY KEY,
    created_at     INTEGER NOT NULL,
    strategy       TEXT    NOT NULL,
    params         TEXT    NOT NULL,      -- JSON
    pairs          TEXT    NOT NULL,      -- JSON list
    interval       TEXT    NOT NULL,
    initial_inr    REAL    NOT NULL,
    initial_cash   REAL    NOT NULL,      -- quote currency after INR conversion costs
    usdt_inr_rate  REAL,
    account        TEXT    NOT NULL       -- JSON snapshot: cash and positions (rebuilds the portfolio)
);
CREATE TABLE IF NOT EXISTS paper_trades (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id         TEXT    NOT NULL,
    time_ms        INTEGER NOT NULL,
    pair           TEXT    NOT NULL,
    side           TEXT    NOT NULL,
    qty            REAL    NOT NULL,
    ref_price      REAL    NOT NULL,
    price          REAL    NOT NULL,
    notional       REAL    NOT NULL,
    fee            REAL    NOT NULL,
    tds            REAL    NOT NULL,
    realised_gain  REAL    NOT NULL,
    tax            REAL    NOT NULL,
    spread_bps     REAL                   -- observed book spread when filled (live runs)
);
CREATE TABLE IF NOT EXISTS paper_decisions (
    run_id    TEXT    NOT NULL,
    time_ms   INTEGER NOT NULL,
    target    TEXT,                       -- strategy output (JSON, null = hold)
    adjusted  TEXT,                       -- after the risk manager (JSON, null = hold)
    reasons   TEXT    NOT NULL,           -- JSON list of risk interventions
    PRIMARY KEY (run_id, time_ms)
);
CREATE TABLE IF NOT EXISTS paper_equity (
    run_id    TEXT    NOT NULL,
    time_ms   INTEGER NOT NULL,
    equity    REAL    NOT NULL,
    cash      REAL    NOT NULL,
    invested  REAL    NOT NULL,
    PRIMARY KEY (run_id, time_ms)
);
CREATE TABLE IF NOT EXISTS paper_state (
    run_id  TEXT NOT NULL,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (run_id, key)
);
CREATE TABLE IF NOT EXISTS paper_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id   TEXT    NOT NULL,
    time_ms  INTEGER NOT NULL,
    level    TEXT    NOT NULL,
    message  TEXT    NOT NULL
);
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
