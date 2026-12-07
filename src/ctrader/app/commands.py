"""Telegram commands. Pure text in, text out, so they are easy to test."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)
HELP = "/status  /positions  /trades  /report  /pause  /resume  /help"


class CommandHandler:
    def __init__(self, app, chat_id: str):
        self.app, self.chat_id = app, str(chat_id)

    def handle(self, text: str) -> str:
        cmd = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""
        st = self.app.store
        if cmd == "/status":
            return self.app.status_text()
        if cmd == "/positions":
            return self.app.positions_text()
        if cmd == "/trades":
            from ctrader.app.paper_report import trades_short
            return trades_short(st, 10)
        if cmd == "/report":
            from ctrader.app.paper_report import summary, summary_text
            s = self.app.settings
            return summary_text(summary(st, self.app.conn, s.data.exchange, s.costs.slippage_bps))
        if cmd == "/pause":
            st.set("paused", True)
            st.log("INFO", "paused by owner")
            return "Paused: no new decisions or orders until /resume (equity is still recorded)."
        if cmd == "/resume":
            st.set("paused", False)
            was_halted = bool(st.get("halted", False))
            if was_halted:
                curve = st.equity_curve()
                eq = float(curve["equity"].iloc[-1]) if len(curve) else self.app.meta["initial_cash"]
                st.set("halted", False)
                st.set("halt_reason", "")
                st.set("peak", eq)  # restart the drawdown clock from here
            st.log("INFO", "resumed by owner" + (" (halt cleared)" if was_halted else ""))
            return "Resumed" + (" and halt cleared (drawdown peak reset to current equity)."
                                if was_halted else ".")
        if cmd in ("/help", "/start"):
            return HELP
        return f"Unknown command. {HELP}"

    def poll(self, notifier, offset: int | None) -> int | None:
        """Handle new Telegram messages; only the configured chat may control the bot."""
        for upd in notifier.get_updates(offset, timeout=0):
            offset = upd["update_id"] + 1
            msg = upd.get("message") or {}
            if str((msg.get("chat") or {}).get("id")) != self.chat_id or "text" not in msg:
                continue
            notifier.send(self.handle(msg["text"]))
        return offset
