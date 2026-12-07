"""Long-running loop for the owner's PC. Never dies on a single failure; alerts instead."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

log = logging.getLogger(__name__)


def serve(app, handler, notifier, poll_s: int = 30, sleep: Callable[[float], None] = time.sleep,
          max_loops: int | None = None, stop: Callable[[], bool] = lambda: False) -> int:
    """tick() -> heartbeat -> Telegram commands -> sleep, forever (or max_loops, for tests)."""
    offset = None
    loops = 0
    notifier.send(f"Paper trader started: {app.meta['strategy']} on {', '.join(app.pairs)}.")
    _export(app)
    while not stop() and (max_loops is None or loops < max_loops):
        loops += 1
        try:
            res = app.tick()
            if res is not None:
                if res.skipped is None and not res.trades:
                    log.info("bar processed, no trades (equity %.2f)", res.equity)
                _export(app)
        except Exception as exc:
            msg = f"tick failed: {type(exc).__name__}: {exc}"
            log.exception(msg)
            app.store.log("ERROR", msg)
            if app.store.get("last_error") != msg:      # one alert per distinct error
                app.store.set("last_error", msg)
                notifier.send("ERROR " + msg)
        try:
            app.store.set("daemon_seen_ms", int(time.time() * 1000))  # for the dashboard
            hb = app.heartbeat_message()
            if hb:
                notifier.send(hb)
            offset = handler.poll(notifier, offset)
        except Exception:
            log.exception("housekeeping failed")
        sleep(poll_s)
    return loops


def _export(app) -> None:
    """Keep reports/paper/<run_id>/ current. A failure (e.g. a CSV open in Excel) only logs."""
    try:
        if hasattr(app, "export_reports"):
            app.export_reports()
    except Exception as exc:  # noqa: BLE001
        log.warning("report export failed: %s: %s", type(exc).__name__, exc)
