"""Operator-only Firebase custom-claim provisioning after DB membership verification."""
from __future__ import annotations

import argparse
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from omnivex.db_models import Tenant
from omnivex.repositories import AuthorizationError, require_active_membership

load_dotenv()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--user-uid", required=True)
    args = parser.parse_args()

    database_url = os.getenv("OMNIVEX_DATABASE_URL", "").strip()
    project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    service_account_file = os.getenv("FIREBASE_SERVICE_ACCOUNT_FILE", "").strip()

    if not database_url:
        parser.error("OMNIVEX_DATABASE_URL must be configured")
    if not project_id or not service_account_file:
        parser.error("FIREBASE_PROJECT_ID and FIREBASE_SERVICE_ACCOUNT_FILE must be configured")

    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            try:
                require_active_membership(session, args.tenant_id, args.user_uid)
            except AuthorizationError as exc:
                parser.error(f"Refusing to issue tenant claim: {exc}")
            tenant = session.get(Tenant, args.tenant_id)
            if tenant is None:
                parser.error("Tenant does not exist")

        # Import the Admin SDK only for this trusted operator command.
        import firebase_admin
        from firebase_admin import auth, credentials

        credential = credentials.Certificate(service_account_file)
        admin_app = firebase_admin.initialize_app(
            credential,
            options={"projectId": project_id},
            name="omnivex-tenant-claim-provisioning",
        )
        user = auth.get_user(args.user_uid, app=admin_app)
        claims = dict(user.custom_claims or {})
        claims["omnivex_tenant_id"] = args.tenant_id
        auth.set_custom_user_claims(args.user_uid, claims, app=admin_app)
    finally:
        engine.dispose()

    print(
        f"Provisioned omnivex_tenant_id for Firebase UID {args.user_uid}. "
        "The user must refresh their ID token before private API access."
    )


if __name__ == "__main__":
    main()
