import json
import sqlite3

import numpy as np
import pandas as pd
import pytest
from conftest import ZERO, bars

from ctrader.app import daemon
from ctrader.app.commands import CommandHandler
from ctrader.app.paper_app import PaperApp, init_run
from ctrader.app.paper_store import PaperStore
from ctrader.app.replay import NO_LIMITS, replay
from ctrader.backtest.engine import run_backtest
from ctrader.broker.paper import PaperBroker
from ctrader.config import CostSettings, RiskSettings, Settings
from ctrader.data import store
from ctrader.db import init_schema
from ctrader.notify.telegram import NullNotifier, TelegramNotifier
from ctrader.risk.manager import RiskContext, RiskManager
from ctrader.strategies.donchian import Donchian
from ctrader.strategies.ma_cross import MaCross
from ctrader.strategies.momentum_rotation import MomentumRotation

DAY = 86_400_000
BTC = "B-BTC_USDT"


# ---------------- broker ----------------

def test_paper_broker_trades_and_round_trips_through_a_snapshot():
    b = PaperBroker(ZERO, 1000.0)
    trades = b.rebalance(pd.Timestamp("2024-01-01", tz="UTC"), {BTC: 0.5}, {BTC: 100.0}, 0.01, {})
    assert len(trades) == 1 and trades[0].side == "buy" and b.qty(BTC) == pytest.approx(5.0)
    snap = json.loads(json.dumps(b.snapshot()))          # must survive JSON
    b2 = PaperBroker.from_snapshot(ZERO, snap)
    assert b2.cash == pytest.approx(b.cash) and b2.qty(BTC) == pytest.approx(5.0)
    assert b2.equity({BTC: 120.0}) == pytest.approx(b.equity({BTC: 120.0}))


def test_paper_broker_applies_fee_slippage_and_tds():
    cfg = CostSettings()
    b = PaperBroker(cfg, 10_000.0)
    t = pd.Timestamp("2024-01-01", tz="UTC")
    (buy,) = b.rebalance(t, {BTC: 1.0}, {BTC: 100.0}, 0.01, {})
    assert buy.price == pytest.approx(100.0 * (1 + cfg.slippage_bps / 10_000)) and buy.fee > 0
    (sell,) = b.rebalance(t, {}, {BTC: 100.0}, 0.01, {})
    assert sell.side == "sell" and sell.tds == pytest.approx(sell.notional * 0.01)


def test_broker_refuses_to_run_with_a_held_pair_it_cannot_price():
    b = PaperBroker(ZERO, 1000.0, {BTC: (1.0, 100.0)})
    with pytest.raises(ValueError, match="no price"):
        b.rebalance(pd.Timestamp("2024-01-01", tz="UTC"), {}, {"B-ETH_USDT": 10.0}, 0.01, {})


def test_live_broker_is_not_available_yet():
    from ctrader.broker.coindcx import CoinDCXBroker

    with pytest.raises(NotImplementedError):
        CoinDCXBroker()


# ---------------- risk manager ----------------

def ctx(**kw):
    base = {"equity": 100.0, "peak_equity": 100.0, "day_start_equity": 100.0, "current_weights": {},
            "halted": False}
    return RiskContext(**{**base, **kw})


def rm(**kw):
    return RiskManager(RiskSettings(**kw))


def test_risk_caps_position_and_total_exposure():
    d = rm(max_position_pct=40).adjust({"A": 0.9, "B": 0.1}, ctx())
    assert d.weights == {"A": 0.4, "B": 0.1} and any("capped" in r for r in d.reasons)
    d = rm(max_total_exposure_pct=50).adjust({"A": 0.5, "B": 0.5}, ctx())
    assert sum(d.weights.values()) == pytest.approx(0.5) and d.weights["A"] == pytest.approx(0.25)


def test_risk_none_passes_through_and_clean_proposals_are_untouched():
    assert rm().adjust(None, ctx()).weights is None
    d = rm().adjust({"A": 0.3}, ctx())
    assert d.weights == {"A": 0.3} and d.reasons == [] and not d.halt


def test_drawdown_circuit_breaker_flattens_and_halts_even_for_hold():
    d = rm(max_drawdown_halt_pct=30).adjust({"A": 1.0}, ctx(equity=65.0))
    assert d.halt and d.weights == {} and "circuit breaker" in d.reasons[0]
    assert rm(max_drawdown_halt_pct=30).adjust(None, ctx(equity=65.0)).weights == {}
    assert not rm(max_drawdown_halt_pct=30).adjust({"A": 1.0}, ctx(equity=75.0)).halt


def test_halted_stays_flat_until_resumed():
    d = rm().adjust({"A": 1.0}, ctx(halted=True))
    assert d.halt and d.weights == {}


def test_daily_loss_blocks_buying_but_allows_reducing():
    r = rm(daily_loss_limit_pct=5)
    d = r.adjust({"A": 0.6, "B": 0.3}, ctx(equity=94.0, current_weights={"A": 0.4, "B": 0.8}))
    assert d.weights == {"A": 0.4, "B": 0.3} and any("daily loss" in x for x in d.reasons)
    assert r.adjust({"A": 0.9}, ctx(equity=97.0)).weights == {"A": 0.9}


# ---------------- store: atomic steps ----------------

def make_store():
    conn = sqlite3.connect(":memory:")
    init_schema(conn)
    ps = PaperStore(conn, "t")
    ps.create("s", {}, [BTC], "1d", 1000.0, 1000.0, 100.0, {"cash": 1000.0, "positions": {}})
    return conn, ps


def test_save_step_is_all_or_nothing():
    conn, ps = make_store()
    with pytest.raises(TypeError):                       # un-serialisable state aborts mid-way
        ps.save_step(1, [], {}, {BTC: 1.0}, {BTC: 1.0}, [], 900.0, 900.0, 0.0,
                     {"cash": 900.0, "positions": {}}, {"bad": object()})
    assert conn.execute("SELECT COUNT(*) FROM paper_equity").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM paper_decisions").fetchone()[0] == 0
    assert ps.account()["cash"] == 1000.0                # snapshot not advanced


def test_store_reset_and_missing_run():
    _conn, ps = make_store()
    ps.set("k", {"a": 1})
    assert ps.get("k") == {"a": 1} and ps.exists()
    ps.reset()
    assert not ps.exists() and ps.get("k") is None
    with pytest.raises(LookupError):
        ps.meta()


# ---------------- replay == backtest (the Phase 4 'done when') ----------------

def walk(n=400, seed=1, base=100.0):
    rng = np.random.default_rng(seed)
    return bars(base * np.cumprod(1 + rng.normal(0.0008, 0.02, n)),
                closes=None, start="2022-01-01")


def candles_for(seed_pairs):
    out = {}
    for i, p in enumerate(seed_pairs):
        rng = np.random.default_rng(10 + i)
        o = 100 * np.cumprod(1 + rng.normal(0.0008, 0.02, 400))
        c = o * (1 + rng.normal(0, 0.01, 400))
        out[p] = bars(o, closes=c, start="2022-01-01")
    return out


@pytest.mark.parametrize("make", [lambda: MaCross(5, 20), lambda: Donchian(10, 5),
                                  lambda: MomentumRotation(10, 2, 7)])
@pytest.mark.parametrize("cfg", [ZERO, CostSettings()])
def test_replay_through_runner_matches_the_backtester_exactly(make, cfg):
    pairs = ["B-A_USDT", "B-B_USDT", "B-C_USDT"]
    candles = candles_for(pairs)
    ps, broker = replay(make(), candles, cfg, 100_000.0)
    bt = run_backtest(make(), candles, cfg, 100_000.0)
    a, b = ps.trades().reset_index(drop=True), bt.trades.reset_index(drop=True)
    assert len(a) == len(b) > 0
    assert (a["pair"] == b["pair"]).all() and (a["side"] == b["side"]).all()
    for col in ("qty", "price", "fee", "tds", "realised_gain", "tax"):
        np.testing.assert_allclose(a[col], b[col], rtol=1e-12, atol=1e-9)
    assert (a["time"] == pd.to_datetime(b["time"], utc=True)).all()
    assert broker.cash == pytest.approx(bt.equity["cash"].iloc[-1], rel=1e-9)
    for p in pairs:
        held = bt.trades[bt.trades["pair"] == p]
        bought = held[held["side"] == "buy"]["qty"].sum() - held[held["side"] == "sell"]["qty"].sum()
        assert broker.qty(p) == pytest.approx(bought, abs=1e-9)


def test_replay_requires_aligned_timestamps():
    with pytest.raises(ValueError, match="identical timestamps"):
        replay(MaCross(5, 20), {"B-A_USDT": walk(50), "B-B_USDT": walk(60)}, ZERO, 1000.0)


def test_runner_blocks_a_halted_run_from_buying_even_if_the_strategy_asks():
    candles = {BTC: walk(120)}
    limits = RiskSettings(max_drawdown_halt_pct=0.0001)   # trips on the first drawdown at all
    ps, broker = replay(MaCross(3, 10), candles, ZERO, 1000.0, limits=limits)
    assert ps.get("halted") is True
    t = ps.trades()
    if len(t):
        assert t["side"].iloc[-1] == "sell" or broker.qty(BTC) == 0
    assert broker.qty(BTC) == pytest.approx(0.0)


# ---------------- live app ----------------

class FakePrices:
    def __init__(self, px):
        self.px = px

    def quote(self, pairs):
        return {p: self.px for p in pairs}, {p: 2.0 for p in pairs}


class Spy:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)
        return True

    def get_updates(self, offset=None, timeout=0):
        return []


def fill(conn, n=60, start="2024-01-01", px0=100.0):
    start_ms = int(pd.Timestamp(start, tz="UTC").timestamp() * 1000)
    store.upsert_candles(conn, "coindcx", BTC, "1d", [
        {"time": start_ms + i * DAY, "open": px0 + i, "high": px0 + i + 2, "low": px0 + i - 1,
         "close": px0 + i + 1, "volume": 5.0} for i in range(n)])
    return start_ms + (n - 1) * DAY       # open_time of the newest bar


@pytest.fixture
def live(conn):
    last_bar = fill(conn)
    s = Settings()
    s.paper.run_delay_s = 120
    clock = {"now": (last_bar + DAY) / 1000 + 300}
    prices = FakePrices(161.0)
    init_run(conn, s, rate=100.0)
    spy = Spy()

    def make():
        return PaperApp(conn, s, notifier=spy, now_fn=lambda: clock["now"], prices=prices,
                        sync=False)

    return {"conn": conn, "s": s, "clock": clock, "prices": prices, "spy": spy, "make": make,
            "last_bar": last_bar}


def test_init_converts_inr_to_usdt_with_the_funding_costs(conn):
    s = Settings()
    info = init_run(conn, s, rate=100.0)
    # INR 1,00,000 buys USDT at mid*(1+16bps) with a 0.5% fee + 18% GST on top
    assert info["initial_cash"] == pytest.approx(100_000 / (1.0016 * 1.0059) / 100.0)
    with pytest.raises(FileExistsError):
        init_run(conn, s, rate=100.0)
    init_run(conn, s, rate=100.0, reset=True)                 # explicit reset is allowed


def test_tick_trades_once_and_is_idempotent_across_restarts(live):
    app = live["make"]()
    res = app.tick()
    assert res is not None and len(res.trades) == 1 and res.trades[0].side == "buy"
    qty = app.broker.qty(BTC)
    assert qty > 0 and app.tick() is None                      # same bar: nothing
    app2 = live["make"]()                                      # simulated crash + restart
    assert app2.broker.qty(BTC) == pytest.approx(qty) and app2.tick() is None
    assert len(app2.store.trades()) == 1
    assert any("BUY" in m for m in live["spy"].sent)
    assert "running" in app2.status_text() and BTC in app2.positions_text()


def test_next_bar_is_processed_only_when_due(live):
    app = live["make"]()
    app.tick()
    fill(live["conn"], n=61)                                   # one more closed bar arrives
    assert app.tick() is None                                  # not due yet (processed + 2 bars)
    live["clock"]["now"] += 2 * 86400
    res = app.tick()
    assert res is not None and app.store.get("processed_bar_ms") == live["last_bar"] + DAY


def test_price_sanity_skips_trading_and_alerts(live):
    live["prices"].px = 300.0                                   # last close is ~160
    app = live["make"]()
    res = app.tick()
    assert res.skipped == "price sanity" and not res.trades and app.broker.qty(BTC) == 0
    assert any("price sanity" in m for m in live["spy"].sent)


def test_pause_stops_orders_but_records_equity_and_resume_restores(live):
    app = live["make"]()
    h = CommandHandler(app, "42")
    assert "Paused" in h.handle("/pause")
    res = app.tick()
    assert res.skipped == "paused" and not res.trades and len(app.store.equity_curve()) == 1
    assert app.store.get("processed_bar_ms") == live["last_bar"]
    h.handle("/resume")
    assert app.store.get("paused") is False


def test_halt_flattens_and_resume_clears_and_resets_the_peak(live):
    app = live["make"]()
    app.tick()
    assert app.broker.qty(BTC) > 0
    app.store.set("peak", 1e9)                                  # force a huge drawdown from peak
    fill(live["conn"], n=61)
    live["clock"]["now"] += 2 * 86400
    res = app.tick()
    assert res.halted and app.broker.qty(BTC) == 0 and app.store.get("halted") is True
    assert any("HALT" in m for m in live["spy"].sent)
    # a halted run does not buy back in on later bars
    fill(live["conn"], n=62)
    live["clock"]["now"] += 86400
    assert app.tick().trades == []
    reply = CommandHandler(app, "42").handle("/resume")
    assert "halt cleared" in reply and app.store.get("halted") is False
    assert app.store.get("peak") < 1e9


def test_heartbeat_fires_once_per_late_bar(live):
    app = live["make"]()
    app.tick()
    assert app.heartbeat_message() is None
    live["clock"]["now"] += 4 * 86400 + 7300                   # well past due + grace
    msg = app.heartbeat_message()
    assert msg and "HEARTBEAT" in msg and app.heartbeat_message() is None


def test_tick_waits_when_candles_are_missing(conn):
    s = Settings()
    init_run(conn, s, rate=100.0)
    app = PaperApp(conn, s, now_fn=lambda: 2e9, prices=FakePrices(100.0), sync=False)
    assert app.tick() is None and "waiting" in app.store.recent_log(1)[0][2]


# ---------------- commands, daemon, telegram ----------------

def test_commands_and_chat_authorisation(live):
    app = live["make"]()
    h = CommandHandler(app, "42")
    assert "Paper run" in h.handle("/status") and "Unknown" in h.handle("/nope")
    assert "/status" in h.handle("/help")

    class N(Spy):
        def get_updates(self, offset=None, timeout=0):
            return [{"update_id": 7, "message": {"chat": {"id": 999}, "text": "/pause"}},
                    {"update_id": 8, "message": {"chat": {"id": 42}, "text": "/status"}}]

    n = N()
    assert h.poll(n, None) == 9
    assert app.store.get("paused") is False                     # stranger ignored
    assert len(n.sent) == 1 and "Paper run" in n.sent[0]


def test_daemon_survives_errors_and_alerts_once_per_distinct_error(live):
    app = live["make"]()
    spy = live["spy"]

    def boom(force=False):
        raise RuntimeError("data source down")

    app.tick = boom
    sleeps = []
    n = daemon.serve(app, CommandHandler(app, "42"), spy, poll_s=7, sleep=sleeps.append, max_loops=3)
    assert n == 3 and sleeps == [7, 7, 7]
    assert sum("data source down" in m for m in spy.sent) == 1
    assert any("started" in m for m in spy.sent)


def test_telegram_notifier_never_raises_and_never_logs_the_token(caplog):
    class Bad:
        def post(self, *a, **k):
            raise ConnectionError("boom https://api.telegram.org/botSECRET123/sendMessage")

    n = TelegramNotifier("SECRET123", "42", session=Bad())
    with caplog.at_level("WARNING"):
        assert n.send("hi") is False and n.get_updates() == []
    assert "SECRET123" not in caplog.text
    assert NullNotifier().send("x") is False


def test_telegram_notifier_posts_expected_payload():
    calls = []

    class Resp:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    class Sess:
        def post(self, url, json=None, timeout=None):
            calls.append((url, json))
            return Resp({"result": [{"update_id": 1}]})

    n = TelegramNotifier("T", "42", session=Sess())
    assert n.send("hello") is True and n.get_updates(5) == [{"update_id": 1}]
    assert calls[0][0].endswith("/botT/sendMessage") and calls[0][1] == {"chat_id": "42", "text": "hello"}
    assert calls[1][1]["offset"] == 5


def test_orderbook_parsing():
    from ctrader.data.coindcx_client import CoinDCXClient

    c = CoinDCXClient()
    c._get = lambda url, params=None: {"bids": {"104.0": 5, "104.17": 2}, "asks": {"104.6": 1, "104.5": 3}}
    book = c.get_orderbook("I-USDT_INR")
    assert book["bids"][0] == (104.17, 2.0) and book["asks"][0] == (104.5, 3.0)


def test_noop_limits_do_not_change_proposals():
    d = RiskManager(NO_LIMITS).adjust({"A": 1.0}, ctx(equity=1.0, peak_equity=100.0))
    assert d.weights == {"A": 1.0} and not d.halt        # a 99% drawdown does not trip no-op limits
