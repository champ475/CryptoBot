"""One decision step: strategy -> risk manager -> broker -> persisted atomically -> alerts.

`Runner.step` is the only place a paper trade can happen, and it is used identically by the live
loop and by the replay that is compared with the backtester.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pandas as pd

from ctrader.app.paper_store import DAY_MS, PaperStore, _ms
from ctrader.backtest.costs import MarketRules
from ctrader.backtest.engine import check_weights
from ctrader.backtest.portfolio import Trade
from ctrader.broker.paper import PaperBroker
from ctrader.risk.manager import RiskContext, RiskManager
from ctrader.strategies.base import Strategy

log = logging.getLogger(__name__)


@dataclass
class StepResult:
    time_ms: int
    target: dict | None
    adjusted: dict | None
    reasons: list[str]
    trades: list[Trade]
    equity: float
    halted: bool
    skipped: str | None = None
    messages: list[str] = field(default_factory=list)


def _fmt_trade(t: Trade, quote: str = "USDT") -> str:
    return (f"{t.side.upper()} {t.qty:.6g} {t.pair} @ {t.price:,.4f} "
            f"(value {t.notional:,.2f} {quote}, fee {t.fee:,.4f}"
            + (f", TDS {t.tds:,.4f}" if t.side == "sell" else "") + ")")


class Runner:
    def __init__(self, strategy: Strategy, broker: PaperBroker, risk: RiskManager,
                 store: PaperStore, min_rebalance_weight: float = 0.01,
                 rules: dict[str, MarketRules] | None = None, notifier=None,
                 price_sanity_pct: float = 10.0):
        self.strategy, self.broker, self.risk, self.store = strategy, broker, risk, store
        self.min_w, self.rules = min_rebalance_weight, rules or {}
        self.notifier, self.sanity = notifier, price_sanity_pct

    def _alert(self, text: str) -> None:
        if self.notifier is not None:
            self.notifier.send(text)

    def step(self, history: dict[str, pd.DataFrame], prices: dict[str, float], now,
             spreads: dict[str, float] | None = None, last_close: dict[str, float] | None = None,
             extra_state: dict | None = None) -> StepResult:
        """Decide on closed-bar `history`, then trade at `prices` (the next bar's open / live mid)."""
        st, spreads = self.store, spreads or {}
        now_ms = _ms(now)
        equity = self.broker.equity(prices)
        peak = max(st.get("peak", equity), equity)
        day = now_ms // DAY_MS
        day_start = st.get("day_start", equity) if st.get("day") == day else equity
        halted = bool(st.get("halted", False))
        state = {"peak": peak, "day": day, "day_start": day_start, **(extra_state or {})}
        weights_now = {p: self.broker.qty(p) * prices[p] / equity for p in prices
                       if equity > 0 and self.broker.qty(p) > 0}

        def finish(target, adjusted, reasons, trades, skipped=None, msgs=None) -> StepResult:
            eq = self.broker.equity(prices)
            state["peak"] = max(peak, eq)
            snap = self.broker.snapshot()
            self.store.save_step(now_ms, trades, spreads, target, adjusted, reasons, eq,
                                 self.broker.cash, self.broker.invested(prices), snap, state)
            for t in trades:
                self._alert(_fmt_trade(t))
            return StepResult(now_ms, target, adjusted, reasons, trades, eq,
                              bool(state.get("halted", halted)), skipped, msgs or [])

        if st.get("paused", False):
            return finish(None, None, ["paused by owner"], [], "paused")

        if last_close:
            for p, px in prices.items():
                ref = last_close.get(p)
                if ref and abs(px / ref - 1.0) * 100.0 > self.sanity:
                    msg = (f"price sanity: {p} live {px:,.4f} vs last close {ref:,.4f} "
                           f"(> {self.sanity:g}%), skipped trading this bar")
                    self._alert(msg)
                    return finish(None, None, [msg], [], "price sanity")

        target = self.strategy.target_weights(history)
        if target is not None:
            check_weights(target, set(prices))
        ctx = RiskContext(equity, peak, day_start, weights_now, halted)
        decision = self.risk.adjust(target, ctx)
        msgs: list[str] = []
        notes = [f"strategy: {n}" for n in getattr(self.strategy, "notes", [])]
        for n in notes:
            log.info(n)
        if decision.halt and not halted:
            state["halted"] = True
            state["halt_reason"] = decision.reasons[0] if decision.reasons else "halt"
            msgs.append(state["halt_reason"])
            self._alert("HALT: " + state["halt_reason"] + " Use /resume after reviewing.")
        trades: list[Trade] = []
        if decision.weights is not None:
            trades = self.broker.rebalance(now, decision.weights, prices, self.min_w, self.rules)
        for r in decision.reasons:
            log.info("risk: %s", r)
        # strategy notes are saved with the decision: why it bought, sold or skipped
        return finish(target, decision.weights, notes + decision.reasons, trades, None, msgs)
