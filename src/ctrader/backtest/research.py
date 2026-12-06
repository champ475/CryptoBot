"""Phase 3 research helpers: grid parsing, neighbour stability, criteria verdicts, research log.

Thresholds come from `ResearchSettings` and mirror docs/criteria.md.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ctrader.backtest.engine import run_backtest
from ctrader.backtest.metrics import compute_metrics
from ctrader.backtest.validation import slice_candles
from ctrader.config import CostSettings, ResearchSettings
from ctrader.strategies.reference import BuyAndHold

LOG_HEADER = (
    "# Research log\n\n"
    "Every sweep, walk-forward and holdout run is appended here, failures included. "
    "Thresholds: `docs/criteria.md`.\n\n"
    "| Date (UTC) | Kind | Strategy | Pair(s) | Interval | Period | Trials | Result | Verdict |\n"
    "|---|---|---|---|---|---|---|---|---|\n"
)


def _coerce(v: str):
    for cast in (int, float):
        try:
            return cast(v)
        except ValueError:
            pass
    return v


def parse_grid(items: list[str] | None) -> dict[str, list]:
    """['fast=10,20', 'slow=50'] -> {'fast': [10, 20], 'slow': [50]}."""
    grid: dict[str, list] = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"--grid expects key=v1,v2,..., got {item!r}")
        k, v = item.split("=", 1)
        vals = [_coerce(x) for x in v.split(",") if x != ""]
        if not vals:
            raise SystemExit(f"--grid {k!r} has no values")
        grid[k] = vals
    return grid


def _num(x) -> float:
    return float(x) if x is not None else float("nan")


def neighbours(sweep: pd.DataFrame, param_cols: list[str], idx: int) -> list[int]:
    """Row labels of cells that differ from row `idx` by one grid step in exactly one parameter.

    A step is the next or previous value in that parameter's sorted set of values present in the
    sweep. Cells removed by an invalid combination are simply absent.
    """
    base = sweep.loc[idx]
    out = []
    for col in param_cols:
        values = sorted(sweep[col].unique())
        pos = values.index(base[col])
        for q in (pos - 1, pos + 1):
            if not 0 <= q < len(values):
                continue
            mask = sweep[col] == values[q]
            for other in param_cols:
                if other != col:
                    mask &= sweep[other] == base[other]
            out += list(sweep.index[mask])
    return out


def select_params(
    sweep: pd.DataFrame, param_cols: list[str], bench_sharpe: float, min_share: float,
    metric: str = "post_tax_sharpe",
) -> dict:
    """Criterion 4. Take the best cell by `metric`, then its neighbourhood (cell + neighbours).

    stability = share of neighbours with metric >= benchmark. If stable, the chosen parameters
    are the neighbourhood member whose metric is the median, never the best cell itself.
    """
    ok = sweep[sweep[metric].notna()]
    if ok.empty:
        return {"stable": False, "share": float("nan"), "selected": None, "best": None,
                "n_neighbours": 0}
    best = ok[metric].idxmax()
    nb = neighbours(sweep, param_cols, best)
    vals = [_num(sweep.loc[i, metric]) for i in nb]
    share = (sum(1 for v in vals if not math.isnan(v) and v >= bench_sharpe) / len(nb)
             if nb else float("nan"))
    stable = bool(nb) and share >= min_share
    selected = None
    if stable:
        hood = sweep.loc[[best, *nb]]
        hood = hood[hood[metric].notna()].sort_values(metric)
        selected = int(hood.index[(len(hood) - 1) // 2])
    return {"stable": stable, "share": share, "selected": selected, "best": int(best),
            "n_neighbours": len(nb)}


def benchmark_metrics(
    bench_candles: pd.DataFrame, pair: str, start: pd.Timestamp, end: pd.Timestamp | None,
    cfg: CostSettings, capital: float, interval: str, min_rb: float,
) -> dict:
    """Buy-and-hold `pair` over [start, end): same engine, costs and liquidation as strategies."""
    c = slice_candles({pair: bench_candles}, end)
    res = run_backtest(BuyAndHold(pair), c, cfg, capital, min_rb, trade_start=start,
                       liquidate_at_end=True)
    return compute_metrics(res, interval)


def sweep_verdict(sel: dict, sweep: pd.DataFrame, bench: dict, rs: ResearchSettings) -> tuple[bool, list[str]]:
    """Apply per-run criteria (1 drawdown, 2 trades, 4 stability, benchmark Sharpe/Calmar).

    Walk-forward (3), breadth (5, across pairs), regime (6) and holdout (7) are judged elsewhere.
    """
    fails = []
    if not sel["stable"]:
        s = sel["share"]
        fails.append("stability " + ("n/a" if math.isnan(s) else f"{s:.0%}")
                     + f" < {rs.stability_min_share:.0%}")
        return False, fails
    row = sweep.loc[sel["selected"]]
    if row["post_tax_max_drawdown"] < rs.max_drawdown:
        fails.append(f"drawdown {row['post_tax_max_drawdown']:.0%} < {rs.max_drawdown:.0%}")
    if row["round_trips"] < rs.min_round_trips:
        fails.append(f"round trips {int(row['round_trips'])} < {rs.min_round_trips}")
    if not row["post_tax_sharpe"] > bench["post_tax_sharpe"]:
        fails.append(f"post-tax Sharpe {row['post_tax_sharpe']:.2f} <= BTC {bench['post_tax_sharpe']:.2f}")
    bc = bench["inr_post_tax_calmar"]
    if not (row["inr_post_tax_calmar"] > bc or math.isnan(bc)):
        fails.append(f"INR-net post-tax Calmar {row['inr_post_tax_calmar']:.2f} <= BTC {bc:.2f}")
    return not fails, fails


def walkforward_verdict(wf: pd.DataFrame, bench_returns: list[float], rs: ResearchSettings
                        ) -> tuple[bool, list[str], dict]:
    """Criterion 3: post-tax return > 0 in >= share of windows and median >= BTC median."""
    rets = wf["post_tax_total_return"]
    share = float((rets > 0).mean()) if len(rets) else float("nan")
    med, bmed = float(rets.median()), float(pd.Series(bench_returns).median())
    fails = []
    if not share >= rs.wf_min_positive_share:
        fails.append(f"positive windows {share:.0%} < {rs.wf_min_positive_share:.0%}")
    if not med >= bmed:
        fails.append(f"median window return {med:.1%} < BTC {bmed:.1%}")
    return not fails, fails, {"positive_share": share, "median": med, "bench_median": bmed,
                              "windows": len(rets)}


def append_log(path: Path, kind: str, strategy: str, pairs: str, interval: str, period: str,
               trials: int, result: str, verdict: str) -> None:
    """Append one table row (creating the file with a header). Never rewrites older rows."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(LOG_HEADER, encoding="utf-8")
    cells = [datetime.now(UTC).strftime("%Y-%m-%d %H:%M"), kind, strategy, pairs, interval,
             period, str(trials), result, verdict]
    row = "| " + " | ".join(c.replace("|", "/").replace("\n", " ") for c in cells) + " |\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(row)
