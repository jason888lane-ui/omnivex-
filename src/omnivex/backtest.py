"""Deterministic long-only historical backtesting with explicit trading frictions.

This engine consumes caller-supplied periodic total-return series. It does not fetch
market data, place orders, or represent simulated results as realized account returns.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Mapping, Sequence


@dataclass(frozen=True)
class BacktestResult:
    observations: int
    initial_capital: float
    ending_value: float
    cumulative_return: float
    annualized_return: float
    annualized_volatility: float
    sharpe_ratio: float | None
    max_drawdown: float
    total_turnover: float
    total_transaction_costs: float
    equity_curve: list[float]
    period_returns: list[float]
    turnover_by_period: list[float]
    transaction_costs_by_period: list[float]
    final_weights: dict[str, float]
    final_cash_weight: float
    cash_returns_assumption: str


def run_fixed_allocation_backtest(
    asset_returns: Mapping[str, Sequence[float]],
    target_weights: Mapping[str, float],
    *,
    cash_weight: float = 0.0,
    cash_returns: Sequence[float] | None = None,
    initial_capital: float = 100_000.0,
    rebalance_every: int = 20,
    transaction_cost_bps: float = 5.0,
    slippage_bps: float = 2.0,
    periods_per_year: int = 252,
) -> BacktestResult:
    """Backtest a fixed target allocation with drift and periodic rebalancing.

    Weights are rebalanced at the start of each period divisible by
    rebalance_every, excluding period zero. Turnover is half the L1 distance
    between pre-trade and target weights, including cash. Transaction costs and
    slippage are charged on one-way turnover. If cash_returns is omitted, cash is
    explicitly assumed to earn zero per period.
    """
    if not asset_returns:
        raise ValueError("at least one asset return series is required")

    symbols = list(asset_returns)
    normalized_symbols = [symbol.strip().upper() for symbol in symbols]
    if any(not symbol for symbol in normalized_symbols):
        raise ValueError("asset symbols cannot be empty")
    if len(set(normalized_symbols)) != len(normalized_symbols):
        raise ValueError("asset symbols must be unique after normalization")

    if set(target_weights) != set(symbols):
        raise ValueError("target weights must match the asset return symbols")

    try:
        series = {
            symbol: [float(value) for value in asset_returns[symbol]]
            for symbol in symbols
        }
        weights = {symbol: float(target_weights[symbol]) for symbol in symbols}
    except (TypeError, ValueError) as exc:
        raise ValueError("returns and weights must be numeric") from exc

    lengths = {len(values) for values in series.values()}
    if len(lengths) != 1:
        raise ValueError("all asset return series must have the same number of observations")
    observations = next(iter(lengths))
    if observations < 2:
        raise ValueError("at least two return observations are required")
    if observations > 5000:
        raise ValueError("at most 5000 return observations are supported")

    if any(
        not isfinite(value) or value <= -1.0
        for values in series.values()
        for value in values
    ):
        raise ValueError("asset returns must be finite and greater than -100%")
    if any(not isfinite(value) or value < 0 or value > 1 for value in weights.values()):
        raise ValueError("target weights must be finite values between zero and one")
    if not isfinite(cash_weight) or not 0 <= cash_weight <= 1:
        raise ValueError("cash_weight must be between zero and one")
    if abs(sum(weights.values()) + cash_weight - 1.0) > 1e-8:
        raise ValueError("asset weights plus cash_weight must sum to one")

    if cash_returns is None:
        cash_series = [0.0] * observations
        cash_assumption = "zero_return_assumed"
    else:
        try:
            cash_series = [float(value) for value in cash_returns]
        except (TypeError, ValueError) as exc:
            raise ValueError("cash returns must be numeric") from exc
        if len(cash_series) != observations:
            raise ValueError("cash returns must align with asset return observations")
        if any(not isfinite(value) or value <= -1.0 for value in cash_series):
            raise ValueError("cash returns must be finite and greater than -100%")
        cash_assumption = "caller_supplied"

    if not isfinite(initial_capital) or initial_capital <= 0:
        raise ValueError("initial_capital must be finite and positive")
    if not isinstance(rebalance_every, int) or rebalance_every < 1:
        raise ValueError("rebalance_every must be a positive integer")
    if not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")
    if (
        not isfinite(transaction_cost_bps)
        or not isfinite(slippage_bps)
        or transaction_cost_bps < 0
        or slippage_bps < 0
        or transaction_cost_bps + slippage_bps >= 10_000
    ):
        raise ValueError("transaction costs and slippage must be non-negative and below 10000 bps combined")

    friction_rate = (transaction_cost_bps + slippage_bps) / 10_000.0
    current_weights = dict(weights)
    current_cash_weight = float(cash_weight)
    equity = float(initial_capital)
    equity_curve = [equity]
    period_returns: list[float] = []
    turnover_by_period: list[float] = []
    costs_by_period: list[float] = []
    total_turnover = 0.0
    total_costs = 0.0
    peak = equity
    max_drawdown = 0.0

    for index in range(observations):
        turnover = 0.0
        cost = 0.0

        if index > 0 and index % rebalance_every == 0:
            turnover = 0.5 * (
                sum(abs(weights[symbol] - current_weights[symbol]) for symbol in symbols)
                + abs(cash_weight - current_cash_weight)
            )
            cost = equity * turnover * friction_rate
            equity -= cost
            current_weights = dict(weights)
            current_cash_weight = float(cash_weight)

        gross_return = (
            sum(current_weights[symbol] * series[symbol][index] for symbol in symbols)
            + current_cash_weight * cash_series[index]
        )
        previous_equity = equity + cost
        equity *= 1.0 + gross_return
        effective_return = equity / previous_equity - 1.0
        period_returns.append(effective_return)

        total_turnover += turnover
        total_costs += cost
        turnover_by_period.append(turnover)
        costs_by_period.append(cost)

        asset_growth = {
            symbol: current_weights[symbol] * (1.0 + series[symbol][index])
            for symbol in symbols
        }
        cash_growth = current_cash_weight * (1.0 + cash_series[index])
        total_growth = sum(asset_growth.values()) + cash_growth
        if total_growth <= 0 or not isfinite(total_growth):
            raise ValueError("portfolio value became invalid during backtest")

        current_weights = {
            symbol: value / total_growth for symbol, value in asset_growth.items()
        }
        current_cash_weight = cash_growth / total_growth

        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, 1.0 - equity / peak)
        equity_curve.append(equity)

    annualized_volatility = (
        stdev(period_returns) * sqrt(periods_per_year)
        if len(period_returns) > 1 else 0.0
    )
    if annualized_volatility < 1e-12:
        annualized_volatility = 0.0

    average_cash_return = mean(cash_series)
    period_volatility = stdev(period_returns) if len(period_returns) > 1 else 0.0
    sharpe = (
        (mean(period_returns) - average_cash_return)
        / period_volatility
        * sqrt(periods_per_year)
        if period_volatility > 1e-12 else None
    )
    growth_multiple = equity / initial_capital
    annualized_return = growth_multiple ** (periods_per_year / observations) - 1.0

    return BacktestResult(
        observations=observations,
        initial_capital=float(initial_capital),
        ending_value=float(equity),
        cumulative_return=float(growth_multiple - 1.0),
        annualized_return=float(annualized_return),
        annualized_volatility=float(annualized_volatility),
        sharpe_ratio=float(sharpe) if sharpe is not None else None,
        max_drawdown=float(max_drawdown),
        total_turnover=float(total_turnover),
        total_transaction_costs=float(total_costs),
        equity_curve=equity_curve,
        period_returns=period_returns,
        turnover_by_period=turnover_by_period,
        transaction_costs_by_period=costs_by_period,
        final_weights=current_weights,
        final_cash_weight=float(current_cash_weight),
        cash_returns_assumption=cash_assumption,
    )


def backtest_result_dict(result: BacktestResult) -> dict:
    """Return a JSON-friendly backtest result."""
    return asdict(result)
