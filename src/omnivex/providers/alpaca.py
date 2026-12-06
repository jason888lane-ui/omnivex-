"""Authenticated Alpaca v2 historical US-equity market-data adapter.

Uses server-side API credentials used only for market-data requests. This adapter never calls trading or account endpoints.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any

import httpx


class ProviderNotConfiguredError(RuntimeError):
    """Required provider credentials are not configured."""


class MarketDataProviderError(RuntimeError):
    """The upstream provider rejected or failed a market-data request."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


_TIMEFRAMES = {
    "1Min": "1m",
    "5Min": "5m",
    "15Min": "15m",
    "30Min": "30m",
    "1Hour": "1h",
    "4Hour": "4h",
    "1Day": "1d",
    "1Week": "1w",
    "1Month": "1mo",
}
_ADJUSTMENTS = {
    "raw": "raw",
    "split": "split_adjusted",
    "dividend": "dividend_adjusted",
    "all": "split_and_dividend_adjusted",
}
_SYMBOL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$")


class AlpacaMarketDataClient:
    """Small synchronous client for Alpaca's historical single-symbol bars endpoint."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        *,
        feed: str = "iex",
        adjustment: str = "all",
        base_url: str = "https://data.alpaca.markets",
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ):
        if not api_key or not api_secret:
            raise ProviderNotConfiguredError("Alpaca market-data credentials are not configured")
        if feed not in {"iex", "sip", "boats", "otc"}:
            raise ValueError("unsupported Alpaca stock data feed")
        if adjustment not in _ADJUSTMENTS:
            raise ValueError("unsupported Alpaca adjustment basis")
        self.feed = feed
        self.adjustment = adjustment
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={
                "APCA-API-KEY-ID": api_key,
                "APCA-API-SECRET-KEY": api_secret,
                "Accept": "application/json",
            },
            timeout=timeout_seconds,
            transport=transport,
        )

    @classmethod
    def from_env(cls, *, adjustment: str | None = None) -> "AlpacaMarketDataClient":
        """Build a market-data client from server environment variables."""
        api_key = os.getenv("ALPACA_DATA_API_KEY", "")
        api_secret = os.getenv("ALPACA_DATA_API_SECRET", "")
        if not api_key or not api_secret:
            raise ProviderNotConfiguredError(
                "Set ALPACA_DATA_API_KEY and ALPACA_DATA_API_SECRET to enable Alpaca data"
            )
        return cls(
            api_key,
            api_secret,
            feed=os.getenv("ALPACA_DATA_FEED", "iex").lower(),
            adjustment=(adjustment or os.getenv("ALPACA_DATA_ADJUSTMENT", "raw")).lower(),
        )

    def close(self) -> None:
        self._client.close()

    def fetch_bars(
        self,
        symbol: str,
        *,
        timeframe: str,
        start: datetime,
        end: datetime,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Fetch up to limit bars, following provider pagination tokens."""
        if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol.strip()):
            raise ValueError("invalid US-equity symbol")
        if timeframe not in _TIMEFRAMES:
            raise ValueError("unsupported timeframe")
        if start.tzinfo is None or start.utcoffset() is None:
            raise ValueError("start must be timezone-aware")
        if end.tzinfo is None or end.utcoffset() is None:
            raise ValueError("end must be timezone-aware")
        if start >= end:
            raise ValueError("start must be earlier than end")
        if not isinstance(limit, int) or not 1 <= limit <= 10000:
            raise ValueError("limit must be between 1 and 10000")

        result: list[dict[str, Any]] = []
        page_token: str | None = None
        seen_tokens: set[str] = set()
        page_count = 0

        while len(result) < limit:
            page_count += 1
            if page_count > 100:
                raise MarketDataProviderError("Alpaca pagination exceeded the safety limit")
            params: dict[str, Any] = {
                "timeframe": timeframe,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "limit": min(limit - len(result), 10000),
                "adjustment": self.adjustment,
                "feed": self.feed,
                "sort": "asc",
            }
            if page_token:
                params["page_token"] = page_token

            try:
                response = self._client.get(
                    f"/v2/stocks/{symbol.strip().upper()}/bars",
                    params=params,
                )
            except httpx.HTTPError as exc:
                raise MarketDataProviderError("Alpaca market-data request failed") from exc

            if response.status_code in {401, 403, 429}:
                messages = {
                    401: "Alpaca rejected the configured market-data credentials",
                    403: "Alpaca denied access to the requested data feed",
                    429: "Alpaca market-data rate limit reached",
                }
                raise MarketDataProviderError(
                    messages[response.status_code],
                    status_code=response.status_code,
                )
            if not response.is_success:
                raise MarketDataProviderError(
                    "Alpaca returned an unsuccessful market-data response",
                    status_code=response.status_code,
                )

            try:
                payload = response.json()
                page = payload["bars"]
                if not isinstance(page, list):
                    raise TypeError("bars is not a list")
            except (ValueError, KeyError, TypeError) as exc:
                raise MarketDataProviderError("Alpaca returned an invalid bars payload") from exc

            for item in page:
                try:
                    timestamp = datetime.fromisoformat(
                        str(item["t"]).replace("Z", "+00:00")
                    )
                    result.append({
                        "symbol": symbol.strip().upper(),
                        "timestamp": timestamp,
                        "interval": _TIMEFRAMES[timeframe],
                        "currency": "USD",
                        "adjustment": _ADJUSTMENTS[self.adjustment],
                        "open": float(item["o"]),
                        "high": float(item["h"]),
                        "low": float(item["l"]),
                        "close": float(item["c"]),
                        "volume": float(item["v"]),
                    })
                except (KeyError, TypeError, ValueError) as exc:
                    raise MarketDataProviderError(
                        "Alpaca returned a malformed market bar"
                    ) from exc
                if len(result) >= limit:
                    break

            next_token = payload.get("next_page_token")
            if not next_token or len(result) >= limit:
                break
            if not isinstance(next_token, str):
                raise MarketDataProviderError("Alpaca returned an invalid pagination token")
            if next_token in seen_tokens:
                raise MarketDataProviderError("Alpaca pagination token repeated")
            seen_tokens.add(next_token)
            page_token = next_token

        return result
