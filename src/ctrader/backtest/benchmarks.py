"""Benchmarks run through the same engine, so they pay the same entry and exit costs."""

from __future__ import annotations

import pandas as pd

from ctrader.backtest.engine import BacktestResult, run_backtest
from ctrader.config import CostSettings
from ctrader.strategies.reference import BuyAndHold, EqualWeightHold


def common_window(candles: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Trim every pair to start when ALL pairs have data (fair equal-weight comparison)."""
    candles = {p: df for p, df in candles.items() if not df.empty}
    start = max(df.index[0] for df in candles.values())
    return {p: df[df.index >= start] for p, df in candles.items()}


def pick_btc(pairs: list[str]) -> str:
    """First pair whose base asset is exactly BTC; otherwise the first pair alphabetically."""
    btc = [p for p in sorted(pairs) if p.split("-", 1)[-1].startswith("BTC_")]
    return btc[0] if btc else min(pairs)


def run_benchmarks(
    candles: dict[str, pd.DataFrame],
    cfg: CostSettings,
    initial_capital: float,
    min_rebalance_weight: float = 0.01,
    trade_start: pd.Timestamp | None = None,
) -> dict[str, BacktestResult]:
    """Buy-and-hold BTC (falls back to the first pair) and equal-weight hold of the universe.

    Both buy at the first traded bar's open and are liquidated at the last close.
    """
    out: dict[str, BacktestResult] = {}
    btc = pick_btc(list(candles))
    kw = {"cfg": cfg, "initial_capital": initial_capital,
          "min_rebalance_weight": min_rebalance_weight, "trade_start": trade_start,
          "liquidate_at_end": True}
    out[f"buy_and_hold {btc}"] = run_backtest(BuyAndHold(btc), {btc: candles[btc]}, **kw)
    if len(candles) > 1:
        out["equal_weight_hold"] = run_backtest(EqualWeightHold(), common_window(candles), **kw)
    return out
