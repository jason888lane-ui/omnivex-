# Identity and Tenant Context

## Authentication flow

The browser console uses Firebase Authentication with Google sign-in. The Firebase
web configuration is public client configuration and belongs in `web/.env.local`,
not in a service-account file:

- `VITE_FIREBASE_API_KEY`
- `VITE_FIREBASE_AUTH_DOMAIN`
- `VITE_FIREBASE_PROJECT_ID`
- `VITE_FIREBASE_APP_ID`
- Optional `VITE_OMNIVEX_API_BASE_URL` when the API is not served on the same origin.

Copy `web/.env.example` to `web/.env.local`, fill in the values from the Firebase
project's web app settings, enable Google as a Firebase Authentication provider, and
add the deployed console domain to Firebase authorized domains.

The frontend obtains a Firebase ID token from the signed-in user and sends it as an
HTTP Bearer token. It never receives or stores the Firebase Admin service-account
credential. The Vite development server proxies `/strategies` and `/v1` to the
local API at port 8000. For a separate production frontend origin, configure
`OMNIVEX_CORS_ORIGINS` as a comma-separated allowlist of exact HTTPS origins.
Wildcard origins are rejected and credentials are not enabled.

## Backend token verification

Private API routes verify RS256 JWT signatures using the configured Firebase Secure
Token JWKS endpoint. Issuer, audience, expiration, issued-at time, subject, and the
custom `omnivex_tenant_id` claim are checked. Tenant identity is derived only from
the verified token, never from a request body or query parameter.

Configure the backend environment:

- `OMNIVEX_OIDC_ISSUER=https://securetoken.google.com/PROJECT_ID`
- `OMNIVEX_OIDC_AUDIENCE=PROJECT_ID`
- `OMNIVEX_OIDC_JWKS_URI=https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com`
- `FIREBASE_PROJECT_ID=PROJECT_ID`
- `FIREBASE_SERVICE_ACCOUNT_FILE=/secure/path/firebase-admin-service-account.json`

The service-account file is only for trusted operator provisioning. Keep it outside
the repository, outside the web root, and out of browser configuration. Grant the
service account only the Firebase Auth permissions needed for user lookup and custom
claim updates.

## Operator-only tenant provisioning

Tenant creation and claim assignment are deliberately not public self-service API
routes. The first owner must first exist in Firebase Authentication.

1. Apply migrations `0001_initial_schema.sql`, `0002_market_data_bars.sql`, and `0003_portfolio_positions.sql`, then apply `postgresql_rls.sql`. Set `OMNIVEX_DATABASE_URL`.
2. Bootstrap the tenant and its initial active owner membership:

```bash
python scripts/bootstrap_tenant.py --name "OMNIVEX" --owner-uid FIREBASE_USER_UID
```

The command prints the generated tenant ID. It uses the operator's database
credentials and must be run only by a trusted administrator.

3. Install the optional Firebase Admin SDK:

```bash
python -m pip install -e ".[admin]"
```

4. Verify that the Firebase UID has an active database membership, then set the
   tenant claim:

```bash
python scripts/set_tenant_claim.py --tenant-id TENANT_ID --user-uid FIREBASE_USER_UID
```

The claim script checks the tenant and active membership before updating custom
claims. Existing custom claims are preserved. After provisioning, the user must
refresh their Firebase ID token by signing out and back in, or otherwise forcing a
token refresh, before private API access succeeds.

Never let a browser or customer choose their own tenant claim. A user with a valid
Firebase login but no tenant claim receives 403. A token with a valid tenant claim
but no active database membership also receives 403.

## Authorization and tenant isolation

Every private route verifies active membership in the database after JWT validation.
Repository functions repeat membership checks and apply tenant filters. PostgreSQL
RLS is configured through `migrations/postgresql_rls.sql`; the market-data table is
created by `migrations/0002_market_data_bars.sql`.

Use a dedicated non-owner PostgreSQL application role without `BYPASSRLS`. The
transaction-local tenant setting must be set from the verified claim before tenant
queries. Do not use a superuser, table owner, or migration role for normal API traffic.

The private browser workspace currently supports listing and creating portfolios,
recording manual long-only positions, viewing valuations from stored raw daily prices, and requesting audited aggressive/passive historical research recommendations with SENTINEL proposal checks. Research APIs include historical analytics, mean-variance optimization,
fixed-allocation backtesting, risk evaluation, market-data validation/ingestion, and
the optional Alpaca market-data synchronization endpoint. All of these are research
or data operations; broker order execution remains disabled. Tenant audit history also
exposes bounded SHA-256 Merkle roots and inclusion proofs. Roots can optionally be anchored by tenant owners/admins to a dedicated Google Cloud
Storage bucket using create-only object writes. Bucket retention/versioning and IAM
must be configured separately; privileged cloud administrators remain in the trust
boundary.

## Local setup

Install backend development dependencies:

```bash
python -m pip install -e ".[dev]"
```

Run the API:

```bash
uvicorn omnivex.api:app --reload --port 8000
```

Run the console in a separate terminal:

```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

Without Firebase web configuration, the console displays the research allocation
viewer but disables sign-in and private portfolio features. Without backend OIDC
configuration, private endpoints fail closed with HTTP 503. Without tenant claim or
active membership, private endpoints fail closed with HTTP 403.

## Remaining production requirements

- Configure and verify the real Firebase project and authorized domains.
- Provision an operator-managed service account and test tenant bootstrap/claim rotation.
- Run PostgreSQL migrations and RLS tests with the actual non-owner application role.
- Add account recovery, MFA policy, abuse controls, rate limiting, and session monitoring.
- Perform independent security review and backup/restore testing.

The repository does not contain a Firebase project configuration, service-account
credential, database URL, or customer UID. Those must be supplied by the operator;
the code intentionally does not invent them.
