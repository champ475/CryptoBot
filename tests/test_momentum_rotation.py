import itertools

import numpy as np
import pandas as pd
import pytest
from conftest import ZERO, bars

from ctrader.backtest.engine import run_backtest
from ctrader.strategies import REGISTRY, get_strategy
from ctrader.strategies.momentum_rotation import MomentumRotation

A, B, C = "B-A_USDT", "B-B_USDT", "B-C_USDT"


def first_rebalance_prefix(df_by_pair, rebalance=7, min_k=2):
    """Smallest prefix length k >= min_k whose last bar opens a new calendar bucket."""
    s = MomentumRotation(1, 1, rebalance)
    n = len(next(iter(df_by_pair.values())))
    for k in range(min_k, n + 1):
        if s.target_weights({p: d.iloc[:k] for p, d in df_by_pair.items()}) is not None:
            return k
    raise AssertionError("no rebalance bar found")


def at_rebalance(strategy, series: dict[str, list[float]]):
    """Run the strategy on the first prefix that is a rebalance bar for K=strategy.rebalance."""
    frames = {p: bars(v) for p, v in series.items()}
    k = first_rebalance_prefix(frames, strategy.rebalance, min_k=strategy.lookback + 2)
    return strategy.target_weights({p: d.iloc[:k] for p, d in frames.items()}), k


def ramp(n, total_return):
    return list(100 * (1 + total_return * np.arange(n) / (n - 1)))


def test_registered():
    assert isinstance(get_strategy("momentum_rotation", lookback=30, top_n=2, rebalance=7),
                      MomentumRotation)
    assert "momentum_rotation" in REGISTRY


@pytest.mark.parametrize("kw", [{"lookback": 0}, {"top_n": 0}, {"rebalance": 0}])
def test_invalid_params(kw):
    with pytest.raises(ValueError):
        MomentumRotation(**kw)


def test_picks_top_n_by_lookback_return_equal_weight():
    s = MomentumRotation(lookback=5, top_n=2, rebalance=7)
    series = {A: ramp(60, 0.10), B: ramp(60, 0.50), C: ramp(60, 0.30)}
    # momentum over 5 bars scales with the slope: B > C > A
    w, _ = at_rebalance(s, series)
    assert w == {B: 0.5, C: 0.5}


def test_absolute_momentum_filter_and_cash_slots():
    s = MomentumRotation(lookback=5, top_n=2, rebalance=7)
    series = {A: ramp(60, 0.40), B: ramp(60, -0.30), C: ramp(60, -0.10)}
    w, _ = at_rebalance(s, series)
    assert w == {A: 0.5}  # only one qualifier; the other slot stays in cash
    w, _ = at_rebalance(MomentumRotation(5, 2, 7), {A: ramp(60, -0.2), B: ramp(60, -0.3)})
    assert w == {}  # nothing qualifies: all cash


def test_ties_broken_by_pair_name():
    s = MomentumRotation(lookback=5, top_n=1, rebalance=7)
    w, _ = at_rebalance(s, {C: ramp(60, 0.2), A: ramp(60, 0.2), B: ramp(60, 0.2)})
    assert w == {A: 1.0}


def test_pair_without_enough_history_is_skipped():
    s = MomentumRotation(lookback=30, top_n=1, rebalance=7)
    frames = {A: bars(ramp(60, 0.1)), B: bars(ramp(10, 5.0), start="2024-02-20")}
    end = first_rebalance_prefix({A: frames[A]}, 7, min_k=35)
    hist = {A: frames[A].iloc[:end], B: frames[B]}
    w = s.target_weights(hist)
    assert w is None or B not in w


def test_calendar_cadence_independent_of_start_and_never_misses_a_bucket():
    def dates(start, n=120, k=7):
        df = bars(ramp(n, 1.0), start=start)
        s = MomentumRotation(1, 1, k)
        return {df.index[i - 1].date() for i in range(2, n + 1)
                if s.target_weights({A: df.iloc[:i]}) is not None}

    d1, d2 = dates("2024-01-01"), dates("2024-01-04")
    assert d1 & d2 == {d for d in d1 if d >= pd.Timestamp("2024-01-05").date()} & d2
    # exactly one rebalance per 7-day bucket, and spacing is 7 days
    ordered = sorted(d1)
    assert all((b - a).days == 7 for a, b in itertools.pairwise(ordered))
    # K=7 buckets start at epoch days divisible by 7
    assert all(((pd.Timestamp(d) - pd.Timestamp("1970-01-01")).days % 7) == 0 for d in d1)


def test_gap_in_data_does_not_skip_rebalance():
    df = bars(ramp(60, 1.0))
    gapped = df.drop(df.index[20:26])  # six missing daily bars, spans a bucket boundary
    s = MomentumRotation(1, 1, 7)
    flags = [s.target_weights({A: gapped.iloc[:i]}) is not None for i in range(2, len(gapped) + 1)]
    bucket = (gapped.index.map(lambda t: t.timestamp() // (7 * 86400))).to_numpy()
    expected = [bucket[i - 1] != bucket[i - 2] for i in range(2, len(gapped) + 1)]
    assert flags == expected


def test_no_lookahead_future_bars_never_change_decisions():
    rng = np.random.default_rng(7)
    frames = {p: bars(100 * np.cumprod(1 + rng.normal(0.001, 0.02, 200))) for p in (A, B, C)}

    def run(fr):
        s = MomentumRotation(10, 2, 7)
        return [s.target_weights({p: d.iloc[:k] for p, d in fr.items()}) for k in range(2, 201)]

    base = run(frames)
    for k in (60, 120):
        mut = {p: d.copy() for p, d in frames.items()}
        for d in mut.values():
            d.iloc[k:, :4] *= 0.05
        assert run(mut)[: k - 2] == base[: k - 2]


def test_weights_valid():
    rng = np.random.default_rng(3)
    frames = {p: bars(100 * np.cumprod(1 + rng.normal(0.001, 0.02, 200))) for p in (A, B, C)}
    s = MomentumRotation(10, 2, 7)
    for k in range(2, 201):
        w = s.target_weights({p: d.iloc[:k] for p, d in frames.items()})
        if w:
            assert all(0 < v <= 1 for v in w.values()) and sum(w.values()) <= 1 + 1e-12


def test_engine_rotates_into_the_leader_and_fills_at_next_open():
    n = 90
    a = [100 + 0.5 * i for i in range(n)]                              # steady, early leader
    b = [100.0] * 40 + [100 + 4.0 * (i - 40) for i in range(40, n)]    # flat, then surges
    frames = {A: bars(a), B: bars(b)}
    res = run_backtest(MomentumRotation(10, 1, 7), frames, ZERO, 10_000.0, liquidate_at_end=True)
    buys = res.trades[res.trades["side"] == "buy"]
    assert buys.iloc[0]["pair"] == A and B in set(buys["pair"])
    assert set(buys["time"]) <= set(frames[A].index)
    # every buy fills at that bar's OPEN
    for r in buys.itertuples():
        assert r.ref_price == frames[r.pair].loc[r.time, "open"]
