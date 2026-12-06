import pytest

from omnivex.tail_risk import calculate_tail_risk


def test_tail_risk_reports_worst_tail_loss():
    returns = [0.001] * 19 + [-0.10]
    report = calculate_tail_risk(returns, confidence_level=0.95)

    assert report.observations == 20
    assert report.value_at_risk == pytest.approx(0.00405)
    assert report.conditional_value_at_risk == pytest.approx(0.10)
    assert report.worst_drawdown > 0


def test_tail_risk_handles_fractional_tail_mass():
    returns = [0.01] * 19 + [-0.10]
    report = calculate_tail_risk(returns, confidence_level=0.975)

    assert report.conditional_value_at_risk == pytest.approx(0.10)


def test_tail_risk_rejects_short_history():
    with pytest.raises(ValueError, match="20"):
        calculate_tail_risk([0.01, -0.02, 0.005])


def test_tail_risk_rejects_invalid_returns():
    with pytest.raises(ValueError, match="finite"):
        calculate_tail_risk([0.0] * 19 + [float("nan")])


def test_tail_risk_rejects_invalid_confidence():
    with pytest.raises(ValueError, match="confidence_level"):
        calculate_tail_risk([0.0] * 20, confidence_level=1.0)
