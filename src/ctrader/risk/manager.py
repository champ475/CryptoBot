"""Risk manager: every target the strategy proposes passes through here before any order."""

from __future__ import annotations

from dataclasses import dataclass, field

from ctrader.config import RiskSettings


@dataclass
class RiskContext:
    equity: float
    peak_equity: float
    day_start_equity: float
    current_weights: dict[str, float]
    halted: bool = False


@dataclass
class RiskDecision:
    weights: dict[str, float] | None      # None = leave positions alone
    reasons: list[str] = field(default_factory=list)
    halt: bool = False                    # circuit breaker tripped (or already tripped)


class RiskManager:
    """Pure function of (proposal, context). Rules, in order:

    1. halted (or drawdown from peak >= limit): go to cash and stay halted until `resume`.
    2. cap each position at max_position_pct.
    3. scale the whole book down to max_total_exposure_pct.
    4. after a daily loss >= limit: no new buying that day (may only hold or reduce).
    """

    def __init__(self, limits: RiskSettings):
        self.limits = limits

    def adjust(self, proposal: dict[str, float] | None, ctx: RiskContext) -> RiskDecision:
        lim = self.limits
        dd = ctx.equity / ctx.peak_equity - 1.0 if ctx.peak_equity > 0 else 0.0
        if ctx.halted:
            return RiskDecision({}, ["halted: flat until /resume"], True)
        if dd <= -lim.max_drawdown_halt_pct / 100.0:
            return RiskDecision({}, [f"circuit breaker: drawdown {dd:.1%} from peak, going to cash"],
                                True)
        if proposal is None:
            return RiskDecision(None)
        reasons: list[str] = []
        w = dict(proposal)
        cap = lim.max_position_pct / 100.0
        for p, v in w.items():
            if v > cap + 1e-12:
                reasons.append(f"{p}: weight {v:.0%} capped at {cap:.0%}")
                w[p] = cap
        total, max_total = sum(w.values()), lim.max_total_exposure_pct / 100.0
        if total > max_total + 1e-12:
            scale = max_total / total
            w = {p: v * scale for p, v in w.items()}
            reasons.append(f"total exposure {total:.0%} scaled to {max_total:.0%}")
        day_ret = ctx.equity / ctx.day_start_equity - 1.0 if ctx.day_start_equity > 0 else 0.0
        if day_ret <= -lim.daily_loss_limit_pct / 100.0:
            for p in list(w):
                cur = ctx.current_weights.get(p, 0.0)
                w[p] = min(w[p], cur)
            reasons.append(f"daily loss {day_ret:.1%}: buying blocked for today")
        return RiskDecision(w, reasons)
