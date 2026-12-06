import numpy as np
import pytest

from omnivex.agents import build_historical_recommendation


def make_prices():
    rng = np.random.default_rng(73)
    first = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, 300)))
    second = 80 * np.exp(np.cumsum(rng.normal(0.0003, 0.008, 300)))
    return {
        "SPY": first.tolist(),
        "QQQ": second.tolist(),
    }


def test_aggressive_and_passive_agents_apply_distinct_constraints():
    prices = make_prices()
    current_weights = {"SPY": 0.4, "QQQ": 0.4}

    aggressive = build_historical_recommendation(
        prices,
        current_weights,
        cash_weight=0.2,
        strategy="aggressive",
    )
    passive = build_historical_recommendation(
        prices,
        current_weights,
        cash_weight=0.2,
        strategy="passive",
    )

    assert aggressive["strategy"] == "aggressive"
    assert passive["strategy"] == "passive"
    assert max(aggressive["recommended_weights"].values()) <= 0.55 + 1e-8
    assert max(passive["recommended_weights"].values()) <= 0.35 + 1e-8
    assert aggressive["recommended_cash_weight"] >= 0.05 - 1e-8
    assert passive["recommended_cash_weight"] >= 0.10 - 1e-8
    assert sum(aggressive["recommended_weights"].values()) + aggressive["recommended_cash_weight"] == pytest.approx(1)
    assert sum(passive["recommended_weights"].values()) + passive["recommended_cash_weight"] == pytest.approx(1)
    assert aggressive["execution"] == "disabled"
    assert passive["research_only"] is True


def test_agent_requires_at_least_252_aligned_prices():
    prices = {"SPY": [100 + i for i in range(251)]}

    with pytest.raises(ValueError, match="252 aligned daily prices"):
        build_historical_recommendation(
            prices,
            {"SPY": 0.8},
            cash_weight=0.2,
            strategy="passive",
        )


def test_agent_rejects_unknown_strategy():
    prices = {"SPY": [100 + i for i in range(252)]}

    with pytest.raises(ValueError, match="aggressive or passive"):
        build_historical_recommendation(
            prices,
            {"SPY": 0.8},
            cash_weight=0.2,
            strategy="unrestricted",
        )
