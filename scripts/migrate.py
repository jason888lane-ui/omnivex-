"""Apply the ordered PostgreSQL schema and RLS SQL migrations."""
from __future__ import annotations

import os
from pathlib import Path

import psycopg
from psycopg import sql


MIGRATIONS = (
    "0001_initial_schema.sql",
    "0002_market_data_bars.sql",
    "0003_portfolio_positions.sql",
    "postgresql_rls.sql",
)


def normalize_dsn(value: str) -> str:
    dsn = value.strip()
    if dsn.startswith("postgresql+psycopg://"):
        dsn = dsn.replace("postgresql+psycopg://", "postgresql://", 1)
    if not dsn.startswith(("postgresql://", "postgres://")):
        raise ValueError("OMNIVEX_DATABASE_URL must point to PostgreSQL")
    return dsn


def apply_migrations(dsn: str, migrations_dir: Path | None = None) -> list[str]:
    directory = migrations_dir or Path(__file__).resolve().parents[1] / "migrations"
    applied: list[str] = []

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS omnivex_schema_migrations (
                version varchar(120) PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """,
            prepare=False,
        )

        for filename in MIGRATIONS:
            path = directory / filename
            if not path.is_file():
                raise FileNotFoundError(f"Required migration is missing: {path}")

            existing = connection.execute(
                "SELECT 1 FROM omnivex_schema_migrations WHERE version = %s",
                (filename,),
            ).fetchone()
            if existing:
                continue

            sql = path.read_text(encoding="utf-8")
            with connection.transaction():
                connection.execute(sql, prepare=False)
                connection.execute(
                    "INSERT INTO omnivex_schema_migrations (version) VALUES (%s)",
                    (filename,),
                )
            applied.append(filename)

    return applied


def validate_runtime_role(connection: psycopg.Connection, role_name: str) -> str:
    """Reject runtime roles that can assume privileged or table-owner identities."""
    role = role_name.strip()
    if not role:
        raise ValueError("OMNIVEX_RUNTIME_DB_ROLE is required")

    role_info = connection.execute(
        """
        SELECT rolsuper, rolbypassrls, rolcanlogin
        FROM pg_roles
        WHERE rolname = %s
        """,
        (role,),
    ).fetchone()
    if role_info is None:
        raise ValueError(f"runtime database role does not exist: {role}")
    if role_info[0] or role_info[1]:
        raise ValueError("runtime database role must not be SUPERUSER or BYPASSRLS")
    if not role_info[2]:
        raise ValueError("runtime database role must have LOGIN")

    privileged_memberships = connection.execute(
        """
        SELECT privileged.rolname
        FROM pg_roles AS privileged
        WHERE (privileged.rolsuper OR privileged.rolbypassrls)
          AND pg_has_role(%s, privileged.oid, 'MEMBER')
        LIMIT 1
        """,
        (role,),
    ).fetchone()
    if privileged_memberships is not None:
        raise ValueError(
            "runtime database role must not be a member of SUPERUSER or BYPASSRLS roles"
        )

    owned_tables = connection.execute(
        """
        SELECT relation.relname
        FROM pg_class AS relation
        JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
        WHERE namespace.nspname = 'public'
          AND relation.relkind IN ('r', 'p')
          AND relation.relname::text = ANY(%s)
          AND pg_has_role(%s, relation.relowner, 'MEMBER')
        LIMIT 1
        """,
        ([
            "tenants",
            "memberships",
            "portfolios",
            "portfolio_positions",
            "portfolio_snapshots",
            "audit_events",
            "market_data_bars",
        ], role),
    ).fetchone()
    if owned_tables is not None:
        raise ValueError(
            "runtime database role must not own or inherit ownership of OMNIVEX tables"
        )

    return role


def grant_runtime_privileges(connection: psycopg.Connection, role_name: str) -> None:
    """Grant least-privilege table access to a separate non-owner runtime role."""
    role = validate_runtime_role(connection, role_name)

    with connection.transaction():
        connection.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(connection.info.dbname),
                sql.Identifier(role),
            )
        )
        connection.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                sql.Identifier(role)
            )
        )
        connection.execute(
            sql.SQL(
                "GRANT SELECT ON TABLE tenants, memberships, portfolios, "
                "portfolio_positions, portfolio_snapshots, audit_events, market_data_bars TO {}"
            ).format(sql.Identifier(role))
        )
        connection.execute(
            sql.SQL(
                "GRANT INSERT ON TABLE portfolios, portfolio_positions, "
                "portfolio_snapshots, audit_events, market_data_bars TO {}"
            ).format(sql.Identifier(role))
        )
        connection.execute(
            sql.SQL("GRANT UPDATE ON TABLE portfolios, portfolio_positions TO {}").format(
                sql.Identifier(role)
            )
        )

def main() -> None:
    raw_url = os.getenv("OMNIVEX_DATABASE_URL", "")
    if not raw_url.strip():
        raise SystemExit("OMNIVEX_DATABASE_URL is required to run migrations")
    try:
        dsn = normalize_dsn(raw_url)
        applied = apply_migrations(dsn)
        runtime_role = os.getenv("OMNIVEX_RUNTIME_DB_ROLE", "")
        with psycopg.connect(dsn, autocommit=True) as connection:
            grant_runtime_privileges(connection, runtime_role)
    except Exception as exc:
        raise SystemExit(f"OMNIVEX migration failed: {exc}") from exc

    if applied:
        print("Applied migrations: " + ", ".join(applied))
    else:
        print("OMNIVEX schema is already up to date")


if __name__ == "__main__":
    main()
