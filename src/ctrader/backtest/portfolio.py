"""Cash, positions (average cost) and the trade log. Long-only spot."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from ctrader.backtest import costs
from ctrader.config import CostSettings


class InsufficientFunds(Exception):
    pass


class InsufficientPosition(Exception):
    pass


@dataclass
class Position:
    qty: float = 0.0
    cost: float = 0.0  # total cost basis in quote currency, including buy fees

    @property
    def avg_cost(self) -> float:
        return self.cost / self.qty if self.qty else 0.0


@dataclass(frozen=True)
class Trade:
    time: pd.Timestamp
    pair: str
    side: str
    qty: float
    ref_price: float      # bar open before slippage
    price: float          # fill price after slippage
    notional: float
    fee: float            # exchange fee incl. GST
    tds: float            # 0 for buys
    realised_gain: float  # sells only: (notional - fee) - cost basis of qty sold
    tax: float            # sells only: 30% of positive realised gain (not deducted from cash)


@dataclass
class Portfolio:
    cash: float
    cfg: CostSettings
    positions: dict[str, Position] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)

    def qty(self, pair: str) -> float:
        p = self.positions.get(pair)
        return p.qty if p else 0.0

    def equity(self, prices: dict[str, float]) -> float:
        return self.cash + sum(p.qty * prices[pair] for pair, p in self.positions.items() if p.qty)

    def invested_value(self, prices: dict[str, float]) -> float:
        return sum(p.qty * prices[pair] for pair, p in self.positions.items() if p.qty)

    def buy(self, time, pair: str, qty: float, ref_price: float) -> Trade:
        quote = costs.quote_of(pair)
        price = costs.apply_slippage(ref_price, "buy", self.cfg.slippage_bps)
        notional = qty * price
        fee = costs.fee(notional, quote, self.cfg)
        total = notional + fee
        # tolerance is relative: at millions in cash one float step exceeds an absolute 1e-9
        if total > self.cash + 1e-9 + 1e-12 * abs(self.cash):
            raise InsufficientFunds(f"need {total:.2f}, have {self.cash:.2f}")
        self.cash = max(self.cash - total, 0.0)
        pos = self.positions.setdefault(pair, Position())
        pos.qty += qty
        pos.cost += total
        t = Trade(time, pair, "buy", qty, ref_price, price, notional, fee, 0.0, 0.0, 0.0)
        self.trades.append(t)
        return t

    def sell(self, time, pair: str, qty: float, ref_price: float) -> Trade:
        pos = self.positions.get(pair)
        if pos is None or qty > pos.qty + 1e-12:
            raise InsufficientPosition(f"{pair}: sell {qty} but hold {self.qty(pair)}")
        quote = costs.quote_of(pair)
        price = costs.apply_slippage(ref_price, "sell", self.cfg.slippage_bps)
        notional = qty * price
        fee = costs.fee(notional, quote, self.cfg)
        tds = costs.tds(notional, self.cfg)
        basis = pos.avg_cost * qty
        gain = (notional - fee) - basis
        tax = costs.tax_on_gain(gain, self.cfg)
        self.cash += notional - fee - tds
        pos.qty -= qty
        pos.cost -= basis
        if pos.qty <= 1e-12:
            pos.qty, pos.cost = 0.0, 0.0
        t = Trade(time, pair, "sell", qty, ref_price, price, notional, fee, tds, gain, tax)
        self.trades.append(t)
        return t

    def trades_frame(self) -> pd.DataFrame:
        cols = list(Trade.__dataclass_fields__)
        if not self.trades:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame([asdict(t) for t in self.trades])[cols]
