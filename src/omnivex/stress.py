"""Deterministic portfolio stress scenarios; descriptive shocks, not forecasts."""
from __future__ import annotations

from math import isfinite
from typing import Mapping

DEFAULT_SCENARIOS: dict[str, dict[str, float]] = {
    "broad_market_crash": {"__all__": -0.25},
    "severe_equity_selloff": {"__all__": -0.40},
    "rate_shock": {"__all__": -0.12, "BND": -0.08, "TLT": -0.20},
    "inflation_shock": {"__all__": -0.15, "GLD": 0.08, "TIP": 0.03},
    "liquidity_event": {"__all__": -0.30},
}


def run_stress_scenarios(
    weights: Mapping[str, float],
    *,
    cash_weight: float = 0.0,
    initial_nav: float = 100_000.0,
    scenarios: Mapping[str, Mapping[str, float]] | None = None,
) -> dict:
    """Apply one-period asset shocks to long-only weights and report NAV impact.

    A scenario's __all__ shock is the fallback for symbols without an explicit
    override. Cash is assumed unchanged. No price path, probability, or forecast
    is implied by these deterministic what-if calculations.
    """
    if not weights:
        raise ValueError("at least one asset weight is required")
    normalized = {str(k).strip().upper(): float(v) for k, v in weights.items()}
    if any(not k for k in normalized):
        raise ValueError("asset symbols cannot be empty")
    if len(normalized) != len(weights):
        raise ValueError("asset symbols must be unique after normalization")
    if any(not isfinite(v) or v < 0 or v > 1 for v in normalized.values()):
        raise ValueError("asset weights must be finite values between zero and one")
    if not isfinite(cash_weight) or not 0 <= cash_weight <= 1:
        raise ValueError("cash_weight must be between zero and one")
    if abs(sum(normalized.values()) + cash_weight - 1.0) > 1e-8:
        raise ValueError("asset weights plus cash_weight must sum to one")
    if not isfinite(initial_nav) or initial_nav <= 0:
        raise ValueError("initial_nav must be finite and positive")

    selected = scenarios if scenarios is not None else DEFAULT_SCENARIOS
    if not selected:
        raise ValueError("at least one scenario is required")

    results = []
    for name, raw_shocks in selected.items():
        scenario_name = str(name).strip()
        if not scenario_name or len(scenario_name) > 80:
            raise ValueError("scenario names must contain 1 to 80 characters")
        if not isinstance(raw_shocks, Mapping) or not raw_shocks:
            raise ValueError(f"scenario {scenario_name} must contain asset shocks")
        shocks = {str(k).strip().upper(): float(v) for k, v in raw_shocks.items()}
        if any(not k for k in shocks):
            raise ValueError("shock symbols cannot be empty")
        if any(not isfinite(v) or v <= -1.0 or v > 5.0 for v in shocks.values()):
            raise ValueError("shocks must be finite, greater than -100%, and at most +500%")
        unknown = set(shocks) - set(normalized) - {"__ALL__"}
        if scenarios is not None and unknown:
            raise ValueError(f"scenario {scenario_name} contains unknown symbols: {sorted(unknown)}")
        fallback = shocks.get("__ALL__", 0.0)
        contributions = {
            symbol: weight * shocks.get(symbol, fallback)
            for symbol, weight in normalized.items()
        }
        portfolio_return = sum(contributions.values())
        pnl = initial_nav * portfolio_return
        results.append({
            "scenario": scenario_name,
            "portfolio_return": portfolio_return,
            "loss_fraction": max(0.0, -portfolio_return),
            "pnl": pnl,
            "stressed_nav": initial_nav + pnl,
            "asset_contributions": contributions,
            "asset_shocks": {symbol: shocks.get(symbol, fallback) for symbol in normalized},
            "cash_assumption": "unchanged",
        })

    results.sort(key=lambda item: item["portfolio_return"])
    return {
        "initial_nav": initial_nav,
        "cash_weight": cash_weight,
        "asset_weights": normalized,
        "scenario_count": len(results),
        "scenarios": results,
        "worst_case": results[0],
        "methodology": "deterministic one-period weighted asset shocks; cash unchanged; no probabilities",
        "limitations": [
            "Scenarios are hypothetical and are not forecasts or maximum-loss estimates.",
            "Shocks are applied linearly to current weights without rebalancing or path effects.",
            "No leverage, derivatives, taxes, fees, liquidity haircuts, or market impact are modeled.",
            "Cash is assumed to retain its value during each scenario.",
        ],
        "execution": "disabled",
    }
