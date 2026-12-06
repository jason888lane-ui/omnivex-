import pytest

from omnivex.optimizer import optimize_mean_variance


def test_optimizer_respects_cash_and_asset_caps():
    result = optimize_mean_variance(
        {"AAA": 0.12, "BBB": 0.08, "CCC": 0.05},
        {
            "AAA": {"AAA": 0.04, "BBB": 0.01, "CCC": 0.005},
            "BBB": {"AAA": 0.01, "BBB": 0.03, "CCC": 0.004},
            "CCC": {"AAA": 0.005, "BBB": 0.004, "CCC": 0.02},
        },
        max_asset_weight=0.50,
        min_cash_weight=0.10,
    )

    assert sum(result.weights.values()) + result.cash_weight == pytest.approx(1.0)
    assert all(0 <= weight <= 0.50 + 1e-8 for weight in result.weights.values())
    assert result.cash_weight >= 0.10 - 1e-8
    assert result.volatility >= 0
    assert result.converged


def test_optimizer_prefers_cash_when_expected_returns_are_negative():
    result = optimize_mean_variance(
        {"AAA": -0.05, "BBB": -0.02},
        {
            "AAA": {"AAA": 0.04, "BBB": 0.01},
            "BBB": {"AAA": 0.01, "BBB": 0.03},
        },
    )

    assert result.cash_weight == pytest.approx(1.0)
    assert result.expected_return == pytest.approx(0.0)


def test_optimizer_rejects_asymmetric_covariance():
    with pytest.raises(ValueError, match="symmetric"):
        optimize_mean_variance(
            {"AAA": 0.1, "BBB": 0.08},
            {
                "AAA": {"AAA": 0.04, "BBB": 0.01},
                "BBB": {"AAA": 0.02, "BBB": 0.03},
            },
        )


def test_optimizer_rejects_non_psd_covariance():
    with pytest.raises(ValueError, match="positive semidefinite"):
        optimize_mean_variance(
            {"AAA": 0.1, "BBB": 0.08},
            {
                "AAA": {"AAA": 0.01, "BBB": 0.03},
                "BBB": {"AAA": 0.03, "BBB": 0.01},
            },
        )


def test_optimizer_rejects_incomplete_covariance():
    with pytest.raises(ValueError, match="complete numeric matrix"):
        optimize_mean_variance(
            {"AAA": 0.1, "BBB": 0.08},
            {"AAA": {"AAA": 0.04}, "BBB": {"BBB": 0.03}},
        )


def test_optimizer_rejects_extra_covariance_assets():
    with pytest.raises(ValueError, match="complete numeric matrix"):
        optimize_mean_variance(
            {"AAA": 0.1},
            {"AAA": {"AAA": 0.04, "BBB": 0.01}, "BBB": {"AAA": 0.01, "BBB": 0.03}},
        )
