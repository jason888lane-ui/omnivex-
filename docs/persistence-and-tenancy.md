# Persistence and Tenant Isolation

## Delivered foundation
- SQLAlchemy 2.x models for tenants, memberships, portfolios, positions, portfolio snapshots, audit events, and market-data bars.
- Composite tenant/portfolio foreign key on snapshots prevents a snapshot from referencing a portfolio under a different tenant.
- Every private FastAPI route verifies an active database membership after JWT signature/issuer/audience verification. Repository operations repeat the membership check before tenant-scoped reads and writes.
- Portfolio creation, position updates, market-data ingestion, and snapshot capture write tenant-scoped audit events in the same transaction as their data changes. Recommendation generation also records its SENTINEL result.
- Market-data observations carry source ID/version, symbol, interval, currency, adjustment basis, exchange observation time, OHLCV, and ingestion time.
- Portfolio positions store long-only quantities, positive average cost, and a currency matching the portfolio base currency. Cash balances are recorded at portfolio creation.
- Agent recommendation requests record a portfolio snapshot and high-water mark, evaluate concentration/cash/drawdown/turnover through SENTINEL, and append the risk result to the audit trail. Snapshots are sampled on recommendation requests, not continuously.
- `GET /v1/audit/merkle` returns a SHA-256 root for the latest bounded audit snapshot; `GET /v1/audit/{event_id}/proof` returns a tenant-scoped inclusion proof. The root covers the latest requested number of events (maximum 500). Tenant owners/admins can optionally anchor it to Google Cloud Storage with the create-only adapter described below.
- Portfolio valuation uses the latest stored raw daily bar only. Missing raw prices remain unpriced; stale data is explicitly flagged. No FX conversion is performed.
- Agent recommendations use aligned split-and-dividend-adjusted daily histories from a single consistent source, with at least 252 observations.
- Duplicate source observations are rejected by a database unique constraint. No market-data update or delete API is exposed.
- SQLite tests exercise tenant separation, membership revocation, position tracking, portfolio valuation, market-data ingestion, recommendation generation, audit proofs, and duplicate rejection.
- PostgreSQL RLS policy baseline is in `migrations/postgresql_rls.sql`.
- PostgreSQL schema migrations are `migrations/0001_initial_schema.sql`, `migrations/0002_market_data_bars.sql`, and `migrations/0003_portfolio_positions.sql`.

## Database configuration

Set `OMNIVEX_DATABASE_URL` to a PostgreSQL connection string in deployed environments.
Local development defaults to `sqlite:///./omnivex.db`. SQLite is for development and
tests only; it does not enforce PostgreSQL RLS or the PostgreSQL append-only triggers.

Install the package and development dependencies:

```bash
python -m pip install -e ".[dev]"
pytest
```

## PostgreSQL migration order

1. Apply `migrations/0001_initial_schema.sql` to create tenants, memberships, portfolios, snapshots, and audit events.
2. Apply `migrations/0002_market_data_bars.sql` to create market-data storage, its unique constraint, tenant policy, and immutable-row trigger.
3. Apply `migrations/0003_portfolio_positions.sql` to add portfolio cash balances and positions.
4. Apply `migrations/postgresql_rls.sql` to enable and force RLS across all tenant-owned tables.

The SQL migration files are currently manual PostgreSQL scripts. The repository does
not yet include an Alembic migration runner or an automated production migration job.

## PostgreSQL row-level security

After cryptographically verifying the JWT, set the transaction-local tenant context
from its signed `omnivex_tenant_id` claim. Then query the membership table within that
RLS scope and reject the request unless the subject has an active membership. Do not
trust a tenant ID supplied in the request body:

```sql
SELECT set_config('omnivex.tenant_id', :verified_tenant_id, true);
```

Use a dedicated non-owner application role without `BYPASSRLS`; table owners and
superusers can otherwise bypass row security unless correctly constrained. The tenant
context must be set again for every transaction because it is transaction-local.

The audit and market-data triggers reject UPDATE and DELETE operations. The application
role must not receive TRUNCATE, table ownership, trigger-management, or superuser
privileges. Append-only triggers do not by themselves provide a cryptographic hash
chain or protect against a privileged database administrator.

## Bootstrap and authorization

`bootstrap_tenant` is an operator-only provisioning function. It generates the tenant
ID before insert, sets the transaction-local RLS context to that ID, then creates the
tenant and initial owner membership. It must not be exposed as a public self-service
endpoint. Memberships are unique per tenant and subject; inactive memberships are
rejected by repository operations.

## Private API routes

- `GET /v1/me`: verified subject and tenant context.
- `GET /v1/portfolios`: list portfolios for the authenticated tenant.
- `POST /v1/portfolios`: create a portfolio and record its starting cash balance.
- `GET /v1/portfolios/{portfolio_id}/positions`: list tenant-scoped positions.
- `PUT /v1/portfolios/{portfolio_id}/positions/{symbol}`: create or update a long-only position and append an audit event.
- `GET /v1/portfolios/{portfolio_id}/valuation`: value positions using the latest stored raw daily bars.
- `GET /v1/portfolios/{portfolio_id}/recommendations/{strategy}`: generate and audit a historical aggressive or passive research allocation.
- `GET /v1/audit?limit=100`: read tenant-scoped audit events (limit 1–500).
- `POST /v1/risk/evaluate`: evaluate a supplied snapshot for an active tenant member.
- `POST /v1/analytics/historical`: calculate historical metrics from caller-supplied aligned prices.
- `POST /v1/market-data/validate`: validate a source batch without persistence.
- `POST /v1/market-data/ingest`: validate and persist source bars with an audit event.
- `GET /v1/market-data/{symbol}`: retrieve tenant-scoped market bars.
- `POST /v1/market-data/providers/alpaca/{symbol}/sync`: fetch historical bars using configured data-only Alpaca credentials, then persist them for the authenticated tenant.

All routes above require an active membership record. The API does not accept a tenant
ID in the request body. Portfolio, position, audit, and market-data responses are filtered by
the signed token tenant claim and checked against the membership table.

## Explicit limitations

SQLite tests cover application-level tenant scoping, but do not verify PostgreSQL RLS,
the append-only triggers, lock behavior, or production transaction isolation. The
repository does not create or run a PostgreSQL database, apply migrations in a live
environment, or provide an Alembic migration runner. Production readiness still
requires a deployed PostgreSQL instance, migration automation, RLS integration tests
using a non-owner application role, operational secret management, backup/restore
tests, and an independent security review.

Portfolio positions are manually entered and are not synced from a broker. Valuation uses only raw daily prices in the portfolio's base currency; FX conversion, corporate-action reconciliation, and broker reconciliation are not implemented. Market-data ingestion accepts caller-supplied observations or the optional Alpaca adapter; source licensing and feed monitoring remain operator responsibilities.


## External Merkle anchoring

Install the optional adapter with `pip install -e ".[gcs]"` and set
`OMNIVEX_GCS_AUDIT_BUCKET`. The Cloud Run service identity must have
`roles/storage.objectCreator` on the dedicated bucket. The application writes
a unique object using the GCS `if_generation_match=0` precondition and returns
the object generation as the external anchor reference.

Only tenant owners and admins can call
`POST /v1/audit/merkle/anchor`. The route anchors the latest bounded audit
snapshot (maximum 500 events) and then records an `audit.merkle.anchored`
event. That new event is not part of the root just written; it will be included
in a subsequent anchor.

For stronger retention guarantees, configure bucket versioning, a retention
policy, and (where operationally appropriate) a locked retention policy before
production. Use a dedicated bucket and service identity. The application does
not create or lock buckets, grant IAM roles, or configure retention. GCS object
generation and a create-only precondition prevent ordinary overwrite, but
privileged bucket administrators remain part of the trust boundary.
