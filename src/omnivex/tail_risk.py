"""Historical tail-risk measures for validated portfolio return observations.

VaR and CVaR are descriptive sample statistics. They are not forecasts, loss limits,
or guarantees. Production use requires a sufficiently long, representative return
history and independent validation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Iterable


@dataclass(frozen=True)
class TailRiskReport:
    confidence_level: float
    observations: int
    value_at_risk: float
    conditional_value_at_risk: float
    worst_drawdown: float
    methodology: str


def _validated_returns(values: Iterable[float]) -> list[float]:
    try:
        returns = [float(value) for value in values]
    except (TypeError, ValueError) as exc:
        raise ValueError("returns must be numeric") from exc

    if len(returns) < 20:
        raise ValueError("at least 20 return observations are required")
    if any(not isfinite(value) or value <= -1.0 for value in returns):
        raise ValueError("returns must be finite and greater than -100%")
    return returns


def _linear_quantile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def _upper_tail_mean(sorted_losses: list[float], tail_mass: float) -> float:
    descending = sorted(sorted_losses, reverse=True)
    remaining = tail_mass
    weighted_sum = 0.0

    for loss in descending:
        weight = min(1.0, remaining)
        if weight <= 0:
            break
        weighted_sum += loss * weight
        remaining -= weight

    return weighted_sum / tail_mass


def calculate_tail_risk(
    portfolio_returns: Iterable[float],
    *,
    confidence_level: float = 0.95,
) -> TailRiskReport:
    """Calculate historical VaR, CVaR/expected shortfall, and max drawdown.

    VaR and CVaR are expressed as positive loss fractions where losses occur.
    A negative VaR is possible when the empirical confidence quantile is a gain.
    CVaR averages the worst (1-confidence_level) fraction of observations,
    including fractional observation weighting for small samples.
    """
    if not isfinite(confidence_level) or not 0.80 <= confidence_level <= 0.999:
        raise ValueError("confidence_level must be between 0.80 and 0.999")

    returns = _validated_returns(portfolio_returns)
    losses = sorted(-value for value in returns)
    tail_mass = len(losses) * (1.0 - confidence_level)

    value_at_risk = _linear_quantile(losses, confidence_level)
    conditional_value_at_risk = _upper_tail_mean(losses, tail_mass)

    equity = 1.0
    peak = 1.0
    worst_drawdown = 0.0
    for value in returns:
        equity *= 1.0 + value
        peak = max(peak, equity)
        worst_drawdown = max(worst_drawdown, 1.0 - equity / peak)

    return TailRiskReport(
        confidence_level=confidence_level,
        observations=len(returns),
        value_at_risk=value_at_risk,
        conditional_value_at_risk=conditional_value_at_risk,
        worst_drawdown=worst_drawdown,
        methodology="historical empirical quantile; fractional-weight expected shortfall",
    )


def tail_risk_dict(
    portfolio_returns: Iterable[float],
    *,
    confidence_level: float = 0.95,
) -> dict:
    """Return a JSON-friendly tail-risk report."""
    return asdict(
        calculate_tail_risk(
            portfolio_returns,
            confidence_level=confidence_level,
        )
    )
