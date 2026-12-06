# Security Policy

## Current security status
This repository currently contains a read-only research API. Live trading, broker connectivity, deposits, withdrawals, and payout functions are not implemented.

The current API does not yet implement user authentication or tenant isolation. Do not deploy it as a public production service or submit private portfolio data to it.

## Required before production
- OIDC authentication with issuer, audience, signature, expiry, and nonce/state validation at the appropriate client boundary.
- Server-side authorization and tenant membership checks on every portfolio resource.
- Tenant-scoped database access and row-level security.
- Secret Manager for credentials; no secrets in source, browser storage, logs, or error messages.
- TLS in transit and managed encryption at rest.
- Rate limiting, abuse detection, secure headers, and dependency scanning.
- Immutable audit events for identity, approvals, risk decisions, and execution lifecycle.
- Idempotent order submission and broker reconciliation before any live execution.
- Independent pre-trade risk controls that cannot be bypassed by model output.
- Threat modeling, penetration testing, incident response, and recovery exercises.

## Reporting
Do not publish credentials, account identifiers, private keys, access tokens, or customer data in issues. Report suspected vulnerabilities privately to the repository owner.
