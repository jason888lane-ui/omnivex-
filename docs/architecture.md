# OMNIVEX Architecture

## Deployment target
Google Cloud Platform is the selected cloud environment.

## Trust boundaries
1. **Client** — browser/mobile UI. Never stores broker secrets.
2. **Identity edge** — Google Identity Platform / OIDC authentication. API verifies issuer, audience, signature, expiry, and authorized claims.
3. **API layer** — FastAPI request validation and tenant context resolution.
4. **Strategy layer** — aggressive and passive agents produce proposals only.
5. **SENTINEL** — independent risk evaluation. It can reject; strategy agents cannot override it.
6. **Execution boundary** — future broker adapter, disabled until separately reviewed and explicitly enabled.
7. **PROOF** — append-only audit events with hash chaining / Merkle batch commitments.

## GCP service mapping
- Cloud Run: stateless API services.
- Cloud SQL for PostgreSQL: tenant-scoped portfolios, positions, approvals, and audit metadata.
- Cloud Storage: immutable market-data snapshots and research artifacts.
- Secret Manager: server-side credentials only.
- Cloud KMS: signing and encryption keys.
- Cloud Monitoring and Logging: metrics, traces, and security events.
- Vertex AI: optional model serving, isolated from execution authorization.

## Tenant isolation
Every authenticated request must resolve a tenant from verified identity claims and server-side membership records. Never accept a tenant ID as trusted authorization input from a request body or query parameter. Database access must enforce tenant scope, preferably with PostgreSQL row-level security in addition to application checks.

## Strategy separation
Aggressive and passive strategies use distinct strategy configuration, risk budgets, and portfolio identifiers. Cross-strategy transfers require explicit user approval and a separately audited operation.

## Data lineage
Market data must include provider, instrument, timestamp, currency, adjustment policy, and retrieval status. Reject stale, incomplete, malformed, or non-monotonic observations before calculations. Forecasts must be versioned and evaluated out of sample.

## Quantum optimization
CUDA-Q is an optional optimizer research backend, not a source of financial truth. Every quantum candidate must be compared with a classical baseline on identical inputs, constraints, runtime budget, and objective. Production selection requires reproducible evidence of improvement.
