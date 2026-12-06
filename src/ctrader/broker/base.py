"""Broker interface. The runner only talks to this, so paper and live brokers are interchangeable."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ctrader.backtest.costs import MarketRules
from ctrader.backtest.portfolio import Trade


class Broker(ABC):
    @property
    @abstractmethod
    def cash(self) -> float:
        """Free cash in the quote currency."""

    @abstractmethod
    def qty(self, pair: str) -> float:
        """Units of the pair's base asset currently held."""

    @abstractmethod
    def equity(self, prices: dict[str, float]) -> float:
        """Cash plus positions marked at `prices`."""

    @abstractmethod
    def rebalance(self, time, target: dict[str, float], prices: dict[str, float],
                  min_weight: float, rules: dict[str, MarketRules]) -> list[Trade]:
        """Trade towards `target` weights (pair -> fraction of equity) at `prices`.

        Pairs missing from `target` are driven to zero. Returns the fills it made.
        """

    @abstractmethod
    def snapshot(self) -> dict:
        """JSON-serialisable state that `from_snapshot` can rebuild (crash-safe restart)."""
