import pytest

from omnivex.stress import run_stress_scenarios


def test_default_scenarios_are_sorted_worst_first_and_report_nav():
    result = run_stress_scenarios({"SPY": 0.6, "BND": 0.3}, cash_weight=0.1, initial_nav=100_000)
    assert result["scenario_count"] == 5
    assert result["scenarios"][0]["portfolio_return"] <= result["scenarios"][-1]["portfolio_return"]
    assert result["worst_case"]["stressed_nav"] < 100_000
    assert result["execution"] == "disabled"


def test_custom_scenario_uses_all_fallback_and_symbol_override():
    result = run_stress_scenarios(
        {"SPY": 0.7, "GLD": 0.2}, cash_weight=0.1,
        scenarios={"custom": {"__all__": -0.2, "GLD": 0.1}},
    )
    scenario = result["scenarios"][0]
    assert scenario["portfolio_return"] == pytest.approx(-0.12)
    assert scenario["asset_shocks"] == {"SPY": -0.2, "GLD": 0.1}


@pytest.mark.parametrize("kwargs", [
    {"weights": {}},
    {"weights": {"SPY": 0.8}, "cash_weight": 0.1},
    {"weights": {"SPY": float("nan")}, "cash_weight": 0.0},
    {"weights": {"SPY": 1.0}, "cash_weight": 0.0, "initial_nav": 0},
    {"weights": {"SPY": 1.0}, "cash_weight": 0.0, "scenarios": {"bad": {"SPY": -1.0}}},
    {"weights": {"SPY": 1.0}, "cash_weight": 0.0, "scenarios": {"bad": {"QQQ": -0.2}}},
])
def test_invalid_stress_inputs_are_rejected(kwargs):
    with pytest.raises(ValueError):
        run_stress_scenarios(**kwargs)


def test_shocks_cannot_create_negative_nav_for_long_only_single_asset():
    result = run_stress_scenarios(
        {"SPY": 1.0}, scenarios={"total_loss": {"SPY": -0.999}}
    )
    assert result["worst_case"]["stressed_nav"] > 0
