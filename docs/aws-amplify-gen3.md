# AWS Amplify Gen 3 foundation

## Scope

This branch prepares the existing OMNIVEX Vite frontend for AWS Amplify Gen 3 hosting.
It does not deploy production resources, move customer data, migrate authentication,
or enable broker execution.

## Current application shape

- Browser UI: Vite + TypeScript + Three.js in `web/`.
- API: Python 3.11 + FastAPI in `src/omnivex/`, currently packaged by the root
  `Dockerfile`.
- Identity: Firebase ID tokens are verified by the API using configured OIDC
  issuer, audience, and JWKS values.
- Persistence: SQLAlchemy with SQLite for local development and PostgreSQL
  intended for production. Tenant RLS still requires live verification using a
  restricted runtime database role.
- Trading: live broker execution remains disabled.

## Amplify Gen 3 hosting

The root `amplify.jsonc` builds the Vite frontend from `web/` and publishes
`web/dist`. The SPA fallback supports client-side routes. The build-time
variable `VITE_OMNIVEX_API_BASE_URL` is public configuration and must point to
the separately deployed HTTPS API origin. It is not a credential.

The repository currently has no `web/package-lock.json`. The initial build
therefore uses `npm install`; before production promotion, generate and commit
a lockfile, switch the install command to `npm ci`, and verify the build from a
clean checkout.

## API and database on AWS

Amplify Gen 3 static hosting does not run this Python FastAPI container. Keep
the API as a separate AWS workload. The lowest-change production path is:

1. Build the existing root Dockerfile and publish the image to Amazon ECR.
2. Run the FastAPI image as an ECS Fargate service behind an HTTPS Application
   Load Balancer.
3. Use Amazon RDS for PostgreSQL in private subnets. Permit database ingress
   only from the ECS task security group.
4. Store database and market-data credentials in AWS Secrets Manager and grant
   the task role access only to the required secrets.
5. Configure `OMNIVEX_CORS_ORIGINS` with the exact Amplify application origin.
6. Set `VITE_OMNIVEX_API_BASE_URL` in the Amplify environment to the API's
   HTTPS origin, then build and validate a preview before production.

This preserves the current FastAPI, SQLAlchemy, and PostgreSQL RLS design.
It avoids a rushed rewrite of persistence and Firebase identity while the
hosting migration is underway. ECS, the load balancer, and RDS are billable
resources and must not be provisioned until cost and capacity are approved.

## Security and release gates

- Never put API keys, database URLs, service-account files, or signing material
  in `VITE_*` variables or browser bundles.
- Keep Firebase token verification until a separately tested identity migration
  is approved. Do not silently replace tenant claims or user IDs.
- Do not run production SQL migrations until migration order, grants, RLS
  policies, and a non-owner/non-BYPASSRLS runtime role have been verified.
- Do not enable broker order routes. Research allocations are not trade orders.
- Production release requires a successful clean frontend build, API health
  check, tenant-isolation tests against PostgreSQL, secret-access review,
  CORS validation, and a tested rollback plan.
- The existing GCP deployment files are retained for now as historical
  artifacts; they are not the AWS deployment path.

## First local checks

From the repository root:

```bash
aws sts get-caller-identity
aws amplifygen3 app get --app omnivex --region us-east-2
aws amplifygen3 env get --app omnivex --env production --region us-east-2
aws amplifygen3 deployment get --app omnivex --env production --id ukczicpl0j --region us-east-2
aws amplifygen3 deployment list --app omnivex --env production --region us-east-2
npm install --prefix web --no-audit --no-fund
npm run build --prefix web
```

Inspect the deployment's build output before creating another deployment. A
queued deployment from the same source is not fixed by submitting another one.
