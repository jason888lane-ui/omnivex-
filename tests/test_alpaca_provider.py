from datetime import datetime, timezone

import httpx
import pytest

from omnivex.providers.alpaca import (
    AlpacaMarketDataClient,
    MarketDataProviderError,
    ProviderNotConfiguredError,
)


START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 1, 5, tzinfo=timezone.utc)


def test_alpaca_adapter_maps_bars_and_uses_data_only_auth_headers():
    def handler(request):
        assert request.url.path == "/v2/stocks/SPY/bars"
        assert request.headers["APCA-API-KEY-ID"] == "test-key"
        assert request.headers["APCA-API-SECRET-KEY"] == "test-secret"
        assert request.url.params["feed"] == "iex"
        return httpx.Response(
            200,
            json={
                "bars": [{
                    "t": "2026-01-02T00:00:00Z",
                    "o": 100,
                    "h": 105,
                    "l": 99,
                    "c": 103,
                    "v": 1000,
                }],
                "next_page_token": None,
            },
        )

    client = AlpacaMarketDataClient(
        "test-key",
        "test-secret",
        transport=httpx.MockTransport(handler),
    )
    try:
        bars = client.fetch_bars(
            "SPY",
            timeframe="1Day",
            start=START,
            end=END,
        )
    finally:
        client.close()

    assert len(bars) == 1
    assert bars[0]["symbol"] == "SPY"
    assert bars[0]["interval"] == "1d"
    assert bars[0]["adjustment"] == "split_and_dividend_adjusted"
    assert bars[0]["close"] == 103


def test_alpaca_adapter_follows_pagination():
    calls = []

    def handler(request):
        calls.append(request.url.params.get("page_token"))
        if len(calls) == 1:
            return httpx.Response(
                200,
                json={
                    "bars": [{
                        "t": "2026-01-02T00:00:00Z",
                        "o": 100, "h": 101, "l": 99, "c": 100, "v": 10,
                    }],
                    "next_page_token": "page-2",
                },
            )
        return httpx.Response(
            200,
            json={
                "bars": [{
                    "t": "2026-01-03T00:00:00Z",
                    "o": 101, "h": 102, "l": 100, "c": 101, "v": 20,
                }],
                "next_page_token": None,
            },
        )

    client = AlpacaMarketDataClient(
        "test-key", "test-secret", transport=httpx.MockTransport(handler)
    )
    try:
        bars = client.fetch_bars(
            "SPY", timeframe="1Day", start=START, end=END, limit=2
        )
    finally:
        client.close()

    assert len(bars) == 2
    assert calls == [None, "page-2"]


def test_alpaca_adapter_rejects_provider_auth_failure():
    client = AlpacaMarketDataClient(
        "bad-key",
        "bad-secret",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(401, json={"message": "unauthorized"})
        ),
    )
    try:
        with pytest.raises(MarketDataProviderError, match="rejected"):
            client.fetch_bars("SPY", timeframe="1Day", start=START, end=END)
    finally:
        client.close()


def test_alpaca_adapter_requires_credentials():
    with pytest.raises(ProviderNotConfiguredError):
        AlpacaMarketDataClient("", "")


def test_alpaca_adapter_rejects_naive_dates():
    client = AlpacaMarketDataClient("key", "secret")
    try:
        with pytest.raises(ValueError, match="timezone-aware"):
            client.fetch_bars(
                "SPY",
                timeframe="1Day",
                start=datetime(2026, 1, 1),
                end=END,
            )
    finally:
        client.close()
