import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from conftest import BTC, DAY, fill

from ctrader.app.paper_app import init_run
from ctrader.app.paper_store import PaperStore
from ctrader.dashboard.data import list_runs, run_detail
from ctrader.dashboard.server import PriceCache, make_handler


def test_reset_archives_the_run_and_discard_deletes_it(live):
    app = live["make"]()
    app.tick()
    conn, s = live["conn"], live["s"]
    info = init_run(conn, s, rate=100.0, reset=True)
    old = info["archived_as"]
    assert old and old.startswith("default@")
    arch = PaperStore(conn, old)
    assert len(arch.trades()) == 1 and arch.get("archived_at") is not None
    assert PaperStore(conn, "default").trades().empty            # fresh active run
    info2 = init_run(conn, s, rate=100.0, reset=True, discard=True)
    assert info2["archived_as"] is None
    assert {r["run_id"] for r in list_runs(conn, "default")} == {"default", old}


def test_run_detail_values_holdings_at_live_prices(live):
    app = live["make"]()
    app.tick()
    conn, s = live["conn"], live["s"]
    now = int(live["clock"]["now"] * 1000)
    d = run_detail(conn, s, "default", price_fn=lambda pairs: {p: 200.0 for p in pairs},
                   now_ms=now)
    json.dumps(d, allow_nan=False)                                # strictly JSON-safe
    assert d["active"] and d["status"] == "running" and d["account"]["prices_live"]
    (h,) = d["holdings"]
    assert h["pair"] == BTC and h["ltp"] == 200.0 and h["price_source"] == "live"
    assert h["value"] == pytest.approx(h["qty"] * 200.0)
    assert h["pnl"] == pytest.approx(h["value"] - h["cost"])
    a = d["account"]
    assert a["equity"] == pytest.approx(a["cash"] + h["value"])
    assert a["unrealised_pnl"] == pytest.approx(h["pnl"])
    assert len(d["trades"]) == 1 and len(d["round_trips"]) == 1
    assert d["curve"][0]["equity"] == d["initial_cash"] and d["curve"][-1].get("live")
    assert d["next_bar_due_ms"] == live["last_bar"] + 2 * DAY + s.paper.run_delay_s * 1000


def test_run_detail_falls_back_to_closes_when_offline_and_freezes_archived_runs(live):
    app = live["make"]()
    app.tick()
    conn, s = live["conn"], live["s"]

    def offline(pairs):
        raise ConnectionError

    d = run_detail(conn, s, "default", price_fn=offline)
    assert not d["account"]["prices_live"] and d["holdings"][0]["price_source"] == "close"
    old = init_run(conn, s, rate=100.0, reset=True)["archived_as"]
    fill(conn, n=70, px0=100.0)                                   # market moves on afterwards
    d = run_detail(conn, s, old, price_fn=lambda p: {x: 1e6 for x in p})
    assert not d["active"] and d["status"] == "archived" and d["risk"] is None
    assert d["holdings"][0]["ltp"] < 1000                          # not the live 1e6 price
    runs = list_runs(conn, "default")
    assert runs[0]["active"] and runs[1]["run_id"] == old and runs[1]["trades"] == 1


def test_price_cache_reuses_recent_prices_and_skips_failures():
    calls = []

    def fetch(p):
        calls.append(p)
        if p == "BAD":
            raise ConnectionError
        return 5.0

    pc = PriceCache(fetch, ttl_s=60)
    assert pc(["A", "BAD"]) == {"A": 5.0}
    assert pc(["A"]) == {"A": 5.0} and calls == ["A", "BAD"]


@pytest.fixture
def server(live, tmp_path):
    import sqlite3

    from ctrader.db import init_schema
    db = tmp_path / "t.db"
    disk = sqlite3.connect(db)
    init_schema(disk)
    live["conn"].backup(disk)                                     # the live fixture's data on disk
    disk.close()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                make_handler(live["s"], db, lambda pairs: {}))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", db
    httpd.shutdown()
    httpd.server_close()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_server_routes_and_is_read_only(live, server):
    live["make"]().tick()
    import sqlite3
    base, db = server
    c = sqlite3.connect(db)
    live["conn"].backup(c)
    c.close()
    code, body = _get(base + "/")
    assert code == 200 and b"ctrader" in body
    code, body = _get(base + "/api/runs")
    runs = json.loads(body)
    assert code == 200 and runs["active"] == "default" and len(runs["runs"]) == 1
    code, body = _get(base + "/api/run?id=default")
    assert code == 200 and len(json.loads(body)["trades"]) == 1
    assert _get(base + "/api/run?id=nope")[0] == 404
    assert _get(base + "/nothing")[0] == 404
