"""Holdout guard, walk-forward windows and parameter sweeps."""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable

import pandas as pd

from ctrader.backtest.engine import run_backtest
from ctrader.backtest.metrics import compute_metrics
from ctrader.config import CostSettings
from ctrader.strategies.base import Strategy

StrategyFactory = Callable[..., Strategy]


def holdout_cutoff(candles: dict[str, pd.DataFrame], months: int) -> pd.Timestamp:
    last = max(df.index[-1] for df in candles.values() if not df.empty)
    return last - pd.DateOffset(months=months)


def split_holdout(
    candles: dict[str, pd.DataFrame], months: int = 12, include_holdout: bool = False
) -> dict[str, pd.DataFrame]:
    """Withhold the last `months` of data unless include_holdout=True is passed explicitly.

    Enforces the project rule: the final 12 months stay untouched until the final check.
    """
    if include_holdout:
        return candles
    cutoff = holdout_cutoff(candles, months)
    return {p: df[df.index <= cutoff] for p, df in candles.items()}


def slice_candles(
    candles: dict[str, pd.DataFrame], end: pd.Timestamp | None = None
) -> dict[str, pd.DataFrame]:
    """Keep bars strictly before `end` (None keeps everything)."""
    if end is None:
        return candles
    return {p: df[df.index < end] for p, df in candles.items()}


def walk_forward_windows(
    start: pd.Timestamp, end: pd.Timestamp, train_months: int, test_months: int,
    step_months: int | None = None,
) -> list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp]]:
    """Rolling (train_start, test_start, test_end); test_end exclusive.

    Test slices are non-overlapping when step_months == test_months (the default).
    """
    step = step_months or test_months
    out = []
    ts = start
    while True:
        test_start = ts + pd.DateOffset(months=train_months)
        test_end = test_start + pd.DateOffset(months=test_months)
        if test_end > end + pd.Timedelta(days=1):
            break
        out.append((ts, test_start, test_end))
        ts = ts + pd.DateOffset(months=step)
    return out


def _grid(param_grid: dict[str, list]) -> list[dict]:
    keys = list(param_grid)
    return [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*param_grid.values())]


def valid_grid(factory: StrategyFactory, param_grid: dict[str, list]) -> list[dict]:
    """Grid combinations the strategy accepts; a factory raising ValueError (e.g. fast >= slow)
    drops that combination instead of aborting the sweep."""
    out = []
    for params in _grid(param_grid):
        try:
            factory(**params)
        except ValueError:
            continue
        out.append(params)
    if not out:
        raise ValueError("No valid parameter combinations in the grid")
    return out


def _run(factory, params, candles, cfg, capital, interval, min_rb, trade_start=None, end=None):
    res = run_backtest(
        factory(**params), slice_candles(candles, end), cfg, capital,
        min_rebalance_weight=min_rb, trade_start=trade_start, liquidate_at_end=True,
    )
    return compute_metrics(res, interval)


def param_sweep(
    factory: StrategyFactory, param_grid: dict[str, list], candles: dict[str, pd.DataFrame],
    cfg: CostSettings, capital: float, interval: str, min_rebalance_weight: float = 0.01,
) -> pd.DataFrame:
    """One row per parameter combination with its metrics (a heatmap-ready tidy table)."""
    rows = []
    for params in valid_grid(factory, param_grid):
        m = _run(factory, params, candles, cfg, capital, interval, min_rebalance_weight)
        rows.append({**params, **m})
    return pd.DataFrame(rows)


def walk_forward(
    factory: StrategyFactory, param_grid: dict[str, list], candles: dict[str, pd.DataFrame],
    cfg: CostSettings, capital: float, interval: str, train_months: int, test_months: int,
    select_metric: str = "sharpe", min_rebalance_weight: float = 0.01,
) -> pd.DataFrame:
    """Pick parameters on each train window, evaluate them on the following unseen test window.

    Positions are liquidated at the end of every window, so windows are independent and pay
    full entry/exit costs. Returns one row per window.
    """
    start = max(df.index[0] for df in candles.values())
    end = max(df.index[-1] for df in candles.values())
    grid = valid_grid(factory, param_grid)
    rows = []
    for k, (tr_start, te_start, te_end) in enumerate(
        walk_forward_windows(start, end, train_months, test_months)
    ):
        best, best_val = None, float("-inf")
        for params in grid:
            m = _run(factory, params, candles, cfg, capital, interval, min_rebalance_weight,
                     trade_start=tr_start, end=te_start)
            val = m[select_metric]
            if not math.isnan(val) and val > best_val:
                best, best_val = params, val
        if best is None:
            best = grid[0]
        m = _run(factory, best, candles, cfg, capital, interval, min_rebalance_weight,
                 trade_start=te_start, end=te_end)
        rows.append({"window": k, "train_start": tr_start, "test_start": te_start,
                     "test_end": te_end, "params": best, f"train_{select_metric}": best_val, **m})
    return pd.DataFrame(rows)
