"""CoinDCX public REST client (no API keys needed)."""

from __future__ import annotations

import logging
import time
from typing import Protocol

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)

CANDLES_URL = "https://public.coindcx.com/market_data/candles"
MARKETS_URL = "https://api.coindcx.com/exchange/v1/markets_details"
ORDERBOOK_URL = "https://public.coindcx.com/market_data/orderbook"


class ApiError(Exception):
    """Non-retryable API error (e.g. 4xx validation)."""


class TransientError(Exception):
    """Retryable error (network, 429, 5xx)."""


class CandleSource(Protocol):
    """Anything that can return closed candles; lets us add other sources later."""

    def get_candles(
        self, pair: str, interval: str, start_ms: int | None, end_ms: int | None, limit: int
    ) -> list[dict]: ...


class CoinDCXClient:
    def __init__(self, min_interval_s: float = 0.25, timeout_s: float = 20.0):
        self._session = requests.Session()
        self._min_interval = min_interval_s
        self._timeout = timeout_s
        self._last_call = 0.0

    def _throttle(self) -> None:
        wait = self._min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    @retry(
        retry=retry_if_exception_type(TransientError),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    def _get(self, url: str, params: dict | None = None):
        self._throttle()
        try:
            resp = self._session.get(url, params=params, timeout=self._timeout)
        except requests.RequestException as exc:
            raise TransientError(str(exc)) from exc
        if resp.status_code == 429 or resp.status_code >= 500:
            raise TransientError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        if resp.status_code >= 400:
            raise ApiError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def get_candles(
        self,
        pair: str,
        interval: str,
        start_ms: int | None = None,
        end_ms: int | None = None,
        limit: int = 1000,
    ) -> list[dict]:
        """Return candles sorted ascending by time. API returns newest-first, max 1000."""
        params: dict = {"pair": pair, "interval": interval, "limit": limit}
        if start_ms is not None:
            params["startTime"] = int(start_ms)
        if end_ms is not None:
            params["endTime"] = int(end_ms)
        data = self._get(CANDLES_URL, params)
        if isinstance(data, dict):  # error payload with 200 status
            raise ApiError(str(data))
        return sorted(data, key=lambda c: c["time"])

    def get_orderbook(self, pair: str) -> dict:
        """Live order book as {"bids": [(price, qty), ...] best first, "asks": [...] best first}."""
        data = self._get(ORDERBOOK_URL, {"pair": pair})
        if not isinstance(data, dict) or "bids" not in data or "asks" not in data:
            raise ApiError(f"unexpected orderbook payload for {pair}: {str(data)[:200]}")
        bids = sorted(((float(p), float(q)) for p, q in data["bids"].items()), reverse=True)
        asks = sorted((float(p), float(q)) for p, q in data["asks"].items())
        return {"bids": bids, "asks": asks}

    def get_markets_details(self) -> list[dict]:
        data = self._get(MARKETS_URL)
        if not isinstance(data, list):
            raise ApiError(f"unexpected markets_details payload: {str(data)[:200]}")
        return data
