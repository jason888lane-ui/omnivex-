"""Deterministic portfolio analytics over caller-supplied historical prices.

This module never downloads, fabricates, or forecasts prices. Results are descriptive
statistics, not investment advice or guarantees of future performance.
"""
from __future__ import annotations

from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Mapping, Sequence

from .tail_risk import tail_risk_dict

TRADING_DAYS = 252


def _validate_series(prices: Mapping[str, Sequence[float]]) -> dict[str, list[float]]:
    if not prices:
        raise ValueError("at least one asset price series is required")

    normalized: dict[str, list[float]] = {}
    expected_length: int | None = None

    # Check alignment before minimum length so callers receive the most useful error.
    for symbol, values in prices.items():
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("asset symbols cannot be empty")
        try:
            series = [float(value) for value in values]
        except (TypeError, ValueError) as exc:
            raise ValueError("prices must be numeric") from exc

        normalized_symbol = symbol.strip().upper()
        if normalized_symbol in normalized:
            raise ValueError("asset symbols must be unique after normalization")
        if expected_length is None:
            expected_length = len(series)
        elif len(series) != expected_length:
            raise ValueError("all price series must have the same number of observations")
        normalized[normalized_symbol] = series

    if any(len(series) < 3 for series in normalized.values()):
        raise ValueError("each price series must contain at least three observations")
    if any(
        not isfinite(value) or value <= 0
        for series in normalized.values()
        for value in series
    ):
        raise ValueError("prices must be finite positive values")
    return normalized


def analyze_portfolio(
    prices: Mapping[str, Sequence[float]],
    weights: Mapping[str, float],
    *,
    cash_weight: float = 0.0,
    annual_risk_free_rate: float = 0.0,
) -> dict:
    """Calculate historical portfolio metrics from aligned price observations."""
    series = _validate_series(prices)
    normalized_weights = {symbol.strip().upper(): float(weight) for symbol, weight in weights.items()}
    if set(normalized_weights) != set(series):
        raise ValueError("weights must match the supplied price-series symbols")
    if any(not isfinite(w) or w < 0 or w > 1 for w in normalized_weights.values()):
        raise ValueError("asset weights must be finite values between zero and one")
    if not isfinite(cash_weight) or cash_weight < 0 or cash_weight > 1:
        raise ValueError("cash_weight must be between zero and one")
    if not isfinite(annual_risk_free_rate) or not -0.99 < annual_risk_free_rate <= 1.0:
        raise ValueError("annual_risk_free_rate must be greater than -0.99 and at most 1.0")
    if abs(sum(normalized_weights.values()) + cash_weight - 1.0) > 1e-8:
        raise ValueError("asset weights plus cash_weight must sum to one")

    symbols = list(series)
    asset_returns = {
        symbol: [
            series[symbol][i] / series[symbol][i - 1] - 1.0
            for i in range(1, len(series[symbol]))
        ]
        for symbol in symbols
    }
    periods = len(next(iter(asset_returns.values())))
    daily_rf = (1.0 + annual_risk_free_rate) ** (1.0 / TRADING_DAYS) - 1.0
    portfolio_returns = [
        sum(normalized_weights[s] * asset_returns[s][i] for s in symbols)
        + cash_weight * daily_rf
        for i in range(periods)
    ]
    if any(not isfinite(r) or r <= -1 for r in portfolio_returns):
        raise ValueError("portfolio returns must be finite and greater than -100%")

    growth = 1.0
    equity_curve = [growth]
    peak = growth
    max_drawdown = 0.0
    for daily_return in portfolio_returns:
        growth *= 1.0 + daily_return
        equity_curve.append(growth)
        peak = max(peak, growth)
        max_drawdown = max(max_drawdown, 1.0 - growth / peak)

    average_daily = mean(portfolio_returns)
    daily_volatility = stdev(portfolio_returns) if len(portfolio_returns) > 1 else 0.0
    if daily_volatility < 1e-12:
        daily_volatility = 0.0
    annualized_volatility = daily_volatility * sqrt(TRADING_DAYS)
    annualized_return = growth ** (TRADING_DAYS / periods) - 1.0
    sharpe = (
        (average_daily - daily_rf) / daily_volatility * sqrt(TRADING_DAYS)
        if daily_volatility > 0 else None
    )

    covariance: dict[str, dict[str, float]] = {}
    correlation: dict[str, dict[str, float | None]] = {}
    for left in symbols:
        covariance[left] = {}
        correlation[left] = {}
        for right in symbols:
            cov = sum(
                (a - mean(asset_returns[left])) * (b - mean(asset_returns[right]))
                for a, b in zip(asset_returns[left], asset_returns[right])
            ) / (periods - 1)
            covariance[left][right] = cov * TRADING_DAYS
            left_vol = stdev(asset_returns[left])
            right_vol = stdev(asset_returns[right])
            correlation[left][right] = (
                cov / (left_vol * right_vol) if left_vol and right_vol else None
            )

    # Tail metrics require at least 20 observations; shorter histories are
    # explicitly marked unavailable rather than presenting unstable estimates.
    tail_risk = (
        tail_risk_dict(portfolio_returns, confidence_level=0.95)
        if periods >= 20 else None
    )

    return {
        "observations": len(next(iter(series.values()))),
        "return_periods": periods,
        "annualized_return": annualized_return,
        "annualized_volatility": annualized_volatility,
        "sharpe_ratio": sharpe,
        "max_drawdown": max_drawdown,
        "cumulative_return": growth - 1.0,
        "equity_curve": equity_curve,
        "portfolio_returns": portfolio_returns,
        "weights": normalized_weights,
        "cash_weight": cash_weight,
        "annualized_covariance": covariance,
        "correlation": correlation,
        "historical_tail_risk_95": tail_risk,
        "methodology": "daily close-to-close returns; 252 trading days; sample covariance",
    }
