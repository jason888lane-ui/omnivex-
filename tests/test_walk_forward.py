from statistics import mean

import pytest

from omnivex.walk_forward import run_walk_forward_forecast


def prices_from_returns(returns):
    prices = [100.0]
    for daily_return in returns:
        prices.append(prices[-1] * (1.0 + daily_return))
    return prices


def test_historical_mean_walk_forward_uses_only_prior_returns():
    returns = [0.001 * value for value in range(1, 21)] + [0.30, 0.40, 0.50, 0.60, 0.70]
    result = run_walk_forward_forecast(
        {"AAA": prices_from_returns(returns)},
        method="historical_mean",
        training_window=20,
        test_window=5,
    )

    forecasts = result["assets"]["AAA"]["forecasts"]
    assert forecasts[0]["forecast_return"] == pytest.approx(mean(returns[:20]))
    assert forecasts[1]["forecast_return"] == pytest.approx(mean(returns[1:21]))
    assert forecasts[0]["realized_return"] == pytest.approx(returns[20])
    assert result["aggregate"]["asset_observations"] == 5


def test_ewma_weights_recent_training_observations_more_heavily():
    returns = [0.001] * 19 + [0.10] + [0.02] * 5
    result = run_walk_forward_forecast(
        {"AAA": prices_from_returns(returns)},
        method="ewma",
        training_window=20,
        test_window=5,
        ewma_decay=0.94,
    )

    forecast = result["assets"]["AAA"]["forecasts"][0]["forecast_return"]
    assert forecast > mean(returns[:20])
    assert result["ewma_decay"] == pytest.approx(0.94)


def test_walk_forward_reports_zero_return_benchmark_and_skill():
    returns = [0.001] * 20 + [0.001] * 5
    result = run_walk_forward_forecast(
        {"AAA": prices_from_returns(returns)},
        training_window=20,
        test_window=5,
    )

    asset = result["assets"]["AAA"]
    assert asset["mean_absolute_error"] == pytest.approx(0.0, abs=1e-12)
    assert asset["directional_accuracy"] == pytest.approx(1.0)
    assert asset["mae_skill_vs_zero_baseline"] == pytest.approx(1.0)


def test_walk_forward_rejects_insufficient_history():
    with pytest.raises(ValueError, match="needs at least"):
        run_walk_forward_forecast(
            {"AAA": [100.0] * 25},
            training_window=20,
            test_window=5,
        )


def test_walk_forward_rejects_misaligned_and_invalid_prices():
    with pytest.raises(ValueError, match="same number"):
        run_walk_forward_forecast(
            {"AAA": [100.0] * 26, "BBB": [100.0] * 25},
            training_window=20,
            test_window=5,
        )
    with pytest.raises(ValueError, match="positive"):
        run_walk_forward_forecast(
            {"AAA": [100.0, 99.0, 0.0] + [100.0] * 23},
            training_window=20,
            test_window=5,
        )
