"""Independent deterministic pre-allocation risk checks."""
from math import isfinite

from .models import Allocation, PortfolioSnapshot, RiskDecision, RiskLimits


def evaluate_allocation(
    allocation: Allocation,
    snapshot: PortfolioSnapshot,
    limits: RiskLimits,
    *,
    current_weights: dict[str, float] | None = None,
    optimizer_converged: bool = True,
) -> RiskDecision:
    """Evaluate an allocation without placing or authorizing a live trade."""
    violations: list[str] = []
    weights = allocation.weights
    max_position = max(weights.values(), default=0.0)
    drawdown = 1.0 - snapshot.net_asset_value / snapshot.peak_value

    if any(not isfinite(v) for v in weights.values()):
        violations.append("non_finite_weight")
    if max_position > limits.max_single_asset_weight:
        violations.append("single_asset_concentration")
    if drawdown >= limits.max_drawdown:
        violations.append("drawdown_limit")
    if allocation.cash_weight < limits.min_cash_weight:
        violations.append("minimum_cash_reserve")
    if not optimizer_converged:
        violations.append("optimizer_not_converged")

    if current_weights is None:
        previous = {symbol: value / snapshot.net_asset_value for symbol, value in snapshot.holdings.items()}
        previous["__cash__"] = snapshot.cash_value / snapshot.net_asset_value
    else:
        previous = dict(current_weights)

    proposed = dict(weights)
    proposed["__cash__"] = allocation.cash_weight
    symbols = set(previous) | set(proposed)
    turnover = 0.5 * sum(abs(proposed.get(s, 0.0) - previous.get(s, 0.0)) for s in symbols)
    if turnover > limits.max_portfolio_turnover:
        violations.append("turnover_limit")

    return RiskDecision(
        approved=not violations,
        violations=tuple(violations),
        observed_drawdown=drawdown,
        max_position_weight=max_position,
        requested_turnover=turnover,
    )


DEFAULT_LIMITS = RiskLimits(
    max_single_asset_weight=0.55,
    max_drawdown=0.20,
    min_cash_weight=0.05,
    max_portfolio_turnover=0.75,
)
