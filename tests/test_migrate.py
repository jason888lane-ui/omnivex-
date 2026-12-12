import pytest

from scripts.migrate import MIGRATIONS, normalize_dsn


def test_migration_runner_normalizes_sqlalchemy_psycopg_url():
    assert normalize_dsn(
        "postgresql+psycopg://user:pass@localhost/omnivex"
    ) == "postgresql://user:pass@localhost/omnivex"


def test_migration_runner_rejects_non_postgres_database():
    with pytest.raises(ValueError, match="must point to PostgreSQL"):
        normalize_dsn("sqlite:///./omnivex.db")


def test_migration_order_applies_rls_after_all_tenant_tables():
    assert MIGRATIONS == (
        "0001_initial_schema.sql",
        "0002_market_data_bars.sql",
        "0003_portfolio_positions.sql",
        "postgresql_rls.sql",
    )
