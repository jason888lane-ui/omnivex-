# Quantitative Analytics, Optimization, Market Data, and Backtesting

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

## Walk-forward forecast evaluation

`omnivex.walk_forward.run_walk_forward_forecast` evaluates simple one-step-ahead
forecast baselines using a rolling, strictly historical training window. The
authenticated API route is `POST /v1/forecast/walk-forward`.

Supported methods:

- `historical_mean`: arithmetic mean of the immediately preceding training window.
- `ewma`: exponentially weighted mean, with the newest training observations
  receiving the greatest weight.

The final configured test window is held out for sequential evaluation. Before
each forecast, the model sees only the preceding training window; after the
realized return is observed, it may enter the next rolling window. No values from
the test window are used to fit or tune the initial forecast.

The response reports per-asset and equally pooled diagnostics:

- Mean absolute error (MAE) and root mean squared error (RMSE).
- Mean forecast error (signed bias).
- Directional accuracy.
- MAE and skill relative to a zero-return forecast benchmark.
- Each one-step forecast paired with its realized return.

Training windows range from 20 to 1,000 returns and test windows from 5 to 252
returns. The default is 252 training observations and 21 out-of-sample
observations. All input price series must be aligned, finite, and positive.

This is a baseline evaluation harness, not an assertion that the historical mean
or EWMA is predictive. It does not account for trading costs, market impact,
execution, regime shifts, portfolio construction, or parameter-selection bias
outside the fixed methods. The zero-return benchmark is a diagnostic, not a
cash yield or investment strategy. A positive skill score is not evidence of
future profitability. Further work requires longer rolling-origin tests,
multiple market regimes, pre-registered model selection, benchmark comparisons,
and stress testing.

A portfolio-specific route, `POST /v1/portfolios/{portfolio_id}/forecast/walk-forward`,
uses the tenant's stored split-and-dividend-adjusted daily price history. It requires
at least the requested training and test window plus one initial price observation,
and all portfolio symbols must share a consistent data source. This lets an
authenticated portfolio owner run the diagnostic without copying price arrays
into the request.

## Market-data validation, persistence, and Alpaca adapter

`omnivex.market_data.validate_market_batch` validates OHLCV bars, timestamps,
adjustment basis, source identifiers, duplicate bars, intervals, and data age.

- `POST /v1/market-data/validate` validates a batch without storing it.
- `POST /v1/market-data/ingest` validates and persists a supplied batch under the
  verified tenant, and appends an audit event in the same transaction.
- `GET /v1/market-data/{symbol}` retrieves stored observations for the verified tenant.
- `POST /v1/market-data/providers/alpaca/{symbol}/sync` fetches historical US-equity bars
  from Alpaca, validates them, and persists them under the authenticated tenant.

The Alpaca adapter uses the v2 single-symbol historical bars endpoint, API key headers,
pagination tokens, timeframe, date range, adjustment basis, and selected feed. It defaults
to IEX and raw prices, and supports raw, split, dividend, and all adjustment options.
Portfolio valuation deliberately reads raw daily bars only; adjusted historical prices
are not treated as current tradable marks. The console syncs both raw bars and `all`
adjusted bars. Historical agent recommendations use the split-and-dividend-adjusted
series to avoid split discontinuities in return calculations.
Configure `ALPACA_DATA_API_KEY`, `ALPACA_DATA_API_SECRET`, `ALPACA_DATA_FEED`, and
`ALPACA_DATA_ADJUSTMENT` in the server environment. The example defaults to IEX.
SIP and other feeds may require additional provider entitlements. Do not put keys in
source control or browser code.

The provider adapter is data-only. It does not access account balances, submit orders,
or enable trading. Operators remain responsible for provider terms, data licensing,
rate limits, and ensuring the selected feed and adjustment basis suit the intended use.

The database rejects duplicate source observations rather than overwriting historical
bars. The PostgreSQL migration is `migrations/0002_market_data_bars.sql`; apply it
after the tenant schema exists, then apply the row-level security baseline in
`migrations/postgresql_rls.sql`. Use a dedicated non-owner application role without
BYPASSRLS and verify policies in PostgreSQL integration tests.

## Historical backtesting

`omnivex.backtest.run_fixed_allocation_backtest` consumes aligned caller-supplied
periodic total-return series. It models portfolio weight drift between rebalances and
rebalances at the beginning of each configured interval. One-way turnover is one half
of the L1 distance between current and target weights, including cash. Transaction
costs and slippage are charged against turnover. Cash returns may be supplied; if
omitted, cash is explicitly assumed to earn zero per period.

The result includes ending value, cumulative and annualized return, annualized
volatility, Sharpe ratio relative to the supplied cash-return series, maximum
drawdown, turnover, estimated transaction costs, and the equity curve.

Authenticated API route: `POST /v1/backtests/fixed-allocation`.

## Aggressive and passive research agents

`GET /v1/portfolios/{portfolio_id}/recommendations/{strategy}` creates a research-only
allocation from at least 252 aligned adjusted daily prices stored for the tenant's
portfolio. All symbols must use one market-data source. The agents use annualized
arithmetic mean daily returns and sample covariance in the long-only mean-variance
optimizer. The aggressive profile uses risk aversion 1.0, a 55% per-asset cap, and a
5% minimum cash reserve. The passive profile uses risk aversion 4.0, a 35% per-asset
cap, and a 10% minimum cash reserve. Each generated recommendation records a portfolio high-water-mark snapshot, passes through
SENTINEL concentration/cash/drawdown/turnover checks, and appends an audit event with the
risk result. Audit snapshots can be summarized with a SHA-256 Merkle root and individual
events can be checked with inclusion proofs. The high-water mark is sampled when recommendations are generated; this is
not a continuous intraday drawdown monitor. These are historical research allocations,
not forecasts, personalized suitability determinations, or orders.

This is a research backtest, not an execution simulator or statement of realized
customer performance. It does not currently model taxes, borrow costs, market impact,
partial fills, order queue priority, dividends unless embedded in supplied total
returns, corporate-action processing, survivorship bias, or liquidity constraints.
It must be validated against independent reference calculations before investment
decisions rely on it.

## Input contract

Historical price series must contain the same number of at least three finite, positive
prices. Weights must match the supplied symbols, be non-negative, and sum to one with
cash. Market-data bars require source identifiers, timezone-aware timestamps, interval,
currency, adjustment basis, OHLC prices, and volume. Backtest asset-return series must
be aligned and greater than -100% for each period.

## Limitations

These statistics are historical and sensitive to sampling frequency, missing data,
corporate actions, survivorship bias, and the quality of supplied prices. Annualization
assumes 252 trading days unless a backtest caller specifies another period count.
No metric proves that a strategy will make money or that an allocation is suitable for
a particular investor.

## Next production gates

1. Configure and validate the licensed market-data provider credentials and feed entitlement.
2. Verify PostgreSQL migrations and RLS with a non-owner application role.
3. Extend the baseline walk-forward harness with longer rolling-origin tests, regime segmentation, model-selection controls, and independent out-of-sample reports.
4. Benchmark the optimizer and backtester against trusted independent reference implementations.
5. Add operational monitoring, key rotation, rate limits, backups, and incident runbooks.
6. Add corporate-action and FX handling before supporting multi-currency or adjusted-price valuation.
7. Keep broker execution disabled until explicit authorization, order idempotency,
   reconciliation, kill switches, and independent security review are complete.
