import re

import numpy as np
import pandas as pd
import pytest
from conftest import BTC, FakePrices, FakeSource, Spy

from ctrader.app.paper_app import PaperApp, init_run
from ctrader.config import Settings
from ctrader.data import store
from ctrader.data.downloader import sync_recent
from ctrader.strategies import candles as cd
from ctrader.strategies import get_strategy
from ctrader.strategies.indicators import adx, atr, bollinger_width, macd_hist, rsi

CHART = ["trend_pullback", "candle_reversal", "squeeze_breakout", "confluence"]
ETH = "B-ETH_USDT"


def ohlc(rows, start="2024-01-01", freq="D"):
    """rows: (open, high, low, close)."""
    a = np.asarray(rows, float)
    idx = pd.date_range(start, periods=len(a), freq=freq, tz="UTC", name="open_time")
    return pd.DataFrame({"open": a[:, 0], "high": a[:, 1], "low": a[:, 2], "close": a[:, 3],
                         "volume": 1.0}, index=idx)


def walk(n=1500, seed=1, drift=0.0004, vol=0.02, start="2020-01-01", freq="D"):
    """A random-walk market with realistic candles (wicks, gaps-free opens)."""
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(drift + vol * rng.standard_normal(n)))
    open_ = np.r_[100.0, close[:-1]]
    wick = np.abs(rng.standard_normal((2, n))) * vol * 0.6 * close
    high = np.maximum(open_, close) + wick[0]
    low = np.minimum(open_, close) - wick[1]
    return ohlc(np.c_[open_, high, low, close], start, freq)


# ---------------- indicators ----------------

def test_indicators_basic_values():
    up = pd.Series(np.arange(1.0, 40.0))
    assert rsi(up, 14).dropna().eq(100.0).all()
    down = pd.Series(np.arange(40.0, 1.0, -1))
    assert rsi(down, 14).dropna().eq(0.0).all()
    df = ohlc([(10, 12, 9, 11)] * 20)
    assert atr(df, 5).iloc[-1] == pytest.approx(3.0)


def test_indicators_do_not_depend_on_older_history():
    """Finite windows: values on a tail equal values on the full series (live window == backtest)."""
    df = walk(600)
    tail = df.iloc[-300:]
    pairs = [
        (rsi(df["close"]), rsi(tail["close"])),
        (atr(df), atr(tail)),
        (macd_hist(df["close"]), macd_hist(tail["close"])),
        (adx(df)[0], adx(tail)[0]),
        (bollinger_width(df["close"]), bollinger_width(tail["close"])),
    ]
    for full, part in pairs:
        pd.testing.assert_series_equal(full.iloc[-200:], part.iloc[-200:], check_names=False)


# ---------------- candlestick patterns ----------------

def test_candlestick_patterns_match_textbook_shapes():
    hammer = ohlc([(100, 100.6, 94, 100.5)])
    star = ohlc([(100, 106, 99.5, 99.6)])
    assert cd.hammer(hammer).iloc[-1] and not cd.shooting_star(hammer).iloc[-1]
    assert cd.shooting_star(star).iloc[-1] and not cd.hammer(star).iloc[-1]

    engulf = ohlc([(105, 106, 101, 102), (101.5, 107, 101, 106)])
    assert cd.bullish_engulfing(engulf).iloc[-1] and cd.bullish_reversal(engulf).iloc[-1]
    bear_engulf = ohlc([(102, 106, 101, 105), (105.5, 106, 100, 101)])
    assert cd.bearish_engulfing(bear_engulf).iloc[-1] and cd.bearish_reversal(bear_engulf).iloc[-1]

    morning = ohlc([(110, 111, 99, 100), (99.5, 100.5, 98.5, 99.8), (100, 108, 99.5, 107)])
    assert cd.morning_star(morning).iloc[-1]
    evening = ohlc([(100, 111, 99, 110), (110.5, 111.5, 109.5, 110.2), (110, 110.5, 101, 102)])
    assert cd.evening_star(evening).iloc[-1]

    piercing = ohlc([(110, 111, 99, 100), (99, 107, 98, 106)])
    assert cd.piercing(piercing).iloc[-1]
    assert cd.strong_bull(ohlc([(100, 110.5, 99.8, 110)])).iloc[-1]

    plain = ohlc([(100, 102, 98, 101), (101, 103, 99, 102)])
    assert not cd.bullish_reversal(plain).any() and not cd.bearish_reversal(plain).any()
    flat = ohlc([(100, 100, 100, 100)])                     # zero-range bar: no pattern
    assert not cd.bullish_reversal(flat).any()


# ---------------- the cost gate ----------------

def test_cost_gate_requires_after_tax_profit_above_cost():
    s = get_strategy("trend_pullback", cost_pct=0.5, tax_pct=30, min_edge=1.0, min_rr=1.5)
    ok, why = s.gate(100.0, 101.0, 99.0)          # +1%: (1 - 0.5) * 0.7 = 0.35 < 0.5
    assert not ok and "cost gate" in why
    ok, _ = s.gate(100.0, 102.0, 99.0)            # +2%: (2 - 0.5) * 0.7 = 1.05 > 0.5, r/r 2
    assert ok
    ok, why = s.gate(100.0, 102.0, 97.0)          # reward/risk 2/3 < 1.5
    assert not ok and "reward/risk" in why
    ok, why = s.gate(100.0, 99.0, 98.0)           # target below price
    assert not ok and "no room" in why


# ---------------- strategy behaviour ----------------

def run_incremental(strat, frames, start=0):
    """Call like the engine: once per bar with closed bars only. Returns {time: weights}."""
    strat.reset()
    idx = next(iter(frames.values())).index
    out = {}
    for k in range(start, len(idx)):
        out[idx[k]] = strat.target_weights({p: df.iloc[: k + 1] for p, df in frames.items()})
    return out


def lenient(name, **kw):
    """Gate switched off (no costs, no reward/risk floor) so the chart logic itself is exercised."""
    return get_strategy(name, cost_pct=0.0, tax_pct=0.0, min_rr=0.0, **kw)


@pytest.mark.parametrize("name", CHART)
def test_strategies_trade_and_never_look_ahead(name):
    df = walk(900, seed=3)
    s = lenient(name)
    weights = run_incremental(s, {BTC: df}, start=300)
    held = [w.get(BTC, 0.0) for w in weights.values()]
    assert any(held), f"{name} never entered on 600 bars of random walk"
    assert all(h in (0.0, 1.0) for h in held)
    # Future bars must not change past decisions: a fresh instance on a prefix agrees.
    cut = df.index[700]
    s2 = lenient(name)
    w2 = run_incremental(s2, {BTC: df.loc[:cut]}, start=300)
    assert all(w2[t] == weights[t] for t in w2)


@pytest.mark.parametrize("name", CHART)
def test_sliding_live_window_decides_like_the_full_history(name):
    """Live 1m mode feeds only the newest bars; decisions must match the full-history run."""
    df = walk(900, seed=5, freq="min", start="2026-01-01")
    full = lenient(name)
    win = lenient(name)
    window = full.lookback() + 50
    full.reset()
    win.reset()
    for k in range(window + 10, len(df)):
        a = full.target_weights({BTC: df.iloc[: k + 1]})
        b = win.target_weights({BTC: df.iloc[max(0, k + 1 - window): k + 1]})
        assert a == b, (name, df.index[k])


@pytest.mark.parametrize("name", CHART)
def test_cost_gate_blocks_every_trade_when_costs_are_too_high(name):
    df = walk(900, seed=3)
    s = get_strategy(name, cost_pct=40.0)                    # impossible to cover
    weights = run_incremental(s, {BTC: df}, start=300)
    assert not any(w for w in weights.values())


def test_trend_pullback_buys_a_hammer_dip_and_takes_profit_at_the_prior_high():
    rows = [(100 + i, 101.5 + i, 99.5 + i, 101 + i) for i in range(60)]   # uptrend, top 160.5
    rows += [(160, 160.5, 155, 155.5), (155.5, 156, 151, 151.5),           # sharp dip
             (151.5, 152, 146, 151.8)]                                     # hammer at bar 62
    rows += [(152, 154, 151.5, 153.5),                                     # rally, below target
             (153.5, 161.4, 153, 161.2), (161.2, 163, 161, 162.8)]        # closes above 160.5
    df = ohlc(rows)
    s = get_strategy("trend_pullback", trend=40, rsi_buy=60, swing=10, min_rr=1.0, cost_pct=0.5)
    w = run_incremental(s, {BTC: df}, start=45)
    t = df.index
    assert w[t[61]] == {}                                  # dip without a reversal candle: wait
    assert w[t[62]] == {BTC: 1.0} and w[t[63]] == {BTC: 1.0}   # bought on the hammer, held
    assert w[t[64]] == {} and w[t[65]] == {}               # target (the prior high) reached
    assert not s.position(BTC).long


def test_btc_filter_blocks_altcoin_entries_in_a_btc_downtrend():
    alt = walk(900, seed=3)
    btc_down = walk(900, seed=9, drift=-0.004, vol=0.005)     # BTC always under its average
    s = lenient("confluence", btc_sma=50)
    weights = run_incremental(s, {BTC: btc_down, ETH: alt.set_axis(btc_down.index)}, start=300)
    assert not any(w.get(ETH) for w in weights.values())
    s_off = lenient("confluence", btc_sma=50, btc_filter=False)
    weights = run_incremental(s_off, {BTC: btc_down, ETH: alt.set_axis(btc_down.index)}, start=300)
    assert any(w.get(ETH) for w in weights.values())


def test_strategy_notes_explain_skipped_entries():
    df = walk(900, seed=3)
    s = get_strategy("confluence", cost_pct=40.0)
    seen = []
    s.reset()
    for k in range(300, 900):
        s.target_weights({BTC: df.iloc[: k + 1]})
        seen += s.notes
    assert seen and all(n.startswith(BTC) for n in seen)
    assert any("cost gate" in n for n in seen)


# ---------------- live 1m mode ----------------

MIN = 60_000


def test_sync_recent_stores_only_the_newest_closed_candles(conn):
    start = 1_700_000_000_000 // MIN * MIN
    src = FakeSource([{"time": start + i * MIN, "open": 1, "high": 2, "low": 0.5, "close": 1.5,
                       "volume": 1} for i in range(5000)])
    now = start + 4999 * MIN + 30_000                     # newest candle still forming
    n = sync_recent(conn, src, "coindcx", [BTC], "1m", limit=1000, now_ms=now)
    assert n[BTC] == 999 and src.calls == 1               # one request, no history walk
    df = store.load_candles(conn, "coindcx", BTC, "1m")
    assert len(df) == 999 and int(df.index[-1].value // 1_000_000) == start + 4998 * MIN


def test_live_mode_rejects_bar_counting_strategies(conn):
    s = Settings()
    s.paper.strategy, s.paper.params, s.paper.live_window = "donchian", {}, 1000
    with pytest.raises(ValueError, match="sliding live window"):
        init_run(conn, s, rate=100.0)


def test_live_1m_paper_tick_uses_window_and_saves_strategy_notes(conn, tmp_path):
    s = Settings()
    s.backtest.reports_dir = str(tmp_path / "reports")
    s.paper.strategy, s.paper.interval, s.paper.live_window = "confluence", "1m", 400
    s.paper.params = {"cost_pct": 40.0}                   # every signal is blocked by the gate
    s.paper.pairs, s.paper.run_delay_s = [BTC], 5
    df = walk(3000, seed=3, freq="min", start="2026-01-01")
    store.upsert_candles(conn, "coindcx", BTC, "1m", [
        {"time": int(t.value // 1_000_000), "open": r.open, "high": r.high, "low": r.low,
         "close": r.close, "volume": 1.0} for t, r in df.iterrows()])
    init_run(conn, s, rate=100.0)
    last_ms = int(df.index[-1].value // 1_000_000)
    app = PaperApp(conn, s, notifier=Spy(), now_fn=lambda: (last_ms + MIN) / 1000 + 10,
                   prices=FakePrices(float(df["close"].iloc[-1])), sync=False)
    res = app.tick()
    assert res is not None and res.trades == [] and app.tick() is None
    hist = app._latest_common_bar()[1][BTC]
    assert len(hist) <= 402                                # only the live window was loaded
    assert all(r.startswith("strategy:") for r in res.reasons)
    assert re.search(r"bar \d{4}-\d{2}-\d{2} \d{2}:\d{2}: 0 trade", app.store.recent_log(1)[0][2])
