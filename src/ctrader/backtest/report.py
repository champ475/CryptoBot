"""Write a run's results to reports/<run_id>/: summary.md, trades.csv, equity.csv, charts."""

from __future__ import annotations

import math
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from ctrader.backtest.engine import BacktestResult
from ctrader.backtest.metrics import compute_metrics

FOOTER = (
    "_Backtests are not predictions. Costs modelled: exchange fee + 18% GST, slippage, 1% TDS on "
    "sells (not credited against tax), 30% tax on positive per-trade gains with no loss offset "
    "(shown as post-tax). Open positions are liquidated at the last close. If a strategy fails "
    "to beat the benchmarks, that is the result._"
)

_ROWS = [
    ("Final equity", "final_equity", "{:,.2f}"), ("Total return", "total_return", "{:.1%}"),
    ("CAGR", "cagr", "{:.1%}"), ("Volatility (ann.)", "volatility", "{:.1%}"),
    ("Sharpe", "sharpe", "{:.2f}"), ("Sortino", "sortino", "{:.2f}"),
    ("Max drawdown", "max_drawdown", "{:.1%}"), ("Max underwater (bars)", "max_drawdown_bars", "{:d}"),
    ("Calmar", "calmar", "{:.2f}"), ("Profit factor", "profit_factor", "{:.2f}"),
    ("Win rate", "win_rate", "{:.1%}"), ("Trades", "trades", "{:d}"),
    ("Round trips", "round_trips", "{:d}"), ("Exposure %", "exposure_pct", "{:.1f}"),
    ("Turnover / year", "turnover_per_year", "{:.2f}"), ("Fees paid (incl. GST)", "fees_paid", "{:,.2f}"),
    ("TDS paid", "tds_paid", "{:,.2f}"), ("Tax due (30% of gains)", "tax_due", "{:,.2f}"),
    ("POST-TAX final equity", "post_tax_final_equity", "{:,.2f}"),
    ("POST-TAX total return", "post_tax_total_return", "{:.1%}"),
    ("POST-TAX CAGR", "post_tax_cagr", "{:.1%}"),
    ("INR-NET post-tax final equity", "inr_post_tax_final_equity", "{:,.2f}"),
    ("INR-NET post-tax CAGR", "inr_post_tax_cagr", "{:.1%}"),
]


def _fmt(fmt: str, v) -> str:
    if isinstance(v, float) and math.isnan(v):
        return "n/a"
    return fmt.format(v)


def _git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5, check=False)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def summary_markdown(results: dict[str, BacktestResult], interval: str, run_id: str,
                     notes: list[str] | None = None) -> str:
    metrics = {name: compute_metrics(r, interval) for name, r in results.items()}
    first = next(iter(results.values()))
    names = list(results)
    c = first.config
    lines = [
        f"# Backtest {run_id}",
        "",
        (f"- Interval: `{interval}`  Quote: `{first.quote}`  "
         f"Initial capital: {first.initial_capital:,.0f}"),
        f"- Pairs: {', '.join(first.pairs)}",
        f"- Period: {c.get('first_bar')} to {c.get('last_bar')}",
        (f"- Cost model: fee {c['fee_pct_by_quote']} +{c['gst_on_fee_pct']}% GST, "
         f"slippage {c['slippage_bps']} bps, TDS {c['tds_sell_pct']}%, tax {c['tax_gain_pct']}%"),
        f"- Code version: `{_git_commit()}`",
    ]
    lines += [f"- {n}" for n in (notes or [])]
    lines += ["", "| Metric | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for label, key, fmt in _ROWS:
        cells = [_fmt(fmt, metrics[n][key]) for n in names]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines += ["", FOOTER, ""]
    return "\n".join(lines)


def _plot(results: dict[str, BacktestResult], path: Path, drawdown: bool) -> None:
    fig, ax = plt.subplots(figsize=(10, 5))
    for name, r in results.items():
        eq = r.equity["equity"]
        y = (eq / eq.cummax() - 1.0) * 100 if drawdown else eq / r.initial_capital
        ax.plot(y.index, y.to_numpy(), label=name, linewidth=1.2)
    ax.set_title("Drawdown (%)" if drawdown else "Equity (multiple of initial capital)")
    if not drawdown:
        ax.set_yscale("log")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_report(results: dict[str, BacktestResult], strategy_name: str, interval: str,
                 reports_dir: Path, notes: list[str] | None = None) -> Path:
    """`results` maps display name -> result; `strategy_name` selects which trade log to save."""
    run_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{strategy_name}"
    out = reports_dir / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(summary_markdown(results, interval, run_id, notes),
                                    encoding="utf-8")
    results[strategy_name].trades.to_csv(out / "trades.csv", index=False)
    pd.concat({n: r.equity for n, r in results.items()}, axis=1).to_csv(out / "equity.csv")
    _plot(results, out / "equity.png", drawdown=False)
    _plot(results, out / "drawdown.png", drawdown=True)
    return out
