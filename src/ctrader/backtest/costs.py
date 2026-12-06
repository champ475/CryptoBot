"""Pure cost functions. All percentages in config are in percent (0.5 means 0.5%)."""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass

from ctrader.config import CostSettings


def quote_of(pair: str) -> str:
    """'B-BTC_USDT' -> 'USDT'."""
    try:
        return pair.rsplit("_", 1)[1]
    except IndexError as e:
        raise ValueError(f"Cannot parse quote currency from pair {pair!r}") from e


def fee_rate(quote: str, cfg: CostSettings) -> float:
    """Effective fee fraction per side including GST on the fee."""
    if quote not in cfg.fee_pct_by_quote:
        raise ValueError(f"No fee configured for quote currency {quote!r}")
    return cfg.fee_pct_by_quote[quote] / 100.0 * (1.0 + cfg.gst_on_fee_pct / 100.0)


def fee(notional: float, quote: str, cfg: CostSettings) -> float:
    return notional * fee_rate(quote, cfg)


def funding_factors(cfg: CostSettings) -> tuple[float, float]:
    """(entry, exit) multipliers for converting INR -> USDT and back at a constant mid rate.

    Entry: buy USDT at mid*(1+h) and pay the fee on top, so 1 INR becomes 1/((1+h)(1+r)) USDT
    (at mid). Exit: sell at mid*(1-h) and lose fee r and TDS t from proceeds. FX drift of USDT
    against INR is ignored (assumed zero), as is any tax on it.
    """
    f = cfg.funding
    r = f.fee_pct / 100.0 * (1.0 + cfg.gst_on_fee_pct / 100.0)
    h = f.half_spread_bps / 10_000.0
    return 1.0 / ((1.0 + h) * (1.0 + r)), (1.0 - h) * (1.0 - r - cfg.tds_sell_pct / 100.0)


def funding_factor(quote: str, cfg: CostSettings) -> float:
    """One-time round-trip multiplier for funding a run in INR. 1.0 when the quote is INR."""
    if quote == "INR":
        return 1.0
    entry, exit_ = funding_factors(cfg)
    return entry * exit_


def apply_slippage(price: float, side: str, bps: float) -> float:
    """Slippage always moves the price against the trader."""
    if side == "buy":
        return price * (1.0 + bps / 10_000.0)
    if side == "sell":
        return price * (1.0 - bps / 10_000.0)
    raise ValueError(f"side must be 'buy' or 'sell', got {side!r}")


def tds(sell_value: float, cfg: CostSettings) -> float:
    return sell_value * cfg.tds_sell_pct / 100.0


def tax_on_gain(gain: float, cfg: CostSettings) -> float:
    """Flat tax on positive gains only; losses are not offset."""
    return max(gain, 0.0) * cfg.tax_gain_pct / 100.0


def round_qty(qty: float, step: float | None) -> float:
    """Floor qty to a multiple of step (tolerant of float error, e.g. 0.3/0.1)."""
    if not step or step <= 0:
        return qty
    n = math.floor(qty / step + 1e-9)
    decimals = max(0, -math.floor(math.log10(step))) if step < 1 else 0
    return round(n * step, decimals + 2)


@dataclass(frozen=True)
class MarketRules:
    min_notional: float = 0.0
    min_quantity: float = 0.0
    step: float | None = None


def meets_min_notional(qty: float, price: float, rules: MarketRules | None) -> bool:
    if rules is None:
        return qty > 0
    return qty > 0 and qty >= rules.min_quantity and qty * price >= rules.min_notional


def load_market_rules(conn: sqlite3.Connection, exchange: str, pair: str) -> MarketRules | None:
    """Latest stored markets_details snapshot for a pair, or None if never fetched."""
    row = conn.execute(
        "SELECT details FROM market_snapshots WHERE exchange=? AND pair=? "
        "ORDER BY fetched_at DESC LIMIT 1",
        (exchange, pair),
    ).fetchone()
    if not row:
        return None
    d = json.loads(row[0])
    return MarketRules(
        min_notional=float(d.get("min_notional") or 0.0),
        min_quantity=float(d.get("min_quantity") or 0.0),
        step=float(d["step"]) if d.get("step") else None,
    )
