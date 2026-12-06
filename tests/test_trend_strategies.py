import numpy as np
import pytest
from conftest import ZERO, bars

from ctrader.backtest.engine import run_backtest
from ctrader.backtest.metrics import compute_metrics
from ctrader.config import CostSettings
from ctrader.strategies import REGISTRY, get_strategy
from ctrader.strategies.donchian import Donchian
from ctrader.strategies.ma_cross import MaCross

P = "B-X_USDT"
STRATS = [(MaCross, {"fast": 5, "slow": 20}), (Donchian, {"entry": 10, "exit": 5})]


def wave(n=300, seed=1):
    """Trending-then-falling noisy series so both signal states occur."""
    rng = np.random.default_rng(seed)
    drift = np.concatenate([np.full(n // 3, 0.01), np.full(n // 3, -0.012), np.full(n - 2 * (n // 3), 0.01)])
    return 100 * np.cumprod(1 + drift + rng.normal(0, 0.01, n))


def decisions(strategy, df):
    """Signal at every bar, feeding growing prefixes like the engine does."""
    strategy.reset()
    return [strategy.target_weights({P: df.iloc[: k + 1]}) for k in range(len(df))]


def test_registered_and_constructible():
    assert isinstance(get_strategy("ma_cross", fast=5, slow=20), MaCross)
    assert isinstance(get_strategy("donchian", entry=10, exit=5), Donchian)
    assert {"ma_cross", "donchian"} <= set(REGISTRY)


@pytest.mark.parametrize("cls,kw", [(MaCross, {"fast": 20, "slow": 20}), (MaCross, {"fast": 50, "slow": 10}),
                                    (MaCross, {"fast": 0, "slow": 5}), (Donchian, {"entry": 1}),
                                    (Donchian, {"exit": 0})])
def test_invalid_params_raise_value_error(cls, kw):
    with pytest.raises(ValueError):
        cls(**kw)


def test_ma_cross_signal_logic():
    up = bars(np.linspace(100, 200, 60))
    down = bars(np.linspace(200, 100, 60))
    s = MaCross(5, 20)
    assert s.target_weights({P: up}) == {P: 1.0}
    assert s.target_weights({P: down}) == {}
    # exact crossover: 19 flat bars then a jump lifts SMA5 above SMA20
    flat_then_jump = bars([100.0] * 19 + [130.0])
    assert s.target_weights({P: flat_then_jump}) == {P: 1.0}
    assert s.target_weights({P: bars([100.0] * 20)}) == {}  # equal averages is not a cross


def test_donchian_signal_logic():
    s = Donchian(entry=5, exit=3)
    closes = [10, 10, 10, 10, 10, 12, 12, 12, 9]  # breakout at idx5, exit at idx8 (below 3-bar low)
    df = bars(closes)
    out = [s.target_weights({P: df.iloc[: k + 1]}) for k in range(len(df))]
    assert [bool(o) for o in out] == [False] * 5 + [True, True, True, False]


def test_warmup_stays_in_cash():
    df = bars(np.linspace(100, 200, 15))
    assert MaCross(5, 20).target_weights({P: df}) == {}
    assert Donchian(20, 10).target_weights({P: df}) == {}
    assert MaCross(5, 20).target_weights({}) == {} and Donchian().target_weights({}) == {}


@pytest.mark.parametrize("cls,kw", STRATS)
def test_no_lookahead_future_bars_never_change_past_decisions(cls, kw):
    df = bars(wave())
    base = decisions(cls(**kw), df)
    for k in (40, 100, 180, 250):
        mutated = df.copy()
        for col in ("open", "high", "low", "close"):
            mutated.iloc[k + 1:, mutated.columns.get_loc(col)] *= 0.1  # crash everything after k
        assert decisions(cls(**kw), mutated)[: k + 1] == base[: k + 1]


@pytest.mark.parametrize("cls,kw", STRATS)
def test_signal_uses_only_closed_history_prefix(cls, kw):
    df = bars(wave())
    for k in (30, 120, 220):
        one_shot = cls(**kw)
        assert one_shot.target_weights({P: df.iloc[: k + 1]}) == decisions(cls(**kw), df)[k]


@pytest.mark.parametrize("cls,kw", STRATS)
def test_weights_valid_long_only_sum_le_one(cls, kw):
    df = bars(wave())
    other = bars(wave(seed=2))
    s = cls(**kw)
    for k in range(len(df)):
        w = s.target_weights({P: df.iloc[: k + 1], "B-Y_USDT": other.iloc[: k + 1]})
        assert all(0 < v <= 0.5 + 1e-12 for v in w.values()) and sum(w.values()) <= 1.0 + 1e-12


def test_donchian_reset_and_shrinking_history_restart():
    df = bars(wave())
    s = Donchian(10, 5)
    first = decisions(s, df)
    assert decisions(s, df) == first  # decisions() resets, so reruns match
    s.target_weights({P: df})
    # shorter history afterwards (a new run without reset) must not reuse stale state
    assert s.target_weights({P: df.iloc[:40]}) == first[39]


def test_donchian_same_result_whether_called_every_bar_or_late():
    df = bars(wave())
    for k in (60, 150, 280):
        late = Donchian(10, 5)
        assert late.target_weights({P: df.iloc[: k + 1]}) == decisions(Donchian(10, 5), df)[k]


def test_engine_fills_next_open_for_ma_cross():
    # jump at bar 19 makes the signal fire at that close; the fill must be bar 20's open
    opens = [100.0] * 19 + [130.0] + [140.0] * 10
    df = bars(opens, closes=opens)
    res = run_backtest(MaCross(5, 20), {P: df}, ZERO, 1000.0)
    buys = res.trades[res.trades["side"] == "buy"]
    assert len(buys) == 1 and buys.iloc[0]["time"] == df.index[20]
    assert buys.iloc[0]["ref_price"] == 140.0


@pytest.mark.parametrize("cls,kw", STRATS)
def test_beats_cash_in_uptrend_and_loses_to_costs_in_chop(cls, kw):
    up = bars(100 * 1.01 ** np.arange(300))
    m = compute_metrics(run_backtest(cls(**kw), {P: up}, ZERO, 1000.0, liquidate_at_end=True), "1d")
    assert m["total_return"] > 0.5
    chop = bars(100 + 60 * ((np.arange(400) % 30) / 30))  # rises, then snaps back each cycle
    costly = CostSettings()
    m_chop = compute_metrics(run_backtest(cls(**kw), {P: chop}, costly, 1000.0, liquidate_at_end=True), "1d")
    assert m_chop["total_return"] < 0 and m_chop["round_trips"] > 3
