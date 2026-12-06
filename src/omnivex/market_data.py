"""Provenance-aware validation for incoming market OHLCV batches.

This module validates data received from an external adapter. It does not fetch quotes,
certify a provider's license, or establish that prices are correct.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Mapping, Sequence


_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,19}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_ADJUSTMENT_BASES = {
    "raw",
    "split_adjusted",
    "dividend_adjusted",
    "total_return_adjusted",
    "split_and_dividend_adjusted",
}


def validate_market_batch(
    *,
    source_id: str,
    source_version: str,
    bars: Sequence[Mapping[str, Any]],
    now: datetime | None = None,
    max_age_seconds: int = 300,
) -> dict:
    """Validate OHLCV integrity, alignment, timestamps, and source provenance."""
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id is required")
    if not isinstance(source_version, str) or not source_version.strip():
        raise ValueError("source_version is required")
    if not bars:
        raise ValueError("at least one market bar is required")
    if len(bars) > 5000:
        raise ValueError("a batch may contain at most 5000 bars")
    if not isinstance(max_age_seconds, int) or max_age_seconds < 1:
        raise ValueError("max_age_seconds must be a positive integer")

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("validation time must be timezone-aware")

    normalized: list[dict] = []
    seen: set[tuple[str, datetime, str]] = set()
    intervals: set[str] = set()

    for index, bar in enumerate(bars):
        try:
            symbol = str(bar["symbol"]).strip().upper()
            timestamp = bar["timestamp"]
            currency = str(bar.get("currency", "USD")).strip().upper()
            interval = str(bar["interval"]).strip().lower()
            adjustment = str(bar["adjustment"]).strip().lower()
            open_price = float(bar["open"])
            high = float(bar["high"])
            low = float(bar["low"])
            close = float(bar["close"])
            volume = float(bar["volume"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"bar {index} is missing a valid required field") from exc

        if not _SYMBOL.fullmatch(symbol):
            raise ValueError(f"bar {index} has an invalid symbol")
        if not _CURRENCY.fullmatch(currency):
            raise ValueError(f"bar {index} has an invalid currency")
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError(f"bar {index} timestamp must be timezone-aware")
        if adjustment not in _ADJUSTMENT_BASES:
            raise ValueError(f"bar {index} has an unsupported adjustment basis")
        if interval not in {"1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo"}:
            raise ValueError(f"bar {index} has an unsupported interval")

        numbers = (open_price, high, low, close, volume)
        if not all(isfinite(value) for value in numbers):
            raise ValueError(f"bar {index} contains non-finite numeric values")
        if min(open_price, high, low, close) <= 0 or volume < 0:
            raise ValueError(f"bar {index} contains non-positive prices or negative volume")
        if high < max(open_price, low, close) or low > min(open_price, high, close):
            raise ValueError(f"bar {index} has an invalid OHLC range")

        key = (symbol, timestamp, interval)
        if key in seen:
            raise ValueError(f"duplicate bar for {symbol} at {timestamp.isoformat()}")
        seen.add(key)
        intervals.add(interval)

        normalized.append({
            "symbol": symbol,
            "timestamp": timestamp,
            "interval": interval,
            "currency": currency,
            "adjustment": adjustment,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })

    if len(intervals) != 1:
        raise ValueError("all bars in a batch must use the same interval")

    normalized.sort(key=lambda item: (item["symbol"], item["timestamp"]))
    timestamps = [item["timestamp"] for item in normalized]
    latest = max(timestamps)
    earliest = min(timestamps)
    age_seconds = (now.astimezone(timezone.utc) - latest.astimezone(timezone.utc)).total_seconds()
    if age_seconds < -60:
        raise ValueError("market data contains a future timestamp")

    return {
        "source_id": source_id.strip(),
        "source_version": source_version.strip(),
        "observations": len(normalized),
        "symbols": sorted({item["symbol"] for item in normalized}),
        "interval": next(iter(intervals)),
        "start": earliest.isoformat(),
        "end": latest.isoformat(),
        "age_seconds": max(age_seconds, 0.0),
        "stale": age_seconds > max_age_seconds,
        "adjustment_bases": sorted({item["adjustment"] for item in normalized}),
        "validated": True,
        "persisted": False,
        "provider_authenticated": False,
    }
