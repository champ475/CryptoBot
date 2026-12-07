"""Local dashboard server: `ctrader dashboard`. Standard library only, bound to 127.0.0.1.

Read-only: it opens the database with `query_only`, so it can never change a run. Control the
trader with the CLI or Telegram (/pause, /resume). Live prices come from the public CoinDCX order
book (mid price), cached for a few seconds; when offline the last stored close is shown instead.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from ctrader.config import Settings
from ctrader.dashboard.data import list_runs, run_detail

log = logging.getLogger(__name__)


class PriceCache:
    def __init__(self, fetch, ttl_s: float = 15.0):
        self.fetch, self.ttl = fetch, ttl_s
        self._lock = threading.Lock()
        self._data: dict[str, tuple[float, float]] = {}

    def __call__(self, pairs: list[str]) -> dict[str, float]:
        now, out = time.time(), {}
        with self._lock:
            for p in pairs:
                hit = self._data.get(p)
                if hit and now - hit[0] < self.ttl:
                    out[p] = hit[1]
                    continue
                try:
                    out[p] = float(self.fetch(p))
                    self._data[p] = (now, out[p])
                except Exception as exc:  # noqa: BLE001 - offline: caller falls back
                    log.debug("price fetch failed for %s: %s", p, type(exc).__name__)
        return out


def orderbook_mid(client):
    from ctrader.app.paper_app import _mid_and_spread
    return lambda pair: _mid_and_spread(client.get_orderbook(pair))[0]


def make_handler(settings: Settings, db_path, price_fn):
    index_html = resources.files("ctrader.dashboard").joinpath("static/index.html").read_bytes()

    def connect() -> sqlite3.Connection:
        c = sqlite3.connect(db_path, timeout=10)
        c.execute("PRAGMA query_only=ON")
        return c

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the console quiet
            log.debug("dashboard: " + fmt, *args)

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj, allow_nan=False).encode(), "application/json")

        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, index_html, "text/html; charset=utf-8")
                if url.path == "/api/runs":
                    with connect() as c:
                        return self._json({"active": settings.paper.run_id,
                                           "runs": list_runs(c, settings.paper.run_id)})
                if url.path == "/api/run":
                    run_id = parse_qs(url.query).get("id", [settings.paper.run_id])[0]
                    with connect() as c:
                        try:
                            return self._json(run_detail(c, settings, run_id, price_fn))
                        except LookupError:
                            return self._json({"error": f"no run {run_id!r}"}, 404)
                return self._json({"error": "not found"}, 404)
            except ConnectionError:   # the browser closed the tab mid-response: not an error
                log.debug("dashboard client disconnected")
                return None
            except Exception as exc:
                log.exception("dashboard request failed")
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    return Handler


def serve(settings: Settings, host: str = "127.0.0.1", port: int = 8050,
          price_fn=None) -> None:
    if price_fn is None:
        from ctrader.data.coindcx_client import CoinDCXClient
        price_fn = PriceCache(orderbook_mid(CoinDCXClient(settings.data.min_request_interval_s)))
    httpd = ThreadingHTTPServer((host, port), make_handler(settings, settings.db_path, price_fn))
    print(f"Dashboard on http://{host}:{port}  (read-only; Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        httpd.server_close()
