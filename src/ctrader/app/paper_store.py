"""SQLite persistence for a paper run. One transaction per processed bar, so a crash can never
leave a half-applied step: on restart the portfolio is rebuilt from the last committed snapshot."""

from __future__ import annotations

import json
import sqlite3
import time

import pandas as pd

from ctrader.backtest.portfolio import Trade

DAY_MS = 86_400_000


def _ms(ts) -> int:
    return int(pd.Timestamp(ts).value // 1_000_000) if not isinstance(ts, int) else ts


class PaperStore:
    def __init__(self, conn: sqlite3.Connection, run_id: str = "default"):
        self.conn, self.run_id = conn, run_id

    # ---- run lifecycle ----
    def exists(self) -> bool:
        return self.conn.execute("SELECT 1 FROM paper_runs WHERE run_id=?",
                                 (self.run_id,)).fetchone() is not None

    def create(self, strategy: str, params: dict, pairs: list[str], interval: str,
               initial_inr: float, initial_cash: float, rate: float | None, account: dict) -> None:
        self.conn.execute(
            "INSERT INTO paper_runs (run_id, created_at, strategy, params, pairs, interval, "
            "initial_inr, initial_cash, usdt_inr_rate, account) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (self.run_id, int(time.time() * 1000), strategy, json.dumps(params), json.dumps(pairs),
             interval, initial_inr, initial_cash, rate, json.dumps(account)))
        self.conn.commit()

    TABLES = ("paper_runs", "paper_trades", "paper_decisions", "paper_equity", "paper_state",
              "paper_log")

    def archive(self) -> str:
        """Keep this run's full history under a new id `<run_id>@<created UTC>` and free the
        active id for a fresh run. Nothing is deleted."""
        created = pd.Timestamp(self.meta()["created_at"], unit="ms", tz="UTC")
        new_id = f"{self.run_id}@{created:%Y%m%d-%H%M%S}"
        n = 1
        while self.conn.execute("SELECT 1 FROM paper_runs WHERE run_id=?", (new_id,)).fetchone():
            n += 1
            new_id = f"{self.run_id}@{created:%Y%m%d-%H%M%S}-{n}"
        with self.conn:
            for t in self.TABLES:
                self.conn.execute(f"UPDATE {t} SET run_id=? WHERE run_id=?", (new_id, self.run_id))
            self.conn.execute("INSERT OR REPLACE INTO paper_state (run_id, key, value) "
                              "VALUES (?, 'archived_at', ?)", (new_id, int(time.time() * 1000)))
        return new_id

    def reset(self) -> None:
        for t in self.TABLES:
            self.conn.execute(f"DELETE FROM {t} WHERE run_id=?", (self.run_id,))
        self.conn.commit()

    def meta(self) -> dict:
        r = self.conn.execute(
            "SELECT strategy, params, pairs, interval, initial_inr, initial_cash, usdt_inr_rate, "
            "created_at FROM paper_runs WHERE run_id=?", (self.run_id,)).fetchone()
        if r is None:
            raise LookupError(f"No paper run {self.run_id!r}. Run `ctrader paper init` first.")
        return {"strategy": r[0], "params": json.loads(r[1]), "pairs": json.loads(r[2]),
                "interval": r[3], "initial_inr": r[4], "initial_cash": r[5],
                "usdt_inr_rate": r[6], "created_at": r[7]}

    def account(self) -> dict:
        r = self.conn.execute("SELECT account FROM paper_runs WHERE run_id=?",
                              (self.run_id,)).fetchone()
        if r is None:
            raise LookupError(f"No paper run {self.run_id!r}")
        return json.loads(r[0])

    # ---- key/value state (paused, halted, peak, processed bars ...) ----
    def get(self, key: str, default=None):
        r = self.conn.execute("SELECT value FROM paper_state WHERE run_id=? AND key=?",
                              (self.run_id, key)).fetchone()
        return json.loads(r[0]) if r else default

    def set(self, key: str, value, commit: bool = True) -> None:
        self.conn.execute("INSERT OR REPLACE INTO paper_state (run_id, key, value) VALUES (?,?,?)",
                          (self.run_id, key, json.dumps(value)))
        if commit:
            self.conn.commit()

    def log(self, level: str, message: str) -> None:
        self.conn.execute("INSERT INTO paper_log (run_id, time_ms, level, message) VALUES (?,?,?,?)",
                          (self.run_id, int(time.time() * 1000), level, message[:2000]))
        self.conn.commit()

    # ---- one processed bar, atomically ----
    def save_step(self, time_ms: int, trades: list[Trade], spreads: dict[str, float],
                  target, adjusted, reasons: list[str], equity: float, cash: float,
                  invested: float, account: dict, state: dict) -> None:
        with self.conn:  # one transaction: all of it or none of it
            for t in trades:
                self.conn.execute(
                    "INSERT INTO paper_trades (run_id, time_ms, pair, side, qty, ref_price, price, "
                    "notional, fee, tds, realised_gain, tax, spread_bps) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (self.run_id, _ms(t.time), t.pair, t.side, t.qty, t.ref_price, t.price,
                     t.notional, t.fee, t.tds, t.realised_gain, t.tax, spreads.get(t.pair)))
            self.conn.execute(
                "INSERT OR REPLACE INTO paper_decisions (run_id, time_ms, target, adjusted, reasons) "
                "VALUES (?,?,?,?,?)",
                (self.run_id, time_ms, None if target is None else json.dumps(target),
                 None if adjusted is None else json.dumps(adjusted), json.dumps(reasons)))
            self.conn.execute(
                "INSERT OR REPLACE INTO paper_equity (run_id, time_ms, equity, cash, invested) "
                "VALUES (?,?,?,?,?)", (self.run_id, time_ms, equity, cash, invested))
            self.conn.execute("UPDATE paper_runs SET account=? WHERE run_id=?",
                              (json.dumps(account), self.run_id))
            for k, v in state.items():
                self.conn.execute(
                    "INSERT OR REPLACE INTO paper_state (run_id, key, value) VALUES (?,?,?)",
                    (self.run_id, k, json.dumps(v)))

    # ---- reads for status / comparison ----
    def trades(self) -> pd.DataFrame:
        df = pd.read_sql_query("SELECT * FROM paper_trades WHERE run_id=? ORDER BY id",
                               self.conn, params=(self.run_id,))
        if not df.empty:
            df["time"] = pd.to_datetime(df.pop("time_ms"), unit="ms", utc=True)
        return df

    def equity_curve(self) -> pd.DataFrame:
        df = pd.read_sql_query("SELECT time_ms, equity, cash, invested FROM paper_equity "
                               "WHERE run_id=? ORDER BY time_ms", self.conn, params=(self.run_id,))
        if not df.empty:
            df["time"] = pd.to_datetime(df.pop("time_ms"), unit="ms", utc=True)
            df = df.set_index("time")
        return df

    def recent_log(self, n: int = 10) -> list[tuple]:
        return self.conn.execute(
            "SELECT time_ms, level, message FROM paper_log WHERE run_id=? ORDER BY id DESC LIMIT ?",
            (self.run_id, n)).fetchall()
