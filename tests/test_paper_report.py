import pandas as pd
import pytest
from conftest import BTC

from ctrader.app import daemon
from ctrader.app.commands import CommandHandler
from ctrader.app.paper_report import round_trips, summary, summary_text, trades_table

T0 = pd.Timestamp("2024-03-01", tz="UTC")


def tr(hours, pair, side, qty, price, fee=1.0, tds=0.0, gain=0.0, tax=0.0, spread=4.0):
    return {"time": T0 + pd.Timedelta(hours=hours), "pair": pair, "side": side, "qty": qty,
            "ref_price": price, "price": price, "notional": qty * price, "fee": fee, "tds": tds,
            "realised_gain": gain, "tax": tax, "spread_bps": spread}


def test_round_trips_group_partial_fills_and_keep_open_positions():
    df = pd.DataFrame([
        tr(0, BTC, "buy", 1.0, 100.0),
        tr(4, BTC, "buy", 1.0, 110.0),                       # add to the same position
        tr(8, "B-ETH_USDT", "buy", 2.0, 50.0),
        tr(12, BTC, "sell", 0.5, 120.0, tds=0.6),             # trim: still open
        tr(16, BTC, "sell", 1.5, 120.0, tds=1.8, tax=5.0),    # flat: closes the round trip
        tr(20, BTC, "buy", 1.0, 130.0),                       # a new position
    ])
    rt = round_trips(df)
    closed, opened = rt[rt.status == "closed"], rt[rt.status == "open"]
    assert len(closed) == 1 and sorted(opened.pair) == [BTC, "B-ETH_USDT"]
    c = closed.iloc[0]
    assert c.buys == 2 and c.sells == 2 and c.hours == pytest.approx(16)
    assert c.cost == pytest.approx(100 + 110 + 2)            # notional + buy fees
    assert c.proceeds == pytest.approx(240 - 2)              # notional - sell fees
    assert c.pnl == pytest.approx(26) and c.pnl_after_tax == pytest.approx(21)
    assert c.tds == pytest.approx(2.4)
    assert round_trips(df.iloc[0:0]).empty


def test_report_views_on_a_live_run(live):
    app = live["make"]()
    st = app.store
    assert trades_table(st) == "No trades yet."
    app.tick()
    assert "buy" in trades_table(st) and BTC in trades_table(st, last=1)
    s = summary(st, live["conn"])
    assert s["trades"] == 1 and s["buys"] == 1 and s["positions_open"] == 1
    assert s["round_trips_closed"] == 0 and s["win_rate"] is None
    assert s["half_spread_bps_avg"] == pytest.approx(1.0)    # FakePrices spread is 2 bps
    text = summary_text(s)
    assert "OK" in text and "Max drawdown" in text


def test_export_writes_readable_files(live):
    app = live["make"]()
    app.tick()
    out = app.export_reports()
    for name in ("trades.csv", "round_trips.csv", "equity.csv", "decisions.csv", "log.csv",
                 "summary.md"):
        assert (out / name).exists(), name
    trades = pd.read_csv(out / "trades.csv")
    assert len(trades) == 1 and trades.loc[0, "side"] == "buy"
    assert len(pd.read_csv(out / "equity.csv")) == 1
    assert not list(out.glob("*.tmp"))


def test_trades_and_report_commands(live):
    app = live["make"]()
    h = CommandHandler(app, "42")
    assert "No trades" in h.handle("/trades")
    app.tick()
    assert "BUY" in h.handle("/trades") and "Paper run" in h.handle("/report")
    assert "/trades" in h.handle("/help")


def test_daemon_refreshes_exports_and_survives_export_failure(live):
    app = live["make"]()
    calls = []
    app.export_reports = lambda: calls.append(1)
    daemon.serve(app, CommandHandler(app, "42"), live["spy"], poll_s=0, sleep=lambda s: None,
                 max_loops=2)
    assert len(calls) == 2                                    # at start + after the processed bar

    def bad():
        raise PermissionError("file open in Excel")
    app2 = live["make"]()
    app2.export_reports = bad
    assert daemon.serve(app2, CommandHandler(app2, "42"), live["spy"], poll_s=0,
                        sleep=lambda s: None, max_loops=1) == 1
