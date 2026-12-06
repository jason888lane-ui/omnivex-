# Identity and Tenant Context

## Current implementation
- Private API routes require an HTTP Bearer token.
- The API verifies RS256 JWT signatures using a configured JWKS endpoint.
- Issuer, audience, expiration, issued-at time, and subject are validated.
- A verified `omnivex_tenant_id` custom claim is required.
- The API derives tenant context from the verified token, never from a request-supplied tenant ID.
- `/health` and static `/strategies` are public; `/v1/me` and `/v1/risk/evaluate` require authentication.

## Firebase / Google Identity Platform configuration
Set:
- `OMNIVEX_OIDC_ISSUER=https://securetoken.google.com/PROJECT_ID`
- `OMNIVEX_OIDC_AUDIENCE=PROJECT_ID`
- `OMNIVEX_OIDC_JWKS_URI=https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com`

The identity provider must mint the `omnivex_tenant_id` custom claim only after trusted server-side membership validation. Never let a client choose or self-assign this claim.

## Important remaining work
This milestone establishes verified identity and tenant context, not complete persisted multi-tenant authorization. The service currently has no portfolio database and does not persist or retrieve customer records. Before adding persistence:
1. Create tenant, user-membership, portfolio, and audit tables with tenant foreign keys.
2. Resolve active membership from the database on each request; do not rely solely on a long-lived custom claim for revocation-sensitive authorization.
3. Use PostgreSQL row-level security and set tenant context inside each transaction.
4. Ensure all reads, writes, cache keys, background jobs, exports, and audit queries include tenant scope.
5. Add cross-tenant denial tests for every repository method and API resource.
6. Add membership revocation and token/session invalidation procedures.

## Local setup
Copy `.env.example` to `.env`, fill in the project-specific values, and never commit real credentials. Install dependencies with `python -m pip install -e ".[dev]"`.

A valid identity-provider token must contain the custom `omnivex_tenant_id` claim. Missing configuration fails closed; invalid tokens are rejected.
