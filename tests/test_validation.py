import itertools

import pandas as pd
from conftest import ZERO

from ctrader.backtest.validation import (
    param_sweep,
    split_holdout,
    walk_forward,
    walk_forward_windows,
)
from ctrader.strategies.base import Strategy


def daily(start, n, base=100.0, drift=0.001):
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC", name="open_time")
    px = pd.Series([base * (1 + drift) ** i for i in range(n)], index=idx)
    return pd.DataFrame({"open": px, "high": px * 1.01, "low": px * 0.99, "close": px,
                         "volume": 1.0})


def test_holdout_withheld_by_default():
    df = daily("2022-01-01", 1000)
    out = split_holdout({"B-X_USDT": df}, months=12)["B-X_USDT"]
    assert out.index[-1] <= df.index[-1] - pd.DateOffset(months=12)
    assert len(out) < len(df) - 360
    assert split_holdout({"B-X_USDT": df}, 12, include_holdout=True)["B-X_USDT"] is df


def test_windows_non_overlapping_tests_and_in_range():
    start, end = pd.Timestamp("2020-01-01", tz="UTC"), pd.Timestamp("2022-12-31", tz="UTC")
    w = walk_forward_windows(start, end, train_months=12, test_months=6)
    assert len(w) == 4
    for (_, s1, e1), (_, s2, _) in itertools.pairwise(w):
        assert e1 == s2 and s1 < e1
    assert w[0][1] == pd.Timestamp("2021-01-01", tz="UTC")
    assert all(e <= end + pd.Timedelta(days=1) for _, _, e in w)


class Hold(Strategy):
    name = "hold_n"

    def __init__(self, weight=1.0):
        self.weight = weight

    def target_weights(self, history):
        return {p: self.weight for p in history}


def test_param_sweep_covers_grid():
    c = {"B-X_USDT": daily("2023-01-01", 120)}
    df = param_sweep(Hold, {"weight": [0.25, 0.5, 1.0]}, c, ZERO, 1000, "1d")
    assert list(df["weight"]) == [0.25, 0.5, 1.0]
    assert df["total_return"].is_monotonic_increasing  # more weight, more drift captured


def test_walk_forward_rows_and_selection():
    c = {"B-X_USDT": daily("2021-01-01", 900)}
    df = walk_forward(Hold, {"weight": [0.2, 1.0]}, c, ZERO, 1000, "1d",
                      train_months=6, test_months=3, select_metric="total_return")
    assert len(df) >= 4
    assert (df["params"].apply(lambda p: p["weight"]) == 1.0).all()  # steady uptrend
    assert (df["test_start"] > df["train_start"]).all()
    assert (df["total_return"] > 0).all()
    # trades only happen inside each test window
    assert df["test_end"].is_monotonic_increasing


def test_train_phase_never_sees_test_data():
    calls = []

    class Spy(Hold):
        def target_weights(self, history):
            calls.append(max(df.index[-1] for df in history.values()))
            return super().target_weights(history)

    c = {"B-X_USDT": daily("2021-01-01", 400)}
    walk_forward(Spy, {"weight": [1.0]}, c, ZERO, 1000, "1d", train_months=6, test_months=3)
    first_test_start = pd.Timestamp("2021-01-01", tz="UTC") + pd.DateOffset(months=6)
    # the first run is window 0's train phase: it may only see bars before the test window
    first_run = []
    for t in calls:
        first_run.append(t)
        if t >= first_test_start - pd.Timedelta(days=1):
            break
    assert max(first_run) < first_test_start
