"""Operator-only tenant bootstrap. Run after the database schema is migrated."""
from __future__ import annotations

import argparse
import json
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from omnivex.repositories import bootstrap_tenant

load_dotenv()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="Human-readable tenant name")
    parser.add_argument("--owner-uid", required=True, help="Firebase Auth UID of the initial owner")
    args = parser.parse_args()

    database_url = os.getenv("OMNIVEX_DATABASE_URL", "").strip()
    if not database_url:
        parser.error("OMNIVEX_DATABASE_URL must be configured")

    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            tenant = bootstrap_tenant(
                session,
                name=args.name,
                owner_subject=args.owner_uid,
            )
            result = {"tenant_id": tenant.id, "name": tenant.name, "owner_uid": args.owner_uid}
    finally:
        engine.dispose()

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
