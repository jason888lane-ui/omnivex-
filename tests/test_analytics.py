import pytest

from omnivex.analytics import analyze_portfolio


def test_analytics_calculates_consistent_return_metrics():
    result = analyze_portfolio(
        {"AAA": [100, 101, 102.01, 103.0301]},
        {"AAA": 1.0},
    )
    assert result["observations"] == 4
    assert result["return_periods"] == 3
    assert result["cumulative_return"] == pytest.approx(0.030301)
    assert result["max_drawdown"] == pytest.approx(0.0)
    assert result["annualized_volatility"] == pytest.approx(0.0, abs=1e-10)
    assert result["sharpe_ratio"] is None
    assert result["historical_tail_risk_95"] is None


def test_analytics_enforces_weight_sum():
    with pytest.raises(ValueError, match="sum to one"):
        analyze_portfolio({"AAA": [10, 11, 12]}, {"AAA": 0.8}, cash_weight=0.1)


def test_analytics_rejects_misaligned_price_series():
    with pytest.raises(ValueError, match="same number"):
        analyze_portfolio(
            {"AAA": [10, 11, 12], "BBB": [10, 11]},
            {"AAA": 0.5, "BBB": 0.5},
        )


def test_analytics_rejects_non_positive_prices():
    with pytest.raises(ValueError, match="positive"):
        analyze_portfolio({"AAA": [10, 0, 12]}, {"AAA": 1.0})


def test_analytics_computes_portfolio_drawdown():
    result = analyze_portfolio(
        {"AAA": [100, 120, 90, 110]},
        {"AAA": 1.0},
    )
    assert result["max_drawdown"] == pytest.approx(0.25)


def test_analytics_supports_cash_and_risk_free_rate():
    result = analyze_portfolio(
        {"AAA": [100, 101, 102]},
        {"AAA": 0.6},
        cash_weight=0.4,
        annual_risk_free_rate=0.04,
    )
    assert result["cash_weight"] == pytest.approx(0.4)
    assert len(result["portfolio_returns"]) == 2


def test_analytics_includes_tail_risk_after_minimum_history():
    prices = [100.0]
    for daily_return in [0.001] * 19 + [-0.10]:
        prices.append(prices[-1] * (1 + daily_return))

    result = analyze_portfolio({"AAA": prices}, {"AAA": 1.0})

    assert result["historical_tail_risk_95"]["observations"] == 20
    assert result["historical_tail_risk_95"]["conditional_value_at_risk"] == pytest.approx(0.10)
