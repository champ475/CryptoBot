"""Live CoinDCX broker. Placeholder until Phase 6 (HMAC-signed orders, reconciliation)."""

from __future__ import annotations

from ctrader.broker.base import Broker


class CoinDCXBroker(Broker):
    """Not implemented on purpose: nothing may place a real order before Phase 6 sign-off."""

    def __init__(self, *args, **kwargs):
        raise NotImplementedError("Live trading is Phase 6; use PaperBroker.")

    cash = property(lambda self: 0.0)

    def qty(self, pair):  # pragma: no cover
        raise NotImplementedError

    def equity(self, prices):  # pragma: no cover
        raise NotImplementedError

    def rebalance(self, time, target, prices, min_weight, rules):  # pragma: no cover
        raise NotImplementedError

    def snapshot(self):  # pragma: no cover
        raise NotImplementedError
