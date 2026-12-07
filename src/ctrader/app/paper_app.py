"""Live paper-trading orchestration: sync candles, decide on each closed bar, fill at live prices."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable

import pandas as pd

from ctrader.app.paper_store import PaperStore
from ctrader.app.runner import Runner, StepResult
from ctrader.backtest import costs
from ctrader.broker.paper import PaperBroker
from ctrader.config import Settings
from ctrader.data import INTERVAL_MS, store
from ctrader.data.coindcx_client import CoinDCXClient
from ctrader.data.downloader import sync_all, sync_recent
from ctrader.risk.manager import RiskManager
from ctrader.strategies import get_strategy

log = logging.getLogger(__name__)
RATE_PAIR = "I-USDT_INR"


def _mid_and_spread(book: dict) -> tuple[float, float]:
    if not book["bids"] or not book["asks"]:
        raise ValueError("empty order book")
    bid, ask = book["bids"][0][0], book["asks"][0][0]
    mid = (bid + ask) / 2.0
    return mid, (ask - bid) / mid * 10_000.0


class BookPrices:
    """Live reference prices: the mid of each pair's order book (the broker adds slippage)."""

    def __init__(self, client: CoinDCXClient):
        self.client = client

    def quote(self, pairs: list[str]) -> tuple[dict[str, float], dict[str, float]]:
        mids, spreads = {}, {}
        for p in pairs:
            mids[p], spreads[p] = _mid_and_spread(self.client.get_orderbook(p))
        return mids, spreads


def init_run(conn: sqlite3.Connection, settings: Settings, rate: float | None = None,
             client: CoinDCXClient | None = None, reset: bool = False,
             discard: bool = False) -> dict:
    """Create the paper account: INR converted to USDT with the modelled funding costs.
    With reset, the existing run is archived (kept for the dashboard's history) unless discard."""
    pc = settings.paper
    ps = PaperStore(conn, pc.run_id)
    archived = None
    if ps.exists():
        if not reset:
            raise FileExistsError(f"Paper run {pc.run_id!r} already exists; use --reset to "
                                  "archive it and start a new one.")
        if discard:
            ps.reset()
        else:
            archived = ps.archive()
    if pc.strategy not in __import__("ctrader.strategies", fromlist=["REGISTRY"]).REGISTRY:
        raise KeyError(f"Unknown strategy {pc.strategy!r}")
    strat = get_strategy(pc.strategy, **pc.params)  # fail now, not on the first bar
    if pc.live_window and not getattr(strat, "supports_window", False):
        raise ValueError(f"{pc.strategy!r} counts bars, so it cannot run on a sliding live window "
                         "(paper.live_window). Use a chart strategy, e.g. trend_pullback.")
    rate = rate or pc.usdt_inr_rate
    if rate is None:
        rate = _mid_and_spread((client or CoinDCXClient()).get_orderbook(RATE_PAIR))[0]
    entry, _ = costs.funding_factors(settings.costs)
    initial_cash = pc.initial_inr * entry / rate
    ps.create(pc.strategy, pc.params, pc.pairs, pc.interval, pc.initial_inr, initial_cash, rate,
              {"cash": initial_cash, "positions": {}})
    ps.set("peak", initial_cash, commit=False)
    ps.set("paused", False)
    ps.log("INFO", f"init: INR {pc.initial_inr:,.0f} -> {initial_cash:,.2f} USDT at {rate:.2f}")
    return {"initial_inr": pc.initial_inr, "initial_cash": initial_cash, "rate": rate,
            "archived_as": archived}


class PaperApp:
    def __init__(self, conn: sqlite3.Connection, settings: Settings,
                 client: CoinDCXClient | None = None, notifier=None,
                 now_fn: Callable[[], float] = time.time, prices=None, sync: bool = True):
        self.conn, self.settings, self.now_fn, self.do_sync = conn, settings, now_fn, sync
        self.client = client
        self.notifier = notifier
        self.store = PaperStore(conn, settings.paper.run_id)
        self.meta = self.store.meta()
        self.pairs, self.interval = self.meta["pairs"], self.meta["interval"]
        self.prices = prices or BookPrices(client or CoinDCXClient())
        self.strategy = get_strategy(self.meta["strategy"], **self.meta["params"])
        self.strategy.reset()
        self.broker = PaperBroker.from_snapshot(settings.costs, self.store.account())
        rules = {}
        for p in self.pairs:
            r = costs.load_market_rules(conn, settings.data.exchange, p)
            if r:
                rules[p] = r
        self.runner = Runner(self.strategy, self.broker, RiskManager(settings.paper.risk),
                             self.store, settings.backtest.min_rebalance_weight, rules, notifier,
                             settings.paper.risk.price_sanity_pct)

    # ---- timing ----
    def due_ms(self) -> int:
        """Earliest time (ms) the next bar can be processed; 0 means now (nothing processed yet)."""
        done = self.store.get("processed_bar_ms")
        if done is None:
            return 0
        step = INTERVAL_MS[self.interval]
        return done + 2 * step + self.settings.paper.run_delay_s * 1000

    def heartbeat_message(self) -> str | None:
        """One alert per late bar: the expected bar has not been processed within the grace."""
        now_ms, due = int(self.now_fn() * 1000), self.due_ms()
        late = now_ms - due - self.settings.paper.heartbeat_grace_s * 1000
        if due and late > 0 and self.store.get("heartbeat_for") != due:
            self.store.set("heartbeat_for", due)
            return (f"HEARTBEAT: bar due {pd.Timestamp(due, unit='ms', tz='UTC'):%Y-%m-%d %H:%M} UTC "
                    f"is {late // 60000} min late. Check data sync and the PC.")
        return None

    # ---- data ----
    def _sync(self) -> None:
        s = self.settings
        if s.paper.live_window:
            sync_recent(self.conn, self.client or CoinDCXClient(s.data.min_request_interval_s),
                        s.data.exchange, self.pairs, self.interval,
                        min(s.paper.live_window, s.data.request_limit))
            return
        derived = {k: (v.source, v.rule) for k, v in s.data.derived_intervals.items()}
        native = [self.interval] if self.interval in s.data.native_intervals else \
            [s.data.derived_intervals[self.interval].source]
        sync_all(self.conn, self.client or CoinDCXClient(s.data.min_request_interval_s),
                 s.data.exchange, self.pairs, native, derived, s.data.request_limit)

    def _latest_common_bar(self) -> tuple[int, dict[str, pd.DataFrame]] | None:
        ex, window = self.settings.data.exchange, self.settings.paper.live_window
        since = None
        if window:
            since = int(self.now_fn() * 1000) - (window + 1) * INTERVAL_MS[self.interval]
        frames = {p: store.load_clean_candles(self.conn, ex, p, self.interval, since)
                  for p in self.pairs}
        if any(df.empty for df in frames.values()):
            return None
        newest = max(int(df.index[-1].value // 1_000_000) for df in frames.values())
        if any(int(df.index[-1].value // 1_000_000) != newest for df in frames.values()):
            return None  # a pair is behind; wait for its candle rather than decide on mixed bars
        return newest, frames

    # ---- the main entry point ----
    def tick(self, force: bool = False) -> StepResult | None:
        """Process the newest closed bar if it is due and not yet processed. Idempotent."""
        now_ms = int(self.now_fn() * 1000)
        if not force and now_ms < self.due_ms():
            return None
        if self.do_sync:
            self._sync()
        latest = self._latest_common_bar()
        if latest is None:
            self.store.log("WARN", "waiting: candles missing or pairs on different bars")
            return None
        bar_ms, history = latest
        done = self.store.get("processed_bar_ms")
        if done is not None and bar_ms <= done:
            return None
        prices, spreads = self.prices.quote(self.pairs)
        last_close = {p: float(df["close"].iloc[-1]) for p, df in history.items()}
        res = self.runner.step(history, prices, pd.Timestamp(now_ms, unit="ms", tz="UTC"),
                               spreads, last_close, {"processed_bar_ms": bar_ms})
        self.store.log("INFO", f"bar {pd.Timestamp(bar_ms, unit='ms', tz='UTC'):%Y-%m-%d %H:%M}: "
                               f"{len(res.trades)} trade(s), equity {res.equity:,.2f}"
                               + (f", skipped: {res.skipped}" if res.skipped else ""))
        return res

    # ---- reporting ----
    def status_text(self) -> str:
        m, st = self.meta, self.store
        curve = st.equity_curve()
        acct = self.broker.snapshot()
        equity = float(curve["equity"].iloc[-1]) if len(curve) else m["initial_cash"]
        _, exit_f = costs.funding_factors(self.settings.costs)
        rate = m["usdt_inr_rate"] or 0.0
        done = st.get("processed_bar_ms")
        lines = [
            (f"Paper run '{st.run_id}': {m['strategy']} {m['params']} on {', '.join(self.pairs)} "
            f"({self.interval})"),
            (f"State: {'HALTED (' + str(st.get('halt_reason')) + ')' if st.get('halted') else 'running'}"
            f"{', PAUSED' if st.get('paused') else ''}"),
            f"Last bar processed: {pd.Timestamp(done, unit='ms', tz='UTC'):%Y-%m-%d %H:%M} UTC (bar open)"
            if done else "Last bar processed: none yet",
            (f"Equity: {equity:,.2f} USDT (started {m['initial_cash']:,.2f}, "
            f"{equity / m['initial_cash'] - 1:+.2%}); cash {acct['cash']:,.2f}"),
            (f"Approx. INR if cashed out at the start rate {rate:.2f}: "
            f"{equity * rate * exit_f:,.0f} (started {m['initial_inr']:,.0f})"),
            f"Trades so far: {len(st.trades())}; peak equity {st.get('peak', equity):,.2f}",
        ]
        return "\n".join(lines)

    def report_dir(self):
        return self.settings.reports_dir / "paper" / self.store.run_id

    def export_reports(self):
        """Refresh the CSV/Markdown files in reports/paper/<run_id>/ (read-only on the DB)."""
        from ctrader.app.paper_report import export
        return export(self.store, self.conn, self.report_dir(), self.settings.data.exchange,
                      self.settings.costs.slippage_bps)

    def positions_text(self) -> str:
        pos = self.broker.snapshot()["positions"]
        if not pos:
            return "No open positions (all cash)."
        return "\n".join(f"{p}: {q:.6g} (cost {c:,.2f})" for p, (q, c) in sorted(pos.items()))
