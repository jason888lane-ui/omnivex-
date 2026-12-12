"""Leakage-safe rolling one-step-ahead forecast evaluation.

Forecasts are deliberately simple baselines (rolling historical mean or EWMA).
This module evaluates them out of sample; it does not claim predictive certainty.
"""
from __future__ import annotations

from math import isfinite, sqrt
from statistics import mean
from typing import Literal, Mapping, Sequence

from .analytics import _validate_series


ForecastMethod = Literal["historical_mean", "ewma"]


def _ewma(values: Sequence[float], decay: float) -> float:
    """Return an exponentially weighted mean with the newest value weighted most."""
    weights = [decay ** (len(values) - index - 1) for index in range(len(values))]
    weight_total = sum(weights)
    return sum(value * weight for value, weight in zip(values, weights)) / weight_total


def run_walk_forward_forecast(
    prices: Mapping[str, Sequence[float]],
    *,
    method: ForecastMethod = "historical_mean",
    training_window: int = 252,
    test_window: int = 21,
    ewma_decay: float = 0.94,
) -> dict:
    """Evaluate rolling one-step forecasts using only observations available then.

    The final test_window returns form the out-of-sample evaluation segment.
    Each prediction is made before its corresponding realized return is included
    in a later training window. The zero-return forecast is reported as a naive
    benchmark, not as a tradable strategy.
    """
    if method not in {"historical_mean", "ewma"}:
        raise ValueError("method must be historical_mean or ewma")
    if not isinstance(training_window, int) or not 20 <= training_window <= 1000:
        raise ValueError("training_window must be an integer between 20 and 1000")
    if not isinstance(test_window, int) or not 5 <= test_window <= 252:
        raise ValueError("test_window must be an integer between 5 and 252")
    if not isfinite(ewma_decay) or not 0.5 < ewma_decay < 1.0:
        raise ValueError("ewma_decay must be greater than 0.5 and less than 1.0")

    series = _validate_series(prices)
    results: dict[str, dict] = {}
    pooled_errors: list[float] = []
    pooled_squared_errors: list[float] = []
    pooled_baseline_errors: list[float] = []
    pooled_direction_hits: list[float] = []

    for symbol, closes in series.items():
        returns = [
            closes[index] / closes[index - 1] - 1.0
            for index in range(1, len(closes))
        ]
        if len(returns) < training_window + test_window:
            raise ValueError(
                f"{symbol} needs at least {training_window + test_window + 1} price observations "
                "for the requested training and test windows"
            )

        test_start = len(returns) - test_window
        forecasts: list[dict[str, float | int]] = []
        errors: list[float] = []
        squared_errors: list[float] = []
        baseline_errors: list[float] = []
        direction_hits: list[float] = []

        for return_index in range(test_start, len(returns)):
            training = returns[return_index - training_window:return_index]
            forecast = (
                mean(training)
                if method == "historical_mean"
                else _ewma(training, ewma_decay)
            )
            realized = returns[return_index]
            error = forecast - realized
            errors.append(abs(error))
            squared_errors.append(error * error)
            baseline_errors.append(abs(realized))
            direction_hits.append(
                1.0 if (forecast >= 0) == (realized >= 0) else 0.0
            )
            forecasts.append({
                "step": len(forecasts) + 1,
                "forecast_return": forecast,
                "realized_return": realized,
            })

        baseline_mae = mean(baseline_errors)
        mae = mean(errors)
        results[symbol] = {
            "observations": len(forecasts),
            "mean_absolute_error": mae,
            "root_mean_squared_error": sqrt(mean(squared_errors)),
            "mean_forecast_error": mean(
                forecast["forecast_return"] - forecast["realized_return"]
                for forecast in forecasts
            ),
            "directional_accuracy": mean(direction_hits),
            "zero_return_baseline_mae": baseline_mae,
            "mae_skill_vs_zero_baseline": (
                1.0 - mae / baseline_mae if baseline_mae > 0 else None
            ),
            "forecasts": forecasts,
        }
        pooled_errors.extend(errors)
        pooled_squared_errors.extend(squared_errors)
        pooled_baseline_errors.extend(baseline_errors)
        pooled_direction_hits.extend(direction_hits)

    pooled_baseline_mae = mean(pooled_baseline_errors)
    pooled_mae = mean(pooled_errors)
    return {
        "method": method,
        "training_window": training_window,
        "test_window": test_window,
        "ewma_decay": ewma_decay if method == "ewma" else None,
        "assets": results,
        "aggregate": {
            "asset_observations": len(pooled_errors),
            "mean_absolute_error": pooled_mae,
            "root_mean_squared_error": sqrt(mean(pooled_squared_errors)),
            "directional_accuracy": mean(pooled_direction_hits),
            "zero_return_baseline_mae": pooled_baseline_mae,
            "mae_skill_vs_zero_baseline": (
                1.0 - pooled_mae / pooled_baseline_mae
                if pooled_baseline_mae > 0 else None
            ),
        },
        "methodology": (
            "rolling one-step-ahead out-of-sample evaluation; each forecast uses "
            "only the immediately preceding training window; zero-return benchmark; "
            "no test-window fitting or parameter tuning"
        ),
        "limitations": (
            "research diagnostic only; does not model trading costs, execution, "
            "market impact, regime changes, or portfolio constraints"
        ),
    }
