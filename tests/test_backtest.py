import pytest

from omnivex.backtest import run_fixed_allocation_backtest


def test_backtest_compounds_returns_and_tracks_equity():
    result = run_fixed_allocation_backtest(
        {"AAA": [0.01] * 20},
        {"AAA": 1.0},
        cash_weight=0.0,
        initial_capital=1000,
        rebalance_every=25,
        transaction_cost_bps=0,
        slippage_bps=0,
    )

    assert result.ending_value == pytest.approx(1000 * 1.01**20)
    assert len(result.equity_curve) == 21
    assert result.total_transaction_costs == pytest.approx(0.0)


def test_backtest_charges_costs_when_rebalancing_drifted_weights():
    result = run_fixed_allocation_backtest(
        {"AAA": [0.05, -0.02] * 10, "BBB": [0.0] * 20},
        {"AAA": 0.5, "BBB": 0.4},
        cash_weight=0.1,
        rebalance_every=5,
        transaction_cost_bps=10,
        slippage_bps=5,
    )

    assert result.total_turnover > 0
    assert result.total_transaction_costs > 0
    assert result.turnover_by_period[5] > 0


def test_backtest_explicitly_labels_zero_cash_return_assumption():
    result = run_fixed_allocation_backtest(
        {"AAA": [0.01, 0.02]},
        {"AAA": 0.8},
        cash_weight=0.2,
    )

    assert result.cash_returns_assumption == "zero_return_assumed"


def test_backtest_rejects_misaligned_histories():
    with pytest.raises(ValueError, match="same number"):
        run_fixed_allocation_backtest(
            {"AAA": [0.01, 0.02], "BBB": [0.01]},
            {"AAA": 0.5, "BBB": 0.5},
        )


def test_backtest_rejects_weights_that_do_not_sum_to_one():
    with pytest.raises(ValueError, match="sum to one"):
        run_fixed_allocation_backtest(
            {"AAA": [0.01, 0.02]},
            {"AAA": 0.5},
            cash_weight=0.2,
        )


def test_backtest_rejects_invalid_return_values():
    with pytest.raises(ValueError, match="greater than -100%"):
        run_fixed_allocation_backtest(
            {"AAA": [0.01, -1.0]},
            {"AAA": 1.0},
        )
