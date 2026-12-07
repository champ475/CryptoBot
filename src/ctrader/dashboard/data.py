"""Read-only JSON views of paper runs for the dashboard. Never writes to the database."""

from __future__ import annotations

import json
import math
import sqlite3
import time
from collections.abc import Callable

import numpy as np
import pandas as pd

from ctrader.app.paper_report import round_trips, summary
from ctrader.app.paper_store import PaperStore
from ctrader.backtest import costs
from ctrader.config import Settings
from ctrader.data import INTERVAL_MS
from ctrader.data import store as candle_store

DAY_MS = 86_400_000


def _ms(ts) -> int | None:
    if ts is None or (isinstance(ts, float) and math.isnan(ts)) or ts is pd.NaT:
        return None
    return int(pd.Timestamp(ts).value // 1_000_000)


def _clean(v):
    """JSON-safe scalars: NaN/inf -> None, numpy -> python, timestamps -> epoch ms."""
    if isinstance(v, pd.Timestamp):
        return _ms(v)
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def _records(df: pd.DataFrame) -> list[dict]:
    return [{k: _clean(v) for k, v in row.items()} for row in df.to_dict("records")]


def _state(conn: sqlite3.Connection, run_id: str) -> dict:
    return {k: json.loads(v) for k, v in conn.execute(
        "SELECT key, value FROM paper_state WHERE run_id=?", (run_id,)).fetchall()}


def _close_at(conn, exchange: str, pair: str, interval: str, t_ms: int | None) -> float | None:
    df = candle_store.load_clean_candles(conn, exchange, pair, interval)
    if t_ms is not None:
        df = df[df.index <= pd.Timestamp(t_ms, unit="ms", tz="UTC")]
    return float(df["close"].iloc[-1]) if len(df) else None


def list_runs(conn: sqlite3.Connection, active_run_id: str) -> list[dict]:
    """Every run (active first, then newest first) with its headline numbers."""
    rows = conn.execute("SELECT run_id, created_at, strategy, params, pairs, interval, "
                        "initial_inr, initial_cash FROM paper_runs").fetchall()
    out = []
    for run_id, created, strat, params, pairs, interval, inr, cash in rows:
        st = _state(conn, run_id)
        eq = conn.execute("SELECT time_ms, equity FROM paper_equity WHERE run_id=? "
                          "ORDER BY time_ms", (run_id,)).fetchall()
        equity = eq[-1][1] if eq else cash
        series = np.array([cash] + [e for _, e in eq])
        dd = float((series / np.maximum.accumulate(series) - 1).min())
        n_trades = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE run_id=?",
                                (run_id,)).fetchone()[0]
        end = st.get("archived_at") or (eq[-1][0] if eq else created)
        out.append(_clean({
            "run_id": run_id, "active": run_id == active_run_id,
            "status": _status(st, run_id == active_run_id),
            "strategy": strat, "params": json.loads(params), "pairs": json.loads(pairs),
            "interval": interval, "started": created, "ended": st.get("archived_at"),
            "days": (end - created) / DAY_MS, "initial_inr": inr, "initial_cash": cash,
            "equity": equity, "return": equity / cash - 1 if cash else None,
            "max_drawdown": dd, "trades": n_trades, "bars": len(eq)}))
    out.sort(key=lambda r: (not r["active"], -(r["started"] or 0)))
    return out


def _status(st: dict, active: bool) -> str:
    if st.get("archived_at") or not active:
        return "archived"
    if st.get("halted"):
        return "halted"
    if st.get("paused"):
        return "paused"
    return "running"


def run_detail(conn: sqlite3.Connection, settings: Settings, run_id: str,
               price_fn: Callable[[list[str]], dict[str, float]] | None = None,
               now_ms: int | None = None) -> dict:
    """Everything the dashboard shows for one run. `price_fn` gives live prices (active run);
    without it, or for pairs it cannot price, positions are valued at the last stored close."""
    now_ms = now_ms or int(time.time() * 1000)
    ex = settings.data.exchange
    ps = PaperStore(conn, run_id)
    m = ps.meta()
    st = _state(conn, run_id)
    active = run_id == settings.paper.run_id and not st.get("archived_at")
    pairs, interval = m["pairs"], m["interval"]
    acct = ps.account()
    curve = ps.equity_curve()
    trades = ps.trades()

    # ---- prices: live for the active run, else the close at the archive time ----
    frozen_at = None if active else (st.get("archived_at") or
                                     (_ms(curve.index[-1]) if len(curve) else m["created_at"]))
    live: dict[str, float] = {}
    if active and price_fn is not None:
        try:
            live = price_fn(pairs) or {}
        except Exception:  # noqa: BLE001 - offline: fall back to closes
            live = {}
    prices, price_src = {}, {}
    for p in pairs:
        if p in live:
            prices[p], price_src[p] = live[p], "live"
        else:
            px = _close_at(conn, ex, p, interval, frozen_at)
            if px is not None:
                prices[p], price_src[p] = px, "close"

    # ---- holdings (Kite-style) ----
    holdings, invested_cost, cur_value = [], 0.0, 0.0
    for p, (qty, cost) in sorted(acct["positions"].items()):
        if qty <= 0:
            continue
        ltp = prices.get(p)
        value = qty * ltp if ltp is not None else None
        prev = _close_at(conn, ex, p, "1d", now_ms - DAY_MS) if active else None
        holdings.append({"pair": p, "qty": qty, "avg_cost": cost / qty, "cost": cost, "ltp": ltp,
                         "price_source": price_src.get(p), "value": value,
                         "pnl": value - cost if value is not None else None,
                         "pnl_pct": value / cost - 1 if value is not None and cost else None,
                         "day_change_pct": (ltp / prev - 1) if ltp and prev else None})
        invested_cost += cost
        cur_value += value or 0.0
    cash = acct["cash"]
    equity_now = cash + cur_value
    for h in holdings:
        h["weight"] = (h["value"] or 0.0) / equity_now if equity_now else None

    # ---- P&L figures ----
    initial = m["initial_cash"]
    rt = round_trips(trades)
    realised = float(trades.loc[trades["side"] == "sell", "realised_gain"].sum()) \
        if len(trades) else 0.0
    day_ago = curve[curve.index <= pd.Timestamp(now_ms - DAY_MS, unit="ms", tz="UTC")] \
        if len(curve) else curve
    day_base = float(day_ago["equity"].iloc[-1]) if len(day_ago) else initial
    s = summary(ps, conn, ex, settings.costs.slippage_bps)
    _, exit_f = costs.funding_factors(settings.costs)
    rate = m["usdt_inr_rate"] or 0.0

    # ---- equity curve + equal-weight buy-and-hold of the same pairs, same start money ----
    pts = [{"t": m["created_at"], "equity": initial, "cash": initial, "invested": 0.0}]
    pts += [{"t": _ms(t), "equity": r.equity, "cash": r.cash, "invested": r.invested}
            for t, r in curve.iterrows()]
    if active:
        pts.append({"t": now_ms, "equity": equity_now, "cash": cash, "invested": cur_value,
                    "live": True})
    bench = _benchmark_curve(conn, ex, pairs, interval, [p["t"] for p in pts], initial)
    for p, b in zip(pts, bench, strict=True):
        p["hold"] = b

    # ---- next decision ----
    done = st.get("processed_bar_ms")
    step = INTERVAL_MS.get(interval)
    next_due = done + 2 * step + settings.paper.run_delay_s * 1000 if done and step else None

    risk = settings.paper.risk
    return _clean({
        "run_id": run_id, "active": active, "status": _status(st, active),
        "strategy": m["strategy"], "params": m["params"], "pairs": pairs, "interval": interval,
        "started": m["created_at"], "archived_at": st.get("archived_at"),
        "initial_inr": m["initial_inr"], "initial_cash": initial, "usdt_inr_rate": rate,
        "halt_reason": st.get("halt_reason"), "daemon_seen_ms": st.get("daemon_seen_ms"),
        "processed_bar_ms": done, "next_bar_due_ms": next_due, "now_ms": now_ms,
        "risk": {"max_position_pct": risk.max_position_pct,
                 "max_total_exposure_pct": risk.max_total_exposure_pct,
                 "daily_loss_limit_pct": risk.daily_loss_limit_pct,
                 "max_drawdown_halt_pct": risk.max_drawdown_halt_pct,
                 "price_sanity_pct": risk.price_sanity_pct} if active else None,
        "account": {
            "equity": equity_now, "cash": cash, "invested_cost": invested_cost,
            "current_value": cur_value, "total_pnl": equity_now - initial,
            "total_pnl_pct": equity_now / initial - 1 if initial else None,
            "day_pnl": equity_now - day_base, "day_pnl_pct": equity_now / day_base - 1
            if day_base else None,
            "realised_pnl": realised, "unrealised_pnl": cur_value - invested_cost,
            "inr_estimate": equity_now * rate * exit_f, "peak": st.get("peak"),
            "prices_live": bool(live)},
        "summary": {k: v for k, v in s.items() if k not in ("started", "last_update")},
        "holdings": holdings,
        "prices": prices, "price_source": price_src,
        "curve": pts,
        "trades": _records(trades.drop(columns=["run_id"], errors="ignore")),
        "round_trips": _records(rt),
        "decisions": _decisions(conn, run_id),
        "log": [{"t": t, "level": lvl, "message": msg} for t, lvl, msg in conn.execute(
            "SELECT time_ms, level, message FROM paper_log WHERE run_id=? ORDER BY id DESC "
            "LIMIT 300", (run_id,)).fetchall()],
    })


def _decisions(conn, run_id: str, limit: int = 300) -> list[dict]:
    rows = conn.execute("SELECT time_ms, target, adjusted, reasons FROM paper_decisions "
                        "WHERE run_id=? ORDER BY time_ms DESC LIMIT ?", (run_id, limit)).fetchall()
    return [{"t": t, "target": json.loads(a) if a else None,
             "adjusted": json.loads(b) if b else None, "reasons": json.loads(r)}
            for t, a, b, r in rows]


def _benchmark_curve(conn, ex: str, pairs: list[str], interval: str, times: list[int],
                     start_value: float) -> list[float | None]:
    """Value of start_value split equally across the pairs at the start, before costs."""
    if not times:
        return []
    ts = pd.to_datetime(pd.Series(times), unit="ms", utc=True)
    parts = []
    for p in pairs:
        df = candle_store.load_clean_candles(conn, ex, p, interval)
        if df.empty:
            return [None] * len(times)
        close = df["close"]
        idx = close.index.searchsorted(ts, side="right") - 1
        if idx[0] < 0:
            return [None] * len(times)
        vals = close.to_numpy()[np.clip(idx, 0, None)]
        parts.append(vals / vals[0])
    return list(start_value * np.mean(parts, axis=0))
