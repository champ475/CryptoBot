"""Replay history through the SAME Runner the live loop uses, to compare against the backtester."""

from __future__ import annotations

import sqlite3

import pandas as pd

from ctrader.app.paper_store import PaperStore
from ctrader.app.runner import Runner
from ctrader.backtest.costs import MarketRules
from ctrader.broker.paper import PaperBroker
from ctrader.config import CostSettings, RiskSettings
from ctrader.db import init_schema
from ctrader.risk.manager import RiskManager
from ctrader.strategies.base import Strategy

NO_LIMITS = RiskSettings(max_position_pct=100, max_total_exposure_pct=100,
                         daily_loss_limit_pct=1e9, max_drawdown_halt_pct=1e9,
                         price_sanity_pct=1e9)


def replay(strategy: Strategy, candles: dict[str, pd.DataFrame], cfg: CostSettings,
           capital: float, min_rebalance_weight: float = 0.01,
           rules: dict[str, MarketRules] | None = None,
           limits: RiskSettings = NO_LIMITS) -> tuple[PaperStore, PaperBroker]:
    """Feed bars one at a time: decide on bars < i, fill at bar i's open (as live does).

    Requires all pairs to share the same timestamps (the live loop also waits for aligned bars).
    """
    pairs = sorted(candles)
    index = candles[pairs[0]].index
    if any(not candles[p].index.equals(index) for p in pairs):
        raise ValueError("replay needs identical timestamps for every pair")
    conn = sqlite3.connect(":memory:")
    init_schema(conn)
    store = PaperStore(conn, "replay")
    store.create(strategy.name, {}, pairs, "replay", capital, capital, None,
                 {"cash": capital, "positions": {}})
    broker = PaperBroker(cfg, capital)
    strategy.reset()
    runner = Runner(strategy, broker, RiskManager(limits), store, min_rebalance_weight, rules,
                    None, limits.price_sanity_pct)
    for i in range(1, len(index)):
        history = {p: candles[p].iloc[:i] for p in pairs}
        prices = {p: float(candles[p]["open"].iloc[i]) for p in pairs}
        runner.step(history, prices, index[i])
    return store, broker
