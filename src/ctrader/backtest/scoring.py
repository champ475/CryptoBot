"""One 0-100 score for any strategy, on the same scale, against BTC buy-and-hold.

Run on the development window only (the holdout is never loaded here). See docs/scoring.md.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ctrader.backtest.engine import run_backtest
from ctrader.backtest.metrics import compute_metrics
from ctrader.backtest.research import _ONE_S, benchmark_metrics, period_of
from ctrader.config import CostSettings, ResearchSettings, ScoringSettings

COMPONENTS = ["risk_adjusted", "growth", "drawdown", "consistency", "breadth"]
GRADES = [(70, "strong"), (50, "promising"), (30, "weak"), (0, "poor")]


def clip100(x: float) -> float:
    return float(min(100.0, max(0.0, x)))


def grade(total: float) -> str:
    return next(name for floor, name in GRADES if total >= floor)


def half_year_positive_share(equity: pd.Series, capital: float) -> float:
    """Share of calendar half-years (Jan-Jun, Jul-Dec) in which the equity curve ended higher."""
    key = pd.Series(equity.index.year * 2 + (equity.index.month > 6), index=equity.index)
    last = equity.groupby(key.to_numpy()).last()
    rets = last.pct_change()
    rets.iloc[0] = last.iloc[0] / capital - 1.0
    return float((rets > 1e-12).mean())


def _nan0(x: float) -> float:
    return 0.0 if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)


def cagr_of(m: dict) -> float:
    """INR-net post-tax CAGR; a run that ends at or below zero is a total loss (-100%), not 'n/a'."""
    if m["inr_post_tax_final_equity"] <= 0:
        return -1.0
    return _nan0(m["inr_post_tax_cagr"])


def drawdown_of(m: dict) -> float:
    """Post-tax drawdown floored at -100% (post-tax equity can go negative: tax has no loss offset)."""
    return max(float(m["post_tax_max_drawdown"]), -1.0)


@dataclass
class UnitResult:
    label: str
    metrics: dict
    bench: dict
    positive_halves: float


@dataclass
class ScoreCard:
    strategy: str
    params: dict
    period: str
    units: list[UnitResult]
    raw: dict[str, float]            # the measured numbers behind each component
    scores: dict[str, float]         # 0-100 per component
    total: float
    gates: dict[str, tuple[bool, str]]
    stress_total: float = float("nan")
    extras: dict = field(default_factory=dict)

    @property
    def grade(self) -> str:
        return grade(self.total)

    @property
    def gates_ok(self) -> bool:
        return all(ok for ok, _ in self.gates.values())


def run_units(factory: Callable, units: list[tuple[str, dict[str, pd.DataFrame]]],
              bench_c: pd.DataFrame, cfg: CostSettings, capital: float, interval: str,
              mrw: float, rs: ResearchSettings, basket: bool) -> list[UnitResult]:
    out = []
    for label, candles in units:
        start, end = period_of(candles)
        res = run_backtest(factory(), candles, cfg, capital, mrw, liquidate_at_end=True)
        m = compute_metrics(res, interval)
        b = benchmark_metrics(bench_c, rs.benchmark_pair, start,
                              None if basket else end + _ONE_S, cfg, capital, interval, mrw)
        out.append(UnitResult(label, m, b, half_year_positive_share(res.equity["equity"], capital)))
    return out


def score_units(results: list[UnitResult], sc: ScoringSettings) -> tuple[dict, dict, float]:
    """Turn per-unit results into (raw numbers, component scores, total)."""
    sharpe_edge = float(np.median([_nan0(r.metrics["post_tax_sharpe"]) - _nan0(r.bench["post_tax_sharpe"])
                                   for r in results]))
    cagr_edge = float(np.median([cagr_of(r.metrics) - cagr_of(r.bench)
                                 for r in results]))
    dd = float(np.median([drawdown_of(r.metrics) for r in results]))
    consistency = float(np.mean([r.positive_halves for r in results]))
    breadth = float(np.mean([_nan0(r.metrics["post_tax_sharpe"]) > _nan0(r.bench["post_tax_sharpe"])
                             for r in results]))
    raw = {"risk_adjusted": sharpe_edge, "growth": cagr_edge, "drawdown": dd,
           "consistency": consistency, "breadth": breadth}
    scores = {
        "risk_adjusted": clip100(50 + 50 * sharpe_edge / sc.sharpe_scale),
        "growth": clip100(50 + 50 * cagr_edge / sc.cagr_scale),
        "drawdown": clip100(100 * (dd - sc.dd_worst) / (sc.dd_best - sc.dd_worst)),
        "consistency": clip100(100 * consistency),
        "breadth": clip100(100 * breadth),
    }
    weights = {k: getattr(sc, f"w_{k}") for k in COMPONENTS}
    total = sum(scores[k] * weights[k] for k in COMPONENTS) / sum(weights.values())
    return raw, scores, float(total)


def gates(results: list[UnitResult], raw: dict, rs: ResearchSettings, basket: bool
          ) -> dict[str, tuple[bool, str]]:
    trips = sum(int(r.metrics["round_trips"]) for r in results)
    beats = sum(_nan0(r.metrics["post_tax_sharpe"]) > _nan0(r.bench["post_tax_sharpe"]) for r in results)
    need = 1 if basket else rs.min_pairs_passing
    return {
        "drawdown within cap": (raw["drawdown"] >= rs.max_drawdown,
                                f"median drawdown {raw['drawdown']:.0%} vs cap {rs.max_drawdown:.0%}"),
        "enough trades": (trips >= rs.min_round_trips,
                          f"{trips} round trips vs {rs.min_round_trips} needed"),
        "beats BTC Sharpe widely": (beats >= need,
                                    f"beats BTC on {beats} unit(s), needs {need}"),
    }


def score_strategy(factory: Callable, name: str, params: dict,
                   units: list[tuple[str, dict[str, pd.DataFrame]]], bench_c: pd.DataFrame,
                   cfg: CostSettings, capital: float, interval: str, mrw: float,
                   rs: ResearchSettings, sc: ScoringSettings, basket: bool) -> ScoreCard:
    results = run_units(factory, units, bench_c, cfg, capital, interval, mrw, rs, basket)
    raw, scores, total = score_units(results, sc)
    stress_cfg = cfg.model_copy(update={"slippage_bps": cfg.slippage_bps * sc.stress_slippage_mult})
    stress_total = score_units(
        run_units(factory, units, bench_c, stress_cfg, capital, interval, mrw, rs, basket), sc)[2]
    starts, ends = zip(*(period_of(c) for _, c in units), strict=True)
    return ScoreCard(
        strategy=name, params=params,
        period=f"{min(starts).date()}..{max(ends).date()}", units=results, raw=raw, scores=scores,
        total=total, gates=gates(results, raw, rs, basket), stress_total=stress_total,
        extras={"basket": basket})


def _fmt_params(p: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in p.items()) or "defaults"


def scorecard_markdown(card: ScoreCard, sc: ScoringSettings) -> str:
    meaning = {
        "risk_adjusted": ("Return per unit of risk vs BTC (post-tax Sharpe edge)", f"{card.raw['risk_adjusted']:+.2f}"),
        "growth": ("Yearly growth vs BTC, after all costs and tax (INR-net CAGR edge)", f"{card.raw['growth']:+.1%}"),
        "drawdown": ("Worst fall from a peak (median across pairs)", f"{card.raw['drawdown']:.0%}"),
        "consistency": ("Share of half-years that ended in profit", f"{card.raw['consistency']:.0%}"),
        "breadth": ("Share of pairs where it beat BTC's risk-adjusted return", f"{card.raw['breadth']:.0%}"),
    }
    lines = [f"# Scorecard: {card.strategy} ({_fmt_params(card.params)})", "",
             (f"**Total {card.total:.0f} / 100 - {card.grade}**  "
              f"(under {sc.stress_slippage_mult:g}x slippage: {card.stress_total:.0f})"), "",
             (f"Period {card.period} (development window; holdout untouched). "
              f"Units: {', '.join(u.label for u in card.units)}"), "",
             "| Part | Measured | Score | Weight | What it means |", "|---|---|---|---|---|"]
    for k in COMPONENTS:
        what, val = meaning[k]
        lines.append(f"| {k} | {val} | {card.scores[k]:.0f} | {getattr(sc, f'w_{k}'):.0%} | {what} |")
    lines += ["", "**Hard gates** (pass all to be worth a full `verdict` run):", ""]
    lines += [f"- {'PASS' if ok else 'FAIL'}: {name} ({why})" for name, (ok, why) in card.gates.items()]
    lines += ["", "| Unit | Post-tax Sharpe | BTC Sharpe | INR-net CAGR | BTC CAGR | Max DD | Round trips |",
              "|---|---|---|---|---|---|---|"]
    for u in card.units:
        m, b = u.metrics, u.bench
        lines.append(f"| {u.label} | {_nan0(m['post_tax_sharpe']):.2f} | {_nan0(b['post_tax_sharpe']):.2f} | "
                     f"{cagr_of(m):.1%} | {cagr_of(b):.1%} | "
                     f"{drawdown_of(m):.0%} | {int(m['round_trips'])} |")
    return "\n".join(lines) + "\n"


BOARD_HEADER = (
    "# Scoreboard\n\nEvery strategy scored on the same 0-100 scale (`ctrader score`, see "
    "`docs/scoring.md`). Development window only. Newest rows at the bottom; compare rows with "
    "the same period.\n\n"
    "| Date (UTC) | Strategy | Params | Period | Total | Grade | Risk-adj | Growth | Drawdown | "
    "Consist. | Breadth | Gates | 2x-slippage total |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")


def append_scoreboard(path: Path, card: ScoreCard, when: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(BOARD_HEADER, encoding="utf-8")
    s = card.scores
    cells = [when, card.strategy, _fmt_params(card.params), card.period, f"{card.total:.0f}",
             card.grade, *(f"{s[k]:.0f}" for k in COMPONENTS),
             "all pass" if card.gates_ok else "fail: " + ", ".join(n for n, (ok, _) in card.gates.items() if not ok),
             f"{card.stress_total:.0f}"]
    with path.open("a", encoding="utf-8") as f:
        f.write("| " + " | ".join(c.replace("|", "/") for c in cells) + " |\n")
