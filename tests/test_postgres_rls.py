"""Live PostgreSQL checks for tenant RLS and append-only records.

The dedicated CI job sets OMNIVEX_TEST_DATABASE_URL to an ephemeral PostgreSQL
service. Local test runs skip this module unless that variable is configured.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import psycopg
import pytest

_MIGRATION_PATH = Path(__file__).resolve().parents[1] / "scripts" / "migrate.py"
_MIGRATION_SPEC = importlib.util.spec_from_file_location("omnivex_migrate", _MIGRATION_PATH)
assert _MIGRATION_SPEC is not None and _MIGRATION_SPEC.loader is not None
_migration_module = importlib.util.module_from_spec(_MIGRATION_SPEC)
_MIGRATION_SPEC.loader.exec_module(_migration_module)

apply_migrations = _migration_module.apply_migrations
grant_runtime_privileges = _migration_module.grant_runtime_privileges
normalize_dsn = _migration_module.normalize_dsn

ADMIN_DSN = os.getenv("OMNIVEX_TEST_DATABASE_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not ADMIN_DSN,
    reason="OMNIVEX_TEST_DATABASE_URL is required for live PostgreSQL RLS tests",
)


def runtime_dsn(admin_dsn: str) -> str:
    if "postgres:postgres@" not in admin_dsn:
        raise ValueError("CI test database must use the documented postgres test credentials")
    return admin_dsn.replace(
        "postgres:postgres@",
        "omnivex_app:omnivex_test_password@",
        1,
    )


def test_postgresql_rls_and_append_only_guards():
    admin_url = normalize_dsn(ADMIN_DSN)
    app_url = runtime_dsn(admin_url)

    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(
            "CREATE ROLE omnivex_app LOGIN PASSWORD 'omnivex_test_password'"
        )

    apply_migrations(admin_url)

    with psycopg.connect(admin_url, autocommit=True) as admin:
        grant_runtime_privileges(admin, "omnivex_app")
        admin.execute(
            """
            INSERT INTO tenants (id, name)
            VALUES ('tenant-alpha', 'Alpha'), ('tenant-beta', 'Beta')
            """
        )
        admin.execute(
            """
            INSERT INTO memberships (id, tenant_id, subject, role, active)
            VALUES
              ('membership-alpha', 'tenant-alpha', 'owner-alpha', 'owner', true),
              ('membership-beta', 'tenant-beta', 'owner-beta', 'owner', true)
            """
        )
        admin.execute(
            """
            INSERT INTO portfolios (id, tenant_id, name, base_currency)
            VALUES
              ('portfolio-alpha', 'tenant-alpha', 'Alpha portfolio', 'USD'),
              ('portfolio-beta', 'tenant-beta', 'Beta portfolio', 'USD')
            """
        )
        admin.execute(
            """
            INSERT INTO audit_events
              (id, tenant_id, actor_subject, action, resource_type, resource_id)
            VALUES
              ('audit-alpha', 'tenant-alpha', 'owner-alpha', 'portfolio.created',
               'portfolio', 'portfolio-alpha')
            """
        )

    with psycopg.connect(app_url) as app:
        with app.transaction():
            app.execute(
                "SELECT set_config('omnivex.tenant_id', %s, true)",
                ("tenant-alpha",),
            )
            visible = app.execute(
                "SELECT id FROM portfolios ORDER BY id"
            ).fetchall()
            assert visible == [("portfolio-alpha",)]
            memberships = app.execute(
                "SELECT tenant_id FROM memberships ORDER BY tenant_id"
            ).fetchall()
            assert memberships == [("tenant-alpha",)]

            app.execute(
                """
                INSERT INTO portfolios (id, tenant_id, name, base_currency)
                VALUES ('portfolio-alpha-new', 'tenant-alpha', 'New alpha', 'USD')
                """
            )

    with psycopg.connect(app_url) as app:
        with app.transaction():
            app.execute(
                "SELECT set_config('omnivex.tenant_id', %s, true)",
                ("tenant-alpha",),
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                app.execute(
                    """
                    INSERT INTO portfolios (id, tenant_id, name, base_currency)
                    VALUES ('portfolio-cross-tenant', 'tenant-beta', 'Cross tenant', 'USD')
                    """
                )

    with psycopg.connect(app_url) as app:
        with app.transaction():
            app.execute(
                "SELECT set_config('omnivex.tenant_id', %s, true)",
                ("tenant-alpha",),
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                app.execute(
                    "UPDATE audit_events SET action = 'tampered' WHERE id = 'audit-alpha'"
                )

    with psycopg.connect(admin_url) as admin:
        with admin.transaction():
            admin.execute(
                "SELECT set_config('omnivex.tenant_id', %s, true)",
                ("tenant-alpha",),
            )
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                admin.execute(
                    "UPDATE audit_events SET action = 'tampered' WHERE id = 'audit-alpha'"
                )
