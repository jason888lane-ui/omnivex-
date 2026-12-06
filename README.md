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
**Live trading is disabled.** The initial API is read-only and returns research allocations and risk evaluations only. No broker credentials, order routes, deposits, withdrawals, or payout functionality are implemented.

A model output is not an order. Any future execution integration must require authenticated user authorization, broker-side permissions, idempotency, reconciliation, independent pre-trade checks, and an explicit production enablement process.

## Local development
Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
uvicorn omnivex.api:app --reload
```

API docs: http://127.0.0.1:8000/docs

## Authentication and tenant context
Private API routes require RS256 Bearer JWT verification. Configure the Firebase / Google Identity Platform issuer, audience, and JWKS URL using `.env.example`. Tokens must carry a server-issued `omnivex_tenant_id` custom claim. See [identity and tenancy](docs/identity-and-tenancy.md).

This is verified identity context, not yet complete persisted multi-tenant authorization. There is no customer portfolio database in this milestone.

Private endpoints: `GET /v1/me`, `GET/POST /v1/portfolios`, `GET /v1/audit`, and `POST /v1/risk/evaluate`. All require an active database membership. Public endpoints: `GET /health` and `GET /strategies`.

## Portfolio persistence foundation
SQLAlchemy models and tenant-scoped repository functions are available for tenants, memberships, portfolios, portfolio snapshots, and audit events. See [persistence and tenant isolation](docs/persistence-and-tenancy.md). PostgreSQL schema and RLS scripts are under `migrations/`.

This is not yet connected to the FastAPI request lifecycle. Do not store customer data or treat tenant isolation as production-ready until database-backed membership checks are enforced on every private route and PostgreSQL RLS is deployed and tested.

## Current capabilities
- Separate aggressive and passive strategy profiles.
- Deterministic portfolio allocation normalization.
- Concentration, drawdown, and exposure controls.
- Input validation for non-finite and invalid financial values.
- Read-only API endpoints.
- Automated unit tests.

## Not yet implemented
Live market-data adapters, broker integrations, FastAPI database integration, production tenant isolation, persistent audit operations, CUDA-Q experiments, and deployment infrastructure. These must be added and tested independently.

## Investment disclaimer
OMNIVEX does not guarantee profits, returns, or capital preservation. Historical performance and simulated results do not establish future results. This software is not yet authorized for live trading.


## Historical quantitative analytics (v0.4.0)

The authenticated `POST /v1/analytics/historical` endpoint analyzes aligned,
caller-supplied historical prices. It returns cumulative and annualized return,
annualized volatility, Sharpe ratio, maximum drawdown, an equity curve, annualized
covariance, and pairwise correlations. It never downloads or fabricates market data.
See [quantitative analytics](docs/quantitative-analytics.md) for the input contract,
methodology, limitations, and production gates.

Example request:

```json
{
  "prices": {"SPY": [500, 502, 499], "BND": [70, 70.1, 70.2]},
  "weights": {"SPY": 0.6, "BND": 0.3},
  "cash_weight": 0.1,
  "annual_risk_free_rate": 0.03
}
```

## Release boundary

This repository is a research and portfolio-control foundation, not a launched
investment service. No customer funds are held, no orders are routed, and no return
target is promised. Do not enable live trading until market-data provenance, broker
authorization, regulatory obligations, operational controls, independent security
review, and production reconciliation are complete.


## Interactive web console

A Vite + TypeScript + Three.js console lives in `web/`. It renders the API's actual
aggressive and passive strategy weights as an interactive 3D allocation map. It does
not display fabricated quotes, simulated account balances, or execute orders.

Start the API in one terminal:

```bash
python -m pip install -e ".[dev]"
uvicorn omnivex.api:app --reload --port 8000
```

Start the console in another terminal:

```bash
cd web
npm install
npm run dev
```

Open the Vite URL printed in the terminal. The development server proxies
`/strategies` to `http://127.0.0.1:8000`. Set `OMNIVEX_API_PROXY` to change that
backend target. Production hosting should serve the web build and API behind a
same-origin reverse proxy or configure a trusted API origin and CORS policy.
