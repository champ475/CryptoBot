"""Telegram alerts and command polling. Never raises: a dead notifier must not stop trading."""

from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"


class NullNotifier:
    enabled = False

    def send(self, text: str) -> bool:
        log.info("[alert] %s", text)
        return False

    def get_updates(self, offset: int | None = None, timeout: int = 0) -> list[dict]:
        return []


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, session: requests.Session | None = None,
                 timeout_s: float = 15.0):
        self.token, self.chat_id = token, str(chat_id)
        self._s = session or requests.Session()
        self._timeout = timeout_s

    enabled = True

    def _call(self, method: str, **payload):
        r = self._s.post(API.format(token=self.token, method=method), json=payload,
                         timeout=self._timeout + payload.get("timeout", 0))
        r.raise_for_status()
        return r.json()

    def send(self, text: str) -> bool:
        log.info("[alert] %s", text)  # keep a file record of every alert, delivered or not
        try:
            self._call("sendMessage", chat_id=self.chat_id, text=text[:4000])
            return True
        except Exception as exc:  # noqa: BLE001 - alerts are best effort
            log.warning("telegram send failed: %s", type(exc).__name__)  # never log the token
            return False

    def get_updates(self, offset: int | None = None, timeout: int = 0) -> list[dict]:
        try:
            body = self._call("getUpdates", offset=offset, timeout=timeout)
            return body.get("result", [])
        except Exception as exc:  # noqa: BLE001
            log.warning("telegram poll failed: %s", type(exc).__name__)
            return []


def make_notifier(token: str, chat_id: str):
    return TelegramNotifier(token, chat_id) if token and chat_id else NullNotifier()
