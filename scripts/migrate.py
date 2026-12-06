"""Apply the ordered PostgreSQL schema and RLS SQL migrations."""
from __future__ import annotations

import os
from pathlib import Path

import psycopg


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


def main() -> None:
    raw_url = os.getenv("OMNIVEX_DATABASE_URL", "")
    if not raw_url.strip():
        raise SystemExit("OMNIVEX_DATABASE_URL is required to run migrations")
    try:
        dsn = normalize_dsn(raw_url)
        applied = apply_migrations(dsn)
    except Exception as exc:
        raise SystemExit(f"OMNIVEX migration failed: {exc}") from exc

    if applied:
        print("Applied migrations: " + ", ".join(applied))
    else:
        print("OMNIVEX schema is already up to date")


if __name__ == "__main__":
    main()
