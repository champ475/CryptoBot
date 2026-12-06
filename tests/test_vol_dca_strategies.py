import numpy as np
import pandas as pd
import pytest
from conftest import ZERO, bars

from ctrader.backtest.engine import run_backtest
from ctrader.strategies import REGISTRY, get_strategy
from ctrader.strategies.dca_trend import DcaTrend
from ctrader.strategies.vol_target_trend import VolTargetTrend

P = "B-X_USDT"


def wave(n=300, seed=1):
    rng = np.random.default_rng(seed)
    drift = np.concatenate([np.full(n // 3, 0.01), np.full(n // 3, -0.012),
                            np.full(n - 2 * (n // 3), 0.01)])
    return 100 * np.cumprod(1 + drift + rng.normal(0, 0.01, n))


STRATS = [(VolTargetTrend, {"sma": 20, "target_vol": 0.5, "vol_window": 10}),
          (DcaTrend, {"sma": 20, "step": 0.2, "interval": 7})]


def decisions(s, df):
    s.reset()
    return [s.target_weights({P: df.iloc[: k + 1]}) for k in range(len(df))]


def test_registered():
    assert isinstance(get_strategy("vol_target_trend", sma=100, target_vol=0.3, vol_window=20),
                      VolTargetTrend)
    assert isinstance(get_strategy("dca_trend", sma=100, step=0.1, interval=7), DcaTrend)
    assert {"vol_target_trend", "dca_trend"} <= set(REGISTRY)


@pytest.mark.parametrize("cls,kw", [(VolTargetTrend, {"sma": 1}), (VolTargetTrend, {"vol_window": 1}),
                                    (VolTargetTrend, {"target_vol": 0}), (DcaTrend, {"sma": 1}),
                                    (DcaTrend, {"step": 0}), (DcaTrend, {"step": 1.5}),
                                    (DcaTrend, {"interval": 0})])
def test_invalid_params(cls, kw):
    with pytest.raises(ValueError):
        cls(**kw)


def test_vol_target_sizes_inversely_to_volatility_and_caps_at_one():
    n = 60
    calm = bars(100 * 1.002 ** np.arange(n))                       # tiny vol, uptrend
    rng = np.random.default_rng(0)
    wild = bars(100 * np.cumprod(1 + 0.01 + rng.normal(0, 0.05, n)))  # high vol, uptrend
    s = VolTargetTrend(sma=20, target_vol=0.5, vol_window=10)
    assert s.target_weights({P: calm}) == {P: 1.0}
    w_wild = s.target_weights({P: wild})
    r = wild["close"].pct_change().iloc[-10:].std(ddof=1) * np.sqrt(365)
    if wild["close"].iloc[-1] > wild["close"].iloc[-20:].mean():
        assert w_wild[P] == pytest.approx(min(1.0, 0.5 / r)) and w_wild[P] < 1.0
    down = bars(100 * 0.99 ** np.arange(n))
    assert s.target_weights({P: down}) == {}


def test_dca_scales_in_by_steps_on_calendar_and_exits_below_sma():
    s = DcaTrend(sma=5, step=0.25, interval=7)
    up = bars(100 * 1.01 ** np.arange(80))
    w = [s.target_weights({P: up.iloc[: k + 1]}).get(P, 0.0) for k in range(len(up))]
    assert w[3] == 0.0                                  # SMA not available yet
    assert w == sorted(w) and max(w) == 1.0             # only ratchets up, caps at a full slot
    assert set(np.round(np.unique(w), 6)) <= {0.0, 0.25, 0.5, 0.75, 1.0}
    step_up_bars = [k for k in range(1, len(w)) if w[k] > w[k - 1]]
    gaps = np.diff([up.index[k].timestamp() for k in step_up_bars]) / 86400
    assert (gaps == 7).all()                            # one step per 7-day bucket
    crash = pd.concat([up, bars([50.0] * 3, start=str((up.index[-1] + pd.Timedelta(days=1)).date()))])
    assert s.target_weights({P: crash}) == {}           # below the SMA: all out at once


def test_dca_long_runs_saturate_even_though_only_the_tail_is_scanned():
    s = DcaTrend(sma=5, step=0.1, interval=7)
    up = bars(100 * 1.003 ** np.arange(900))
    assert s.target_weights({P: up}) == {P: 1.0}


@pytest.mark.parametrize("cls,kw", STRATS)
def test_no_lookahead_and_prefix_equality(cls, kw):
    df = bars(wave())
    base = decisions(cls(**kw), df)
    for k in (40, 100, 180, 250):
        mut = df.copy()
        for col in ("open", "high", "low", "close"):
            mut.iloc[k + 1:, mut.columns.get_loc(col)] *= 0.1
        assert decisions(cls(**kw), mut)[: k + 1] == base[: k + 1]
        assert cls(**kw).target_weights({P: df.iloc[: k + 1]}) == base[k]


@pytest.mark.parametrize("cls,kw", STRATS)
def test_warmup_empty_and_weights_valid(cls, kw):
    s = cls(**kw)
    assert s.target_weights({}) == {}
    assert s.target_weights({P: bars(np.linspace(100, 120, 5))}) == {}
    a, b = bars(wave()), bars(wave(seed=2))
    for k in range(len(a)):
        w = s.target_weights({P: a.iloc[: k + 1], "B-Y_USDT": b.iloc[: k + 1]})
        assert all(0 < v <= 0.5 + 1e-12 for v in w.values()) and sum(w.values()) <= 1.0 + 1e-12


@pytest.mark.parametrize("cls,kw", STRATS)
def test_engine_runs_and_buys_at_next_open(cls, kw):
    df = bars(100 * 1.01 ** np.arange(200))
    res = run_backtest(cls(**kw), {P: df}, ZERO, 1000.0, liquidate_at_end=True)
    buys = res.trades[res.trades["side"] == "buy"]
    assert len(buys) >= 1
    for r in buys.itertuples():
        assert r.ref_price == df.loc[r.time, "open"]
    assert res.equity["equity"].iloc[-1] > 1000.0
