# OMNIVEX
### Beyond Prediction. Into Precision.

Autonomous Quantitative Financial Intelligence

OMNIVEX is a modular investment research and portfolio-control platform. Its design separates strategy generation, portfolio construction, risk authorization, execution, and audit evidence.

## Core systems
- **CORE** — deterministic quantitative calculations and portfolio constraints.
- **QUANTUM** — optional quantum optimization research, always benchmarked against classical methods.
- **PREDICT** — forecast interfaces with explicit uncertainty and out-of-sample evaluation.
- **SENTINEL** — independent risk controls and authorization boundary.
- **AUTONOMY** — isolated aggressive and passive strategy agents.
- **NEXUS** — portfolio orchestration and account-level separation.
- **PROOF** — tamper-evident decision and event records.

## Safety status
**Live trading is disabled.** The API returns research allocations, historical analytics, optimizer results, market-data validation and ingestion reports, and backtest research outputs only. No broker credentials, order routes, deposits, withdrawals, or payout functionality are implemented.

A model output is not an order. Any future execution integration must require authenticated user authorization, broker-side permissions, idempotency, reconciliation, independent pre-trade checks, and an explicit production enablement process.

## Local development
Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
cp .env.example .env
python -m pip install -e ".[dev]"
pytest
uvicorn omnivex.api:app --reload
```

API docs: http://127.0.0.1:8000/docs

## Authentication and tenant context
Private API routes require RS256 Bearer JWT verification. Configure the Firebase / Google Identity Platform issuer, audience, and JWKS URL using `.env.example`. Tokens must carry a server-issued `omnivex_tenant_id` custom claim. See [identity and tenancy](docs/identity-and-tenancy.md).

Every private route requires an active database membership. Portfolio, audit, and market-data operations are tenant-scoped. PostgreSQL RLS scripts are under `migrations/`; production isolation is not certified until those policies are deployed and tested using a dedicated non-owner role.

## Portfolio persistence foundation
SQLAlchemy models and tenant-scoped repository functions are available for tenants, memberships, portfolios, portfolio positions, portfolio snapshots, audit events, and immutable market-data bars. See [persistence and tenant isolation](docs/persistence-and-tenancy.md).

Local development defaults to SQLite. Production deployment templates are provided for Cloud Run, Cloud SQL, Secret Manager, Cloud Build, and Firebase Hosting, but have not been provisioned or executed. Production still requires PostgreSQL, deployed schema and RLS policies, separate migration/runtime roles, integration tests, and operational secret management. See [production deployment](docs/deployment.md).

## Current capabilities
- Separate aggressive and passive strategy profiles.
- Deterministic portfolio allocation normalization.
- Concentration, drawdown, turnover, and cash-reserve checks.
- Input validation for non-finite and invalid financial values.
- Authenticated tenant-scoped portfolio, position, and audit APIs.
- Manual long-only position tracking with cash balances, audited upserts, and portfolio valuation from stored raw daily bars.
- Separate aggressive and passive research recommendations using aligned adjusted price histories, constrained mean-variance optimization, SENTINEL checks, and audit snapshots.
- SHA-256 Merkle roots and inclusion proofs for bounded tenant audit snapshots, with optional owner-only create-once Google Cloud Storage anchoring.
- Historical analytics from caller-supplied aligned price series.
- Rolling one-step-ahead walk-forward forecast diagnostics using historical-mean and EWMA baselines, with MAE/RMSE, directional accuracy, and zero-return benchmark comparison.
- Annualized return and volatility, Sharpe ratio, drawdown, covariance, and correlation.
- Historical 95% VaR and CVaR/expected shortfall when at least 20 return observations are available.
- Long-only mean-variance optimizer with covariance symmetry/PSD validation, asset caps, and minimum cash reserve.
- Provenance-aware OHLCV validation and tenant-scoped persistent market-data ingestion.
- Optional Alpaca historical US-equity data adapter using server-side API credentials only for market-data requests; IEX is the default feed.
- Duplicate source observations are rejected; stored market bars are queryable by tenant, symbol, interval, and time range.
- Friction-aware fixed-allocation backtesting with portfolio drift, scheduled rebalancing, transaction costs, slippage, drawdown, and risk-adjusted statistics.
- Interactive Three.js allocation console using actual API strategy weights.
- Firebase Google sign-in, tenant-claim verification, and authenticated portfolio list/create workspace.
- Operator-only tenant bootstrap and Firebase custom-claim provisioning scripts.
- Automated Python tests and frontend production build in CI.

## Not yet implemented
Alpaca credentials are not configured in the repository; licensed provider access and feed entitlements must be supplied by the operator. The adapter only calls market-data endpoints and does not use broker order routes. Cloud Run/Firebase resources have not been provisioned, PostgreSQL RLS has not been verified against a live restricted role, advanced forecasting models, regime-aware validation, and longer multi-period out-of-sample evaluation remain unfinished; the current walk-forward endpoint evaluates simple historical-mean and EWMA baselines, broker integrations are not implemented, and CUDA-Q experiments remain research-only. The Alpaca adapter fetches market data only and cannot place trades.

## Quantitative analytics and optimization
See [quantitative analytics](docs/quantitative-analytics.md) for formulas, assumptions, and limitations. The optimizer requires independently sourced annualized expected returns and covariance. The backtester requires caller-supplied periodic returns and makes its cash-return assumption explicit. Neither invents market data or forecasts.

Historical tail-risk measures and backtest results are research statistics, not forecasts, guarantees, or realized account performance. Production model validation requires longer representative histories, out-of-sample tests, and stress scenarios.

## Investment disclaimer
OMNIVEX does not guarantee profits, returns, or capital preservation. Historical performance and research allocations do not establish future results. This software is not yet authorized for live trading.
\n\n## Portfolio stress scenarios\n\nDeterministic what-if testing is available at `POST /v1/risk/stress-test`. See [the stress-testing methodology](docs/stress-testing.md). These scenarios are not forecasts and cannot bound actual losses. Live trading remains disabled.\n