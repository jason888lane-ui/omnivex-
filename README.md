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

## Authentication and tenant context\nPrivate API routes require RS256 Bearer JWT verification. Configure the Firebase / Google Identity Platform issuer, audience, and JWKS URL using `.env.example`. Tokens must carry a server-issued `omnivex_tenant_id` custom claim. See [identity and tenancy](docs/identity-and-tenancy.md). This is verified identity context, not yet complete persisted multi-tenant authorization; there is no customer portfolio database in this milestone.\n\nPrivate endpoints: `GET /v1/me` and `POST /v1/risk/evaluate`. Public endpoints: `GET /health` and `GET /strategies`.\n\n## Current capabilities
- Separate aggressive and passive strategy profiles.
- Deterministic portfolio allocation normalization.
- Concentration, drawdown, and exposure controls.
- Input validation for non-finite and invalid financial values.
- Read-only API endpoints.
- Automated unit tests.

## Not yet implemented
Live market-data adapters, broker integrations, production identity and tenant isolation, persistent audit storage, CUDA-Q experiments, and deployment infrastructure. These must be added and tested independently.

## Investment disclaimer
OMNIVEX does not guarantee profits, returns, or capital preservation. Historical performance and simulated results do not establish future results. This software is not yet authorized for live trading.
