"""Paper broker: simulated fills with the backtester's own cost model and rebalance logic."""

from __future__ import annotations

from ctrader.backtest.costs import MarketRules
from ctrader.backtest.engine import rebalance
from ctrader.backtest.portfolio import Portfolio, Position, Trade
from ctrader.broker.base import Broker
from ctrader.config import CostSettings


class PaperBroker(Broker):
    """Virtual account. Fills at the given reference prices with fee + GST, slippage and TDS.

    It reuses `Portfolio` and `engine.rebalance`, the exact code the backtester trades with, so
    a paper run and a backtest of the same bars cannot diverge by construction.
    """

    def __init__(self, cfg: CostSettings, cash: float, positions: dict | None = None):
        self.cfg = cfg
        self._pf = Portfolio(cash=cash, cfg=cfg)
        for pair, (qty, cost) in (positions or {}).items():
            self._pf.positions[pair] = Position(qty=qty, cost=cost)

    @classmethod
    def from_snapshot(cls, cfg: CostSettings, snap: dict) -> PaperBroker:
        return cls(cfg, snap["cash"], {p: tuple(v) for p, v in snap["positions"].items()})

    @property
    def cash(self) -> float:
        return self._pf.cash

    def qty(self, pair: str) -> float:
        return self._pf.qty(pair)

    def equity(self, prices: dict[str, float]) -> float:
        return self._pf.equity(prices)

    def invested(self, prices: dict[str, float]) -> float:
        return self._pf.invested_value(prices)

    def rebalance(self, time, target: dict[str, float], prices: dict[str, float],
                  min_weight: float, rules: dict[str, MarketRules]) -> list[Trade]:
        n = len(self._pf.trades)
        mark = dict(prices)
        # a held pair without a price would silently distort equity, so refuse instead
        missing = [p for p, pos in self._pf.positions.items() if pos.qty and p not in prices]
        if missing:
            raise ValueError(f"no price for held pair(s): {missing}")
        full_target = {p: target.get(p, 0.0) for p in set(target) | set(prices)}
        rebalance(self._pf, time, full_target, prices, mark, min_weight, rules)
        return self._pf.trades[n:]

    def snapshot(self) -> dict:
        return {"cash": self._pf.cash,
                "positions": {p: [pos.qty, pos.cost] for p, pos in self._pf.positions.items()
                              if pos.qty}}
