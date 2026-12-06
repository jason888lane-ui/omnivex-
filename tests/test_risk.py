import pytest
from pydantic import ValidationError

from omnivex.agents import aggressive_allocation, passive_allocation
from omnivex.models import Allocation, PortfolioSnapshot, RiskLimits
from omnivex.risk import DEFAULT_LIMITS, evaluate_allocation


def snapshot(nav=100_000.0, peak=100_000.0):
    cash = min(10_000.0, nav)
    return PortfolioSnapshot(
        portfolio_id="test-portfolio",
        net_asset_value=nav,
        peak_value=peak,
        cash_value=cash,
        holdings={"broad_equity": nav - cash},
    )


def test_strategy_weights_sum_to_one():
    for proposal in (aggressive_allocation(), passive_allocation()):
        assert sum(proposal.weights.values()) + proposal.cash_weight == pytest.approx(1.0)


def test_aggressive_and_passive_are_distinct():
    assert aggressive_allocation().weights != passive_allocation().weights


def test_default_profiles_pass_default_concentration_and_cash_checks():
    limits = RiskLimits(
        max_single_asset_weight=0.55,
        max_drawdown=0.20,
        min_cash_weight=0.05,
        max_portfolio_turnover=0.75,
    )
    assert evaluate_allocation(passive_allocation(), snapshot(), limits).approved
    assert evaluate_allocation(aggressive_allocation(), snapshot(), limits).approved


def test_drawdown_breach_rejected():
    result = evaluate_allocation(passive_allocation(), snapshot(nav=79_000, peak=100_000), DEFAULT_LIMITS)
    assert not result.approved
    assert "drawdown_limit" in result.violations


def test_concentration_breach_rejected():
    proposal = Allocation(
        strategy="passive",
        weights={"single_asset": 0.80},
        cash_weight=0.20,
        rationale="test",
    )
    result = evaluate_allocation(proposal, snapshot(), DEFAULT_LIMITS)
    assert "single_asset_concentration" in result.violations


def test_invalid_weight_total_rejected():
    with pytest.raises(ValidationError):
        Allocation(strategy="passive", weights={"equity": 0.8}, cash_weight=0.3, rationale="bad")


def test_invalid_portfolio_values_rejected():
    with pytest.raises(ValidationError):
        PortfolioSnapshot(
            portfolio_id="bad",
            net_asset_value=float("nan"),
            peak_value=100,
            cash_value=0,
        )


def test_optimizer_nonconvergence_blocks_sentinel_proposal():
    result = evaluate_allocation(
        passive_allocation(),
        snapshot(),
        DEFAULT_LIMITS,
        optimizer_converged=False,
    )
    assert not result.approved
    assert "optimizer_not_converged" in result.violations
