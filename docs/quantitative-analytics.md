# Quantitative Analytics and Portfolio Optimization

## Historical portfolio analytics

`omnivex.analytics.analyze_portfolio` computes descriptive statistics from aligned,
caller-supplied historical price series. It does not fetch prices, fabricate missing
observations, predict returns, or execute trades.

Metrics:
- Close-to-close asset and weighted portfolio returns.
- Cumulative and annualized return (252 trading days).
- Annualized sample volatility.
- Sharpe ratio using an explicitly supplied annual risk-free rate.
- Maximum peak-to-trough drawdown.
- Annualized sample covariance and pairwise correlation matrices.
- Portfolio equity curve and period returns for charting.
- Historical 95% value-at-risk (VaR) and conditional value-at-risk (CVaR /
  expected shortfall) when at least 20 portfolio return observations are supplied.

## Tail-risk methodology

`omnivex.tail_risk.calculate_tail_risk` calculates empirical loss quantiles from
portfolio returns. Losses are represented as negative returns. VaR is the linearly
interpolated empirical confidence quantile. CVaR averages the worst
`(1 - confidence_level)` fraction of observations, using fractional observation
weights so small samples do not silently round the tail size to zero or one full row.
The report also includes compounded peak-to-trough drawdown.

The software requires at least 20 return observations for this calculation. This is
only a minimum input guard. It is not a claim that 20 observations are sufficient for
reliable risk estimation. A production model needs a longer representative history,
tail-event coverage, out-of-sample validation, sensitivity analysis, and stress tests.
VaR and CVaR are historical sample statistics, not forecasts, guarantees, or
broker-enforced loss limits.

## Mean-variance optimizer

`omnivex.optimizer.optimize_mean_variance` maximizes

`expected_return' * weights - risk_aversion * weights' * covariance * weights`

subject to long-only weights, a maximum per-asset weight, and a minimum cash reserve.
The covariance matrix must be complete, symmetric, finite, and positive semidefinite.
The optimizer uses projected gradient ascent and reports convergence, objective value,
expected return, volatility, and resulting cash weight.

The optimizer does not estimate expected returns or covariance. These inputs must come
from independently validated data and models. Its output is a research allocation,
not an order or a promise of future performance. It is not yet benchmarked against a
production-grade solver or walk-forward test set.

Authenticated API route: `POST /v1/optimization/mean-variance`.

## Input contract

All asset series must contain the same number of at least three finite, positive prices.
Weights must match the supplied symbols, be non-negative, and sum to one with cash.
The API accepts prices only as caller-provided input; data provenance and timestamps
must be recorded by any future market-data adapter before these results are used.

## Limitations

These statistics are historical and sensitive to sampling frequency, missing data,
corporate actions, survivorship bias, and the quality of supplied prices. Annualization
assumes 252 trading days. The Sharpe ratio is undefined when portfolio volatility is
zero. Covariance is a sample estimate, not a forecast. No metric proves that a strategy
will make money or that an allocation is suitable for a particular investor.

## Next production gates

1. Add licensed, timestamped market-data adapters with source and adjustment metadata.
2. Add PostgreSQL integration tests with RLS enabled and a non-owner application role.
3. Add independent model validation, walk-forward evaluation, and out-of-sample reports.
4. Benchmark the optimizer against a trusted classical solver and stress its numerical edge cases.
5. Add operational monitoring, key rotation, rate limits, backups, and incident runbooks.
6. Keep broker execution disabled until explicit authorization, order idempotency,
   reconciliation, kill switches, and independent security review are complete.
