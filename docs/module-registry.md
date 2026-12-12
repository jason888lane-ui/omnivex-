# OMNIVEX system module registry

The API exposes `GET /v1/system/modules` as a public, non-sensitive capability
inventory. It contains no user, portfolio, account, or credential data.

| Module | Current status | Scope |
|---|---|---|
| CORE | Implemented | Read-only quantitative and platform foundation |
| QUANTUM | Research only | Experimental optimization; classical benchmark required |
| PREDICT | Partial | Historical-mean and EWMA walk-forward diagnostics |
| SENTINEL | Implemented | Independent deterministic allocation risk checks |
| AUTONOMY | Partial | Strategy proposals only; no order execution |
| NEXUS | Partial | Vite/TypeScript/Three.js console and tenant-scoped APIs |
| PROOF | Implemented | SHA-256 Merkle audit roots and inclusion proofs |

The registry is intentionally evidence-based. A module's presence does not imply
production certification, investment performance, or an execution capability.

## Execution boundary

The registry always reports `execution.status=disabled` and
`order_submission_enabled=false`. There is no runtime environment variable or
API parameter in this registry that can enable live trading. Any future execution
system requires a separate design and review covering explicit user authorization,
broker permissions, pre-trade risk checks, idempotency, reconciliation, audit
evidence, kill switches, and operational controls.
