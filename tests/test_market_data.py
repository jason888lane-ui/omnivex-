from datetime import datetime, timedelta, timezone

import pytest

from omnivex.market_data import validate_market_batch


NOW = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)


def bar(**overrides):
    values = {
        "symbol": "SPY",
        "timestamp": NOW - timedelta(minutes=1),
        "interval": "1d",
        "currency": "USD",
        "adjustment": "split_adjusted",
        "open": 100,
        "high": 105,
        "low": 99,
        "close": 103,
        "volume": 1000,
    }
    values.update(overrides)
    return values


def test_market_batch_validates_provenance_and_ohlcv():
    report = validate_market_batch(
        source_id="licensed-feed",
        source_version="v1",
        bars=[bar()],
        now=NOW,
    )

    assert report["validated"] is True
    assert report["persisted"] is False
    assert report["provider_authenticated"] is False
    assert report["symbols"] == ["SPY"]
    assert report["stale"] is False


def test_market_batch_marks_stale_data():
    report = validate_market_batch(
        source_id="feed",
        source_version="v1",
        bars=[bar(timestamp=NOW - timedelta(hours=2))],
        now=NOW,
        max_age_seconds=300,
    )

    assert report["stale"] is True


def test_market_batch_rejects_duplicate_bars():
    with pytest.raises(ValueError, match="duplicate"):
        validate_market_batch(
            source_id="feed",
            source_version="v1",
            bars=[bar(), bar()],
            now=NOW,
        )


def test_market_batch_rejects_invalid_ohlc():
    with pytest.raises(ValueError, match="OHLC"):
        validate_market_batch(
            source_id="feed",
            source_version="v1",
            bars=[bar(high=90)],
            now=NOW,
        )


def test_market_batch_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        validate_market_batch(
            source_id="feed",
            source_version="v1",
            bars=[bar(timestamp=datetime(2026, 12, 6, 14, 0))],
            now=NOW,
        )


def test_market_batch_rejects_mixed_intervals():
    with pytest.raises(ValueError, match="same interval"):
        validate_market_batch(
            source_id="feed",
            source_version="v1",
            bars=[bar(), bar(symbol="QQQ", interval="1h")],
            now=NOW,
        )
