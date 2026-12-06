"""Performance metrics from a BacktestResult. Undefined ratios are NaN, never silently 0."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ctrader.backtest.engine import BacktestResult

PERIODS_PER_YEAR = {"1d": 365.0, "4h": 365.0 * 6, "1h": 365.0 * 24}


def periods_per_year(interval: str) -> float:
    if interval not in PERIODS_PER_YEAR:
        raise ValueError(f"Unsupported interval {interval!r}; known: {sorted(PERIODS_PER_YEAR)}")
    return PERIODS_PER_YEAR[interval]


def max_drawdown(equity: pd.Series) -> tuple[float, int]:
    """Return (max drawdown as a negative fraction, longest underwater stretch in bars)."""
    if equity.empty:
        return 0.0, 0
    peak = equity.cummax()
    dd = equity / peak - 1.0
    longest = cur = 0
    for under in (equity < peak).to_numpy():
        cur = cur + 1 if under else 0
        longest = max(longest, cur)
    return float(dd.min()), longest


def _ratio(num: float, den: float) -> float:
    return num / den if den and not math.isnan(den) else float("nan")


def _post_tax_stats(res: BacktestResult, ppy: float, years: float) -> dict:
    """Sharpe / max drawdown / Calmar of the equity curve with tax deducted when each sell books it."""
    eq = res.equity["equity"]
    t = res.trades
    if t.empty:
        tax = pd.Series(0.0, index=eq.index)
    else:
        tax = t.groupby("time")["tax"].sum().reindex(eq.index, fill_value=0.0).cumsum()
    post = eq - tax
    curve = pd.concat([pd.Series([res.initial_capital]), post.reset_index(drop=True)],
                      ignore_index=True)
    rets = curve.pct_change().dropna()
    sd = float(rets.std(ddof=1)) if len(rets) > 1 else float("nan")
    sharpe = _ratio(float(rets.mean()), sd) * math.sqrt(ppy) if sd else float("nan")
    mdd, _ = max_drawdown(curve)
    final = float(post.iloc[-1])
    cagr = (final / res.initial_capital) ** (1.0 / years) - 1.0 if final > 0 and years > 0 else float("nan")
    calmar = _ratio(cagr, abs(mdd)) if mdd < 0 else float("nan")
    return {"post_tax_sharpe": sharpe, "post_tax_max_drawdown": mdd, "post_tax_calmar": calmar}


def compute_metrics(res: BacktestResult, interval: str) -> dict:
    ppy = periods_per_year(interval)
    eq = res.equity["equity"]
    init = res.initial_capital
    final = float(eq.iloc[-1])
    curve = pd.concat([pd.Series([init]), eq.reset_index(drop=True)], ignore_index=True)
    rets = curve.pct_change().dropna()

    total_return = final / init - 1.0
    span_days = (eq.index[-1] - eq.index[0]).total_seconds() / 86400.0 + 365.0 / ppy
    years = span_days / 365.25
    cagr = (final / init) ** (1.0 / years) - 1.0 if final > 0 and years > 0 else float("nan")

    vol = float(rets.std(ddof=1) * math.sqrt(ppy)) if len(rets) > 1 else float("nan")
    mean = float(rets.mean()) if len(rets) else float("nan")
    sd = float(rets.std(ddof=1)) if len(rets) > 1 else float("nan")
    sharpe = _ratio(mean, sd) * math.sqrt(ppy) if sd else float("nan")
    downside = float(np.sqrt(np.mean(np.minimum(rets.to_numpy(), 0.0) ** 2))) if len(rets) else 0.0
    sortino = _ratio(mean, downside) * math.sqrt(ppy) if downside else float("nan")
    mdd, mdd_bars = max_drawdown(curve)
    calmar = _ratio(cagr, abs(mdd)) if mdd < 0 else float("nan")

    t = res.trades
    sells = t[t["side"] == "sell"] if not t.empty else t
    gains = sells["realised_gain"] if not sells.empty else pd.Series(dtype=float)
    wins, losses = gains[gains > 0].sum(), -gains[gains < 0].sum()
    fees = float(t["fee"].sum()) if not t.empty else 0.0
    tds = float(t["tds"].sum()) if not t.empty else 0.0
    tax = float(t["tax"].sum()) if not t.empty else 0.0
    traded = float(t["notional"].sum()) if not t.empty else 0.0
    mean_eq = float(eq.mean())
    post_final = final - tax
    post_years = years

    funding = float(res.config.get("funding_factor", 1.0))  # 1.0 for results not built by the engine
    inr_post = post_final * funding
    inr_cagr = (inr_post / init) ** (1.0 / years) - 1.0 if inr_post > 0 and years > 0 else float("nan")
    post = _post_tax_stats(res, ppy, years)

    return {
        "years": years,
        "final_equity": final,
        "total_return": total_return,
        "cagr": cagr,
        "volatility": vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": mdd,
        "max_drawdown_bars": mdd_bars,
        "calmar": calmar,
        "profit_factor": float(wins / losses) if losses > 0 else (float("inf") if wins > 0 else float("nan")),
        "win_rate": float((gains > 0).mean()) if len(gains) else float("nan"),
        "trades": len(t),
        "round_trips": len(sells),
        "exposure_pct": float((res.equity["invested"] / eq).mean() * 100.0),
        "turnover_per_year": traded / 2.0 / mean_eq / years if mean_eq > 0 and years > 0 else 0.0,
        "fees_paid": fees,
        "tds_paid": tds,
        "tax_due": tax,
        "post_tax_final_equity": post_final,
        "post_tax_total_return": post_final / init - 1.0,
        "post_tax_cagr": (post_final / init) ** (1.0 / post_years) - 1.0
        if post_final > 0 and post_years > 0 else float("nan"),
        **post,
        # Funded in INR: conversion in/out and TDS on the exit are applied once to the whole run.
        "funding_factor": funding,
        "inr_post_tax_final_equity": inr_post,
        "inr_post_tax_total_return": inr_post / init - 1.0,
        "inr_post_tax_cagr": inr_cagr,
        "inr_post_tax_calmar": _ratio(inr_cagr, abs(post["post_tax_max_drawdown"]))
        if post["post_tax_max_drawdown"] < 0 else float("nan"),
    }
