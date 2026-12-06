"""Strategy proposal layer. Agents propose allocations; they never execute orders."""
from dataclasses import dataclass
from statistics import mean
from typing import Mapping, Sequence

from .analytics import analyze_portfolio
from .models import Allocation
from .optimizer import optimize_mean_variance, optimization_result_dict


def aggressive_allocation() -> Allocation:
    """A growth-oriented research profile with explicit cash reserve."""
    return Allocation(
        strategy="aggressive",
        weights={"broad_equity": 0.45, "growth_equity": 0.25, "bitcoin": 0.10},
        cash_weight=0.20,
        rationale="Growth-oriented research profile; elevated volatility is possible.",
    )


def passive_allocation() -> Allocation:
    """A diversified, lower-turnover research profile."""
    return Allocation(
        strategy="passive",
        weights={"broad_equity": 0.50, "broad_bonds": 0.30, "international_equity": 0.10},
        cash_weight=0.10,
        rationale="Diversified long-horizon research profile; not a return guarantee.",
    )


@dataclass(frozen=True)
class AgentProfile:
    """Research-only constraints for one independent strategy agent."""

    name: str
    risk_aversion: float
    max_asset_weight: float
    min_cash_weight: float


AGENT_PROFILES = {
    "aggressive": AgentProfile(
        name="aggressive",
        risk_aversion=1.0,
        max_asset_weight=0.55,
        min_cash_weight=0.05,
    ),
    "passive": AgentProfile(
        name="passive",
        risk_aversion=4.0,
        max_asset_weight=0.35,
        min_cash_weight=0.10,
    ),
}


def build_historical_recommendation(
    prices: Mapping[str, Sequence[float]],
    current_weights: Mapping[str, float],
    *,
    cash_weight: float,
    strategy: str,
    annual_risk_free_rate: float = 0.0,
) -> dict:
    """Generate a research allocation from historical returns, never a live order."""
    profile = AGENT_PROFILES.get(strategy)
    if profile is None:
        raise ValueError("strategy must be aggressive or passive")

    if not prices:
        raise ValueError("portfolio has no priced positions")
    if any(len(values) < 252 for values in prices.values()):
        raise ValueError("at least 252 aligned daily prices are required")

    current_analysis = analyze_portfolio(
        prices,
        current_weights,
        cash_weight=cash_weight,
        annual_risk_free_rate=annual_risk_free_rate,
    )

    symbols = list(prices)
    expected_returns: dict[str, float] = {}
    for symbol in symbols:
        series = [float(value) for value in prices[symbol]]
        daily_returns = [
            series[index] / series[index - 1] - 1.0
            for index in range(1, len(series))
        ]
        expected_returns[symbol] = mean(daily_returns) * 252

    optimized = optimize_mean_variance(
        expected_returns,
        current_analysis["annualized_covariance"],
        risk_aversion=profile.risk_aversion,
        max_asset_weight=profile.max_asset_weight,
        min_cash_weight=profile.min_cash_weight,
        annual_risk_free_rate=annual_risk_free_rate,
    )

    return {
        "strategy": profile.name,
        "history_observations": current_analysis["observations"],
        "return_periods": current_analysis["return_periods"],
        "current_weights": dict(current_weights),
        "current_cash_weight": cash_weight,
        "current_historical_metrics": {
            "annualized_return": current_analysis["annualized_return"],
            "annualized_volatility": current_analysis["annualized_volatility"],
            "sharpe_ratio": current_analysis["sharpe_ratio"],
            "max_drawdown": current_analysis["max_drawdown"],
            "historical_tail_risk_95": current_analysis["historical_tail_risk_95"],
        },
        "historical_expected_returns": expected_returns,
        "recommended_weights": optimized.weights,
        "recommended_cash_weight": optimized.cash_weight,
        "optimization": optimization_result_dict(optimized),
        "constraints": {
            "risk_aversion": profile.risk_aversion,
            "max_asset_weight": profile.max_asset_weight,
            "min_cash_weight": profile.min_cash_weight,
            "long_only": True,
            "leverage": False,
        },
        "methodology": (
            "annualized arithmetic mean of aligned daily simple returns; "
            "252 trading days; sample covariance; long-only mean-variance optimization"
        ),
        "execution": "disabled",
        "research_only": True,
    }

