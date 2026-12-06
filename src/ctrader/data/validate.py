"""Data quality checks for candle DataFrames (see store.load_candles)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ctrader.data import INTERVAL_MS


@dataclass
class ValidationReport:
    rows: int = 0
    gaps: list[tuple[str, str, int]] = field(default_factory=list)  # (from, to, missing candles)
    bad_ohlc: int = 0
    non_positive: int = 0
    negative_volume: int = 0
    unsorted_or_duplicate: int = 0

    @property
    def missing_candles(self) -> int:
        return sum(g[2] for g in self.gaps)

    @property
    def ok(self) -> bool:
        return not (
            self.gaps
            or self.bad_ohlc
            or self.non_positive
            or self.negative_volume
            or self.unsorted_or_duplicate
        )


def bad_row_mask(df: pd.DataFrame, interval: str) -> pd.Series:
    """True for rows that are corrupt: broken OHLC, non-positive price, or misaligned timestamp.

    Early CoinDCX INR history contains rows carrying another asset's prices and timestamps
    like 23:59:59; these must never reach a backtest.
    """
    step = INTERVAL_MS[interval]
    o, h, lo, c = df["open"], df["high"], df["low"], df["close"]
    broken = (h < pd.concat([o, c, lo], axis=1).max(axis=1)) | (
        lo > pd.concat([o, c, h], axis=1).min(axis=1)
    )
    non_positive = (o <= 0) | (h <= 0) | (lo <= 0) | (c <= 0) | (df["volume"] < 0)
    misaligned = pd.Series(df.index.as_unit("ms").asi8 % step != 0, index=df.index)
    return broken | non_positive | misaligned


def validate_candles(df: pd.DataFrame, interval: str) -> ValidationReport:
    rep = ValidationReport(rows=len(df))
    if df.empty:
        return rep
    step = INTERVAL_MS[interval]
    idx_ms = df.index.as_unit("ms").asi8  # epoch milliseconds regardless of index resolution
    diffs = pd.Series(idx_ms).diff().dropna()

    rep.unsorted_or_duplicate = int((diffs <= 0).sum())
    for pos in diffs[diffs > step].index:
        missing = int(diffs[pos] // step) - 1
        frm = pd.Timestamp(idx_ms[pos - 1], unit="ms", tz="UTC")
        to = pd.Timestamp(idx_ms[pos], unit="ms", tz="UTC")
        rep.gaps.append((frm.isoformat(), to.isoformat(), missing))

    o, h, lo, c, v = df["open"], df["high"], df["low"], df["close"], df["volume"]
    rep.bad_ohlc = int(((h < pd.concat([o, c, lo], axis=1).max(axis=1)) | (lo > pd.concat([o, c, h], axis=1).min(axis=1))).sum())
    rep.non_positive = int(((o <= 0) | (h <= 0) | (lo <= 0) | (c <= 0)).sum())
    rep.negative_volume = int((v < 0).sum())
    return rep
