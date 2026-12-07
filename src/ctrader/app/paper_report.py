"""Read-only views of a paper run, for watching it while it runs and analysing it afterwards.

Nothing here writes to the database, so it is safe to use while the daemon is running (the
database is in WAL mode: readers never block the writer).

- `trades_table`:  the executed trades as text (CLI and Telegram `/trades`).
- `round_trips`:   each position from first buy to the sell that closes it, with its P&L.
- `summary`:       the numbers needed to judge the run (return, drawdown, costs, execution).
- `export`:        CSV files plus a Markdown summary in `reports/paper/<run_id>/`.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from ctrader.app.paper_store import PaperStore
from ctrader.data import store as candle_store


def trades_table(st: PaperStore, last: int | None = None) -> str:
    df = st.trades()
    if df.empty:
        return "No trades yet."
    if last:
        df = df.tail(last)
    rows = [(f"{'time (UTC)':<16} {'side':<4} {'pair':<11} {'qty':>12} {'price':>12} "
            f"{'value':>10} {'fee':>8} {'gain':>9}")]
    for r in df.itertuples():
        gain = f"{r.realised_gain:,.2f}" if r.side == "sell" else ""
        rows.append(f"{r.time:%Y-%m-%d %H:%M} {r.side:<4} {r.pair:<11} {r.qty:>12.6g} "
                    f"{r.price:>12,.4f} {r.notional:>10,.2f} {r.fee:>8,.4f} {gain:>9}")
    return "\n".join(rows)


def trades_short(st: PaperStore, last: int = 10) -> str:
    """Compact form for Telegram (narrow screens)."""
    df = st.trades()
    if df.empty:
        return "No trades yet."
    lines = [f"Last {min(last, len(df))} of {len(df)} trades (UTC):"]
    for r in df.tail(last).itertuples():
        g = f" gain {r.realised_gain:+,.2f}" if r.side == "sell" else ""
        lines.append(f"{r.time:%m-%d %H:%M} {r.side.upper()} {r.pair} @ {r.price:,.4f} "
                     f"({r.notional:,.0f}){g}")
    return "\n".join(lines)


def round_trips(trades: pd.DataFrame) -> pd.DataFrame:
    """One row per position: opened when a pair goes from flat to held, closed when it is flat
    again. Partial adds/trims stay inside the same row. pnl = sell proceeds after fees minus buy
    cost including fees (before tax; TDS is a tax prepayment, so it is reported separately)."""
    cols = ["pair", "entry_time", "exit_time", "hours", "buys", "sells", "cost", "proceeds",
            "fees", "tds", "pnl", "pnl_pct", "tax", "pnl_after_tax", "status"]
    if trades.empty:
        return pd.DataFrame(columns=cols)
    out, open_ = [], {}
    for r in trades.itertuples():
        pos = open_.setdefault(r.pair, {"qty": 0.0, "max": 0.0, "entry": r.time, "buys": 0,
                                        "sells": 0, "cost": 0.0, "proceeds": 0.0, "fees": 0.0,
                                        "tds": 0.0, "tax": 0.0})
        if r.side == "buy":
            if pos["qty"] <= 0:
                pos["entry"] = r.time
            pos["qty"] += r.qty
            pos["max"] = max(pos["max"], pos["qty"])
            pos["buys"] += 1
            pos["cost"] += r.notional + r.fee
        else:
            pos["qty"] -= r.qty
            pos["sells"] += 1
            pos["proceeds"] += r.notional - r.fee
            pos["tds"] += r.tds
            pos["tax"] += r.tax
        pos["fees"] += r.fee
        if r.side == "sell" and pos["qty"] <= 1e-9 * max(pos["max"], 1e-12):
            out.append(_row(r.pair, pos, r.time, "closed"))
            del open_[r.pair]
    for pair, pos in open_.items():
        if pos["buys"]:
            out.append(_row(pair, pos, None, "open"))
    return pd.DataFrame(out, columns=cols)


def _row(pair: str, p: dict, exit_time, status: str) -> dict:
    pnl = p["proceeds"] - p["cost"] if status == "closed" else np.nan
    return {"pair": pair, "entry_time": p["entry"], "exit_time": exit_time,
            "hours": (exit_time - p["entry"]).total_seconds() / 3600 if exit_time is not None
            else np.nan,
            "buys": p["buys"], "sells": p["sells"], "cost": p["cost"], "proceeds": p["proceeds"],
            "fees": p["fees"], "tds": p["tds"], "pnl": pnl,
            "pnl_pct": pnl / p["cost"] if status == "closed" and p["cost"] else np.nan,
            "tax": p["tax"], "pnl_after_tax": pnl - p["tax"] if status == "closed" else np.nan,
            "status": status}


def _benchmark(conn: sqlite3.Connection, exchange: str, pairs: list[str], interval: str,
               start, end) -> float | None:
    """Equal-weight buy-and-hold of the run's pairs over the same period, before costs."""
    rets = []
    for p in pairs:
        df = candle_store.load_clean_candles(conn, exchange, p, interval)
        if df.empty:
            return None
        a, b = df[df.index <= start], df[df.index <= end]
        if a.empty or b.empty:
            return None
        rets.append(float(b["close"].iloc[-1]) / float(a["close"].iloc[-1]) - 1.0)
    return float(np.mean(rets)) if rets else None


def summary(st: PaperStore, conn: sqlite3.Connection, exchange: str = "coindcx",
            modelled_slippage_bps: float = 5.0) -> dict:
    m = st.meta()
    trades, curve = st.trades(), st.equity_curve()
    rt = round_trips(trades)
    closed = rt[rt["status"] == "closed"]
    start_cash = m["initial_cash"]
    eq = pd.concat([pd.Series([start_cash]), curve["equity"].reset_index(drop=True)]) \
        if len(curve) else pd.Series([start_cash])
    dd = float((eq / eq.cummax() - 1.0).min())
    equity = float(eq.iloc[-1])
    created = pd.Timestamp(m["created_at"], unit="ms", tz="UTC")
    last = curve.index[-1] if len(curve) else created
    dec = pd.read_sql_query("SELECT reasons FROM paper_decisions WHERE run_id=?", conn,
                            params=(st.run_id,))
    # risk interventions only; "strategy: ..." notes explain the strategy's own choices
    interventions = int(sum(any(not x.startswith("strategy:") for x in json.loads(r))
                            for r in dec["reasons"])) if len(dec) else 0
    spreads = trades["spread_bps"].dropna() if not trades.empty else pd.Series(dtype=float)
    slip = ((trades["price"] / trades["ref_price"] - 1.0).abs() * 1e4) if not trades.empty \
        else pd.Series(dtype=float)
    bench = _benchmark(conn, exchange, m["pairs"], m["interval"], created, last) \
        if len(curve) else None
    return {
        "run_id": st.run_id, "strategy": m["strategy"], "params": m["params"],
        "pairs": m["pairs"], "interval": m["interval"],
        "started": created, "last_update": last,
        "days": (last - created).total_seconds() / 86400,
        "bars_processed": len(curve),
        "initial_cash": start_cash, "equity": equity, "return": equity / start_cash - 1.0,
        "max_drawdown": dd,
        "benchmark_return": bench,
        "trades": len(trades),
        "buys": int((trades["side"] == "buy").sum()) if len(trades) else 0,
        "sells": int((trades["side"] == "sell").sum()) if len(trades) else 0,
        "round_trips_closed": len(closed), "positions_open": int((rt["status"] == "open").sum()),
        "win_rate": float((closed["pnl"] > 0).mean()) if len(closed) else None,
        "avg_trip_pnl_pct": float(closed["pnl_pct"].mean()) if len(closed) else None,
        "best_trip_pnl_pct": float(closed["pnl_pct"].max()) if len(closed) else None,
        "worst_trip_pnl_pct": float(closed["pnl_pct"].min()) if len(closed) else None,
        "avg_hold_hours": float(closed["hours"].mean()) if len(closed) else None,
        "realised_pnl": float(closed["pnl"].sum()) if len(closed) else 0.0,
        "fees": float(trades["fee"].sum()) if len(trades) else 0.0,
        "tds": float(trades["tds"].sum()) if len(trades) else 0.0,
        "tax": float(trades["tax"].sum()) if len(trades) else 0.0,
        "turnover": float(trades["notional"].sum()) if len(trades) else 0.0,
        "half_spread_bps_avg": float(spreads.mean() / 2) if len(spreads) else None,
        "half_spread_bps_max": float(spreads.max() / 2) if len(spreads) else None,
        "applied_slippage_bps": float(slip.mean()) if len(slip) else None,
        "modelled_slippage_bps": modelled_slippage_bps,
        "risk_interventions": interventions,
    }


def _pct(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:+.2%}"


def _num(x, fmt=",.2f") -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else format(x, fmt)


def summary_text(s: dict) -> str:
    slip_ok = (s["half_spread_bps_max"] is None
               or s["half_spread_bps_max"] <= s["modelled_slippage_bps"])
    return "\n".join([
        (f"Paper run '{s['run_id']}': {s['strategy']} {s['params']} on {', '.join(s['pairs'])} "
        f"({s['interval']})"),
        (f"Period: {s['started']:%Y-%m-%d %H:%M} -> {s['last_update']:%Y-%m-%d %H:%M} UTC "
        f"({s['days']:.1f} days, {s['bars_processed']} bars processed)"),
        "",
        "Performance (USDT)",
        f"  Equity {s['equity']:,.2f} from {s['initial_cash']:,.2f}: {_pct(s['return'])}",
        f"  Max drawdown {_pct(s['max_drawdown'])}",
        (f"  Equal-weight buy-and-hold of the same pairs, same period, before costs: "
        f"{_pct(s['benchmark_return'])}"),
        "",
        "Trades",
        (f"  {s['trades']} trades ({s['buys']} buys, {s['sells']} sells); "
        f"{s['round_trips_closed']} closed round trips, {s['positions_open']} open"),
        (f"  Win rate {_pct(s['win_rate']).lstrip('+')}; avg trip {_pct(s['avg_trip_pnl_pct'])}, "
        f"best {_pct(s['best_trip_pnl_pct'])}, worst {_pct(s['worst_trip_pnl_pct'])}; "
        f"avg hold {_num(s['avg_hold_hours'], ',.1f')} h"),
        f"  Realised P&L before tax {_num(s['realised_pnl'])}; turnover {_num(s['turnover'])}",
        "",
        "Costs",
        (f"  Fees incl. GST {_num(s['fees'])}, TDS {_num(s['tds'])} (prepaid tax), "
        f"tax on gains {_num(s['tax'])}"),
        "",
        "Execution (Phase 5 check: observed cost <= modelled)",
        (f"  Observed half-spread avg {_num(s['half_spread_bps_avg'], '.1f')} bps, "
        f"max {_num(s['half_spread_bps_max'], '.1f')} bps vs modelled slippage "
        f"{s['modelled_slippage_bps']:g} bps -> {'OK' if slip_ok else 'WORSE THAN MODELLED'}"),
        f"  Risk-manager interventions: {s['risk_interventions']}",
    ])


def export(st: PaperStore, conn: sqlite3.Connection, out_dir: Path, exchange: str = "coindcx",
           modelled_slippage_bps: float = 5.0) -> Path:
    """Write trades.csv, round_trips.csv, equity.csv, decisions.csv, log.csv and summary.md.
    Files are written to a temp name and renamed, so a reader never sees a half-written file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    trades = st.trades()
    tables = {
        "trades.csv": trades,
        "round_trips.csv": round_trips(trades),
        "equity.csv": st.equity_curve().reset_index(),
        "decisions.csv": _query(conn, "SELECT time_ms, target, adjusted, reasons FROM "
                                      "paper_decisions WHERE run_id=? ORDER BY time_ms", st.run_id),
        "log.csv": _query(conn, "SELECT time_ms, level, message FROM paper_log WHERE run_id=? "
                                "ORDER BY id", st.run_id),
    }
    for name, df in tables.items():
        _atomic_write(out_dir / name, df.to_csv(index=False))
    s = summary(st, conn, exchange, modelled_slippage_bps)
    _atomic_write(out_dir / "summary.md",
                  "# Paper run summary\n\n```\n" + summary_text(s) + "\n```\n\n"
                  "Files: trades.csv (every fill), round_trips.csv (entry to exit per position), "
                  "equity.csv (equity per processed bar), decisions.csv (strategy target vs "
                  "risk-adjusted weights), log.csv (run log). Times are UTC.\n")
    return out_dir


def _query(conn: sqlite3.Connection, sql: str, run_id: str) -> pd.DataFrame:
    df = pd.read_sql_query(sql, conn, params=(run_id,))
    if not df.empty:
        df.insert(0, "time", pd.to_datetime(df.pop("time_ms"), unit="ms", utc=True))
    return df


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
