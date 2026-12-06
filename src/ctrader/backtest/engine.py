"""Bar-by-bar long-only spot backtest. Signal at bar close, fill at NEXT bar open."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ctrader.backtest import costs
from ctrader.backtest.costs import MarketRules
from ctrader.backtest.portfolio import Portfolio
from ctrader.config import CostSettings
from ctrader.strategies.base import Strategy


@dataclass
class BacktestResult:
    equity: pd.DataFrame            # index=bar time; cols: equity, cash, invested
    trades: pd.DataFrame
    pairs: list[str]
    quote: str
    initial_capital: float
    config: dict = field(default_factory=dict)


def check_weights(w: dict[str, float], pairs: set[str]) -> None:
    unknown = set(w) - pairs
    if unknown:
        raise ValueError(f"Strategy returned weights for unknown pairs: {sorted(unknown)}")
    if any(v < 0 or not np.isfinite(v) for v in w.values()):
        raise ValueError("Negative or non-finite weight (long-only spot)")
    if sum(w.values()) > 1.0 + 1e-9:
        raise ValueError(f"Weights sum to {sum(w.values()):.4f} > 1 (no leverage)")


def run_backtest(
    strategy: Strategy,
    candles: dict[str, pd.DataFrame],
    cfg: CostSettings,
    initial_capital: float,
    min_rebalance_weight: float = 0.01,
    trade_start: pd.Timestamp | None = None,
    market_rules: dict[str, MarketRules] | None = None,
    liquidate_at_end: bool = False,
) -> BacktestResult:
    """Run `strategy` over `candles` (pair -> clean OHLCV, UTC index).

    Bars before `trade_start` are shown to the strategy as warm-up history but nothing is
    traded or recorded there. A decision made at the close of the bar before `trade_start`
    fills at the open of the first traded bar.

    liquidate_at_end: sell every position at the final bar's close (with fees, slippage, TDS)
    so open positions are charged exit costs like closed ones. The last equity row reflects it.
    """
    candles = {p: df for p, df in candles.items() if not df.empty}
    if not candles:
        raise ValueError("No candle data to backtest")
    quotes = {costs.quote_of(p) for p in candles}
    if len(quotes) != 1:
        raise ValueError(f"Mixed quote currencies {sorted(quotes)}; run one quote at a time")
    quote = quotes.pop()
    costs.fee_rate(quote, cfg)  # fail early if no fee configured
    market_rules = market_rules or {}
    pairs = sorted(candles)

    index = candles[pairs[0]].index
    for p in pairs[1:]:
        index = index.union(candles[p].index)
    index = index.sort_values()
    first_active = 0 if trade_start is None else int(index.searchsorted(trade_start))
    if first_active >= len(index):
        raise ValueError("trade_start is after the last bar")

    # per-pair arrays aligned to the union index (NaN where the pair has no bar)
    opens = {p: candles[p]["open"].reindex(index).to_numpy() for p in pairs}
    closes = {p: candles[p]["close"].reindex(index).to_numpy() for p in pairs}
    # number of this pair's bars at or before each union position (for history slicing)
    counts = {p: candles[p].index.searchsorted(index, side="right") for p in pairs}

    strategy.reset()
    pf = Portfolio(cash=initial_capital, cfg=cfg)
    last_close: dict[str, float] = {}
    pending: dict[str, float] | None = None
    rows: list[tuple] = []
    times: list[pd.Timestamp] = []

    for i, t in enumerate(index):
        active = i >= first_active
        # 1. Fill orders decided at the previous bar's close, at THIS bar's open.
        if active and pending:
            bar_open = {p: opens[p][i] for p in pairs if not np.isnan(opens[p][i])}
            mark = {**last_close, **bar_open}
            rebalance(pf, t, pending, bar_open, mark, min_rebalance_weight, market_rules)
            for p in bar_open:
                pending.pop(p, None)  # pairs with no bar stay pending until they trade
        # 2. Mark to market at this bar's close.
        for p in pairs:
            c = closes[p][i]
            if not np.isnan(c):
                last_close[p] = c
        if active:
            eq = pf.equity(last_close)
            inv = pf.invested_value(last_close)
            times.append(t)
            rows.append((eq, pf.cash, inv))
        # 3. Decide with data up to and including this bar; applies to the next bar.
        if i + 1 >= first_active and i + 1 < len(index):
            history = {p: candles[p].iloc[: counts[p][i]] for p in pairs if counts[p][i] > 0}
            w = strategy.target_weights(history)
            if w is not None:
                check_weights(w, set(pairs))
                pending = {p: w.get(p, 0.0) for p in pairs}
            # w is None: keep any still-pending orders, otherwise do nothing

    if liquidate_at_end and times:
        for p in pairs:
            q = pf.qty(p)
            if q > 0:
                pf.sell(times[-1], p, q, last_close[p])
        rows[-1] = (pf.cash, pf.cash, 0.0)

    equity = pd.DataFrame(rows, index=pd.DatetimeIndex(times, name="open_time"),
                          columns=["equity", "cash", "invested"])
    return BacktestResult(
        equity=equity,
        trades=pf.trades_frame(),
        pairs=pairs,
        quote=quote,
        initial_capital=initial_capital,
        config={
            "strategy": strategy.name,
            "fee_pct_by_quote": cfg.fee_pct_by_quote,
            "gst_on_fee_pct": cfg.gst_on_fee_pct,
            "slippage_bps": cfg.slippage_bps,
            "tds_sell_pct": cfg.tds_sell_pct,
            "tax_gain_pct": cfg.tax_gain_pct,
            "funding_factor": costs.funding_factor(quote, cfg),
            "min_rebalance_weight": min_rebalance_weight,
            "liquidate_at_end": liquidate_at_end,
            "first_bar": str(times[0]) if times else None,
            "last_bar": str(times[-1]) if times else None,
        },
    )


def rebalance(pf, t, target, bar_open, mark, min_w, rules) -> None:
    """Move the portfolio to `target` weights at `bar_open` prices (sells first, then buys).

    Shared by the backtester and the paper broker so both trade identically."""
    equity = pf.equity(mark)
    if equity <= 0:
        return
    fee_r = {p: costs.fee_rate(costs.quote_of(p), pf.cfg) for p in bar_open}
    # Sells first so their proceeds are available for buys.
    for p, price in bar_open.items():
        if p not in target:
            continue
        cur_qty = pf.qty(p)
        cur_w = cur_qty * price / equity
        delta = target[p] - cur_w
        if delta >= 0 or cur_qty <= 0:
            continue
        if target[p] > 0 and -delta < min_w:
            continue
        qty = cur_qty if target[p] == 0 else min(cur_qty, -delta * equity / price)
        qty = costs.round_qty(qty, rules[p].step) if p in rules and target[p] != 0 else qty
        sell_price = costs.apply_slippage(price, "sell", pf.cfg.slippage_bps)
        if costs.meets_min_notional(qty, sell_price, rules.get(p)):
            pf.sell(t, p, qty, price)
    for p, price in bar_open.items():
        if p not in target:
            continue
        cur_w = pf.qty(p) * price / equity
        delta = target[p] - cur_w
        if delta <= 0 or delta < min_w:
            continue
        buy_price = costs.apply_slippage(price, "buy", pf.cfg.slippage_bps)
        qty = min(delta * equity / buy_price, pf.cash / (buy_price * (1 + fee_r[p])))
        qty = costs.round_qty(qty, rules[p].step) if p in rules else qty
        if costs.meets_min_notional(qty, buy_price, rules.get(p)):
            pf.buy(t, p, qty, price)
