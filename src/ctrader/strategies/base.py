"""Strategy interface. A strategy sees only closed bars and returns target portfolio weights."""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class Strategy(ABC):
    name: str = "strategy"
    # True if the strategy chooses between pairs (rotation) and must be run as one basket.
    multi_asset: bool = False

    def reset(self) -> None:
        """Called by the engine at the start of every run; clear any internal state."""

    @abstractmethod
    def target_weights(self, history: dict[str, pd.DataFrame]) -> dict[str, float] | None:
        """Decide at the close of the latest bar in `history`.

        history: pair -> OHLCV DataFrame containing bars up to and including the just-closed
        bar (never later). Return pair -> fraction of equity (long-only, sum <= 1). Pairs not
        returned are targeted at 0. Return None to leave
        positions untouched (pure holding). The engine fills at the NEXT bar's open.
        """
