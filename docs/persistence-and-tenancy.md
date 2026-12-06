# Portfolio Persistence and Tenant Isolation

## Delivered foundation
- SQLAlchemy 2.x models for tenants, memberships, portfolios, portfolio snapshots, and audit events.
- Composite tenant/portfolio foreign key on snapshots prevents a snapshot from referencing a portfolio under a different tenant.
- Every private FastAPI route now verifies an active database membership after JWT signature/issuer/audience verification. Repository operations repeat the membership check before tenant-scoped reads and writes.
- Portfolio creation writes a tenant-scoped audit event in the same transaction.
- SQLite tests exercise tenant separation and membership revocation behavior.
- PostgreSQL RLS policy baseline is in `migrations/postgresql_rls.sql`.

## Database configuration
Set `OMNIVEX_DATABASE_URL` to a PostgreSQL connection string in deployed environments. Local development defaults to `sqlite:///./omnivex.db`. SQLite is for development and tests only; it does not enforce PostgreSQL RLS.

Install the package and development dependencies:

```bash
python -m pip install -e ".[dev]"
pytest
```

## PostgreSQL row-level security
Apply `migrations/postgresql_rls.sql` after the schema exists. After cryptographically verifying the JWT, set the transaction-local tenant context from its signed `omnivex_tenant_id` claim. Then query the membership table within that RLS scope and reject the request unless the subject has an active membership. Do not trust a tenant ID supplied in the request body:

```sql
SELECT set_config('omnivex.tenant_id', :verified_tenant_id, true);
```

Use a dedicated non-owner application role without `BYPASSRLS`; table owners and superusers can otherwise bypass row security unless correctly constrained. The tenant context must be set again for every transaction because it is transaction-local.

## Bootstrap and authorization
`bootstrap_tenant` is an operator-only provisioning function. It generates the tenant ID before insert, sets the transaction-local RLS context to that ID, then creates the tenant and initial owner membership. It must not be exposed as a public self-service endpoint. Memberships are unique per tenant and subject; inactive memberships are rejected by repository operations.

## Private API routes
- `GET /v1/me`: verified subject and tenant context.
- `GET /v1/portfolios`: list portfolios for the authenticated tenant.
- `POST /v1/portfolios`: create a portfolio and append an audit event.
- `GET /v1/audit?limit=100`: read tenant-scoped audit events (limit 1–500).
- `POST /v1/risk/evaluate`: evaluate a supplied snapshot for an active tenant member.
- `POST /v1/analytics/historical`: calculate historical metrics from caller-supplied aligned prices.

All routes above require an active membership record. The API does not accept a tenant ID in the request body. Portfolio and audit responses are filtered by the signed token tenant claim and checked against the membership table.

## Explicit limitations
This milestone wires database-backed membership authorization into all current private FastAPI routes. SQLite tests cover missing and inactive memberships. It does **not** create or run a PostgreSQL database, apply RLS in a live database, or provide an Alembic migration runner. Production readiness still requires a deployed PostgreSQL instance, schema/RLS application, non-owner database role, PostgreSQL integration tests, and operational secret management.
