# Production Deployment

OMNIVEX includes deployment artifacts for a Google Cloud Run API and Firebase
Hosting frontend. They are templates, not a completed cloud deployment. No
project, database, secrets, service account, domain, or billing account is
created by this repository.

## Architecture

- **Frontend:** Firebase Hosting serves the Vite build from `web/dist`.
- **API:** Cloud Run runs the FastAPI container from `Dockerfile`.
- **Database:** Cloud SQL for PostgreSQL, accessed through the Cloud Run
  Cloud SQL connection.
- **Secrets:** Secret Manager supplies the database URL to the runtime identity.
- **Audit anchoring:** Optional Google Cloud Storage bucket for create-only
  Merkle root objects.
- **Identity:** Firebase Authentication issues user ID tokens; the API verifies
  issuer, audience, signature, and the operator-provisioned
  `omnivex_tenant_id` custom claim, then checks active database membership.

Firebase Hosting rewrites `/v1/**`, `/strategies`, `/health`, and API docs to
the Cloud Run service. This keeps browser API requests same-origin. The Cloud
Run service is publicly invokable so Firebase Hosting can proxy requests; all
private application routes still require a verified Bearer token and active
tenant membership. Do not remove the application-level authentication.

## Required Google Cloud resources

1. A Google Cloud project with billing enabled.
2. Artifact Registry Docker repository named `omnivex` in the deployment region.
3. Cloud SQL for PostgreSQL (supported PostgreSQL version, private connectivity
   preferred).
4. Secret Manager secrets `omnivex-migration-database-url` and
   `omnivex-runtime-database-url`.
5. Separate runtime and migration service accounts, for example
   `omnivex-runtime@PROJECT_ID.iam.gserviceaccount.com` and
   `omnivex-migrator@PROJECT_ID.iam.gserviceaccount.com`.
6. Cloud Build service account with permission to build/push images, deploy Cloud
   Run services/jobs, execute the migration job, and act as both service accounts.
7. Firebase project with Authentication and Google sign-in enabled.
8. Optional GCS audit bucket and bucket retention/versioning configuration.

Enable at least these APIs: Cloud Run, Cloud Build, Artifact Registry, Cloud SQL
Admin, Secret Manager, Firebase Hosting, and Firebase Authentication/Identity
Toolkit as required by the project.

## Runtime identity permissions

Grant the runtime service account:

- `roles/cloudsql.client` on the project.
- `roles/secretmanager.secretAccessor` on `omnivex-runtime-database-url`.
- `roles/storage.objectCreator` on the dedicated audit bucket, only if external
  Merkle anchoring is enabled.

Grant the migration service account:

- `roles/cloudsql.client` on the project.
- `roles/secretmanager.secretAccessor` on `omnivex-migration-database-url`.

Grant the Cloud Build service account the required Artifact Registry writer,
Cloud Run admin, Cloud Build, and `roles/iam.serviceAccountUser` permissions
on both service accounts. Scope permissions to the smallest practical resource set. Do not use the
default Compute Engine service account as a catch-all administrator.

## Database secret

Create the database and two database roles in Cloud SQL. The migration role
may apply schema changes. The runtime application role must not own tenant
tables and must not have permission to bypass row-level security. Store separate
URL-encoded SQLAlchemy psycopg URLs in the two secrets, using the Cloud SQL Unix
socket. The runtime URL should use the restricted application role; the migration
URL should use the migration role. Example format:

```text
postgresql+psycopg://APP_USER:URL_ENCODED_PASSWORD@/omnivex?host=/cloudsql/PROJECT_ID:REGION:INSTANCE
```

Store the migration-role URL in `omnivex-migration-database-url` and the
restricted runtime URL in `omnivex-runtime-database-url`. Do not put either URL
in Cloud Build substitutions, source control, a Docker build argument, or a
frontend environment variable.

The Cloud Build pipeline builds the image, runs the ordered migration job, and
only then deploys the API. The migration runner records applied SQL files in
`omnivex_schema_migrations` and applies, in order:

1. `0001_initial_schema.sql`
2. `0002_market_data_bars.sql`
3. `0003_portfolio_positions.sql`
4. `postgresql_rls.sql`

The migration job uses the migration database URL and a role capable of applying
schema and RLS changes. The migration runner then grants the configured runtime
role only the required SELECT/INSERT/UPDATE privileges. It verifies that the
runtime role exists and is neither SUPERUSER nor BYPASSRLS. The runtime role
must be a separate LOGIN role, must not own tenant tables, and must not inherit
owner or BYPASSRLS privileges.

## Build and deploy the API

Create the Artifact Registry repository and both service accounts first.
Then submit a build from the repository root. Replace the example values:

```bash
gcloud builds submit --config cloudbuild.yaml \
  --substitutions=_REGION=us-central1,_AR_REPO=omnivex,_SERVICE=omnivex-api,_MIGRATION_JOB=omnivex-migrate,_RUNTIME_SERVICE_ACCOUNT=omnivex-runtime@PROJECT_ID.iam.gserviceaccount.com,_MIGRATION_SERVICE_ACCOUNT=omnivex-migrator@PROJECT_ID.iam.gserviceaccount.com,_INSTANCE_CONNECTION_NAME=PROJECT_ID:us-central1:omnivex-db,_MIGRATION_DB_SECRET_NAME=omnivex-migration-database-url,_RUNTIME_DB_SECRET_NAME=omnivex-runtime-database-url,_RUNTIME_DB_ROLE=omnivex_app,_OIDC_ISSUER=https://securetoken.google.com/FIREBASE_PROJECT_ID,_OIDC_AUDIENCE=FIREBASE_PROJECT_ID,_OIDC_JWKS_URI=https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com
```

The Cloud Build pipeline deploys the API with unauthenticated Cloud Run
invocation so Firebase Hosting rewrites can reach it. This does **not** disable
OMNIVEX authentication: private routes still verify Firebase RS256 tokens and
database membership. The health endpoint is public and does not expose
portfolio data.

Set `OMNIVEX_CORS_ORIGINS` only when a browser client calls the API from a
different origin. With the provided Firebase Hosting rewrites, leave it empty.
If setting multiple origins directly, escape commas as required by the gcloud
environment-variable parser.

The pipeline sets `ALPACA_DATA_FEED=iex` and
`ALPACA_DATA_ADJUSTMENT=raw`. To enable market-data synchronization, create
Secret Manager secrets for the Alpaca data API key and secret, grant the runtime
identity access, and add them to the Cloud Run service as environment secrets.
Only market-data endpoints are implemented; this does not enable broker orders.

## Deploy the frontend

1. Copy `web/.env.example` to `web/.env.production`.
2. Fill in the public Firebase web app values: API key, auth domain, project ID,
   and app ID. These are browser configuration values, not service-account
   credentials.
3. Leave `VITE_OMNIVEX_API_BASE_URL` empty when using the same-origin Firebase
   Hosting rewrites.
4. Build and deploy:

```bash
npm --prefix web install --no-audit --no-fund
npm --prefix web run build
firebase use --add
firebase deploy --only hosting
```

The supplied `firebase.json` targets Cloud Run service `omnivex-api` in
`us-central1`. If deploying in another region or with another service name,
update those rewrite targets before deployment. Add the Firebase Hosting domain
to Firebase Authentication's authorized domains and enable Google sign-in.

## Tenant provisioning

After the API is deployed, use the operator-only scripts:

- `scripts/bootstrap_tenant.py` creates the tenant and initial membership.
- `scripts/set_tenant_claim.py` sets the Firebase custom claim for the user.

Run these with a separately controlled operator identity and administrative
credentials. Do not expose tenant provisioning as a public self-service route.
Verify that the resulting user token contains `omnivex_tenant_id` and that the
database membership is active.

## Health checks and operations

- `GET /health/live` checks process liveness.
- `GET /health/ready` and `GET /health` verify database connectivity.
- Configure Cloud Monitoring uptime checks against `/health/ready`.
- Enable Cloud Run request/error metrics, log retention, alerting, and budget
  alerts.
- Configure Cloud SQL automated backups, point-in-time recovery, maintenance
  windows, and restore drills.
- Test database RLS using the restricted runtime role, not a database owner.
- Configure bucket versioning and retention before relying on external Merkle
  anchors. A create-only write prevents ordinary overwrite; privileged cloud
  administrators remain in the trust boundary.

## Launch blockers

This deployment template does not itself provision resources or establish
production readiness. Before any live-money feature is considered, complete
independent security review, PostgreSQL RLS integration tests, backup/restore
drills, rate limiting, monitoring and incident response, broker integration and
reconciliation, legal/compliance review, and explicit user authorization.
Live trading remains disabled in this release.
