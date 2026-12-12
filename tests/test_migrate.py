import pytest

from scripts.migrate import MIGRATIONS, normalize_dsn, validate_runtime_role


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



class FakeResult:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, role_info=(False, False, True), privileged=None, owned=None):
        self.role_info = role_info
        self.privileged = privileged
        self.owned = owned
        self.calls = 0

    def execute(self, query, params=None):
        self.calls += 1
        if self.calls == 1:
            return FakeResult(self.role_info)
        if self.calls == 2:
            return FakeResult(self.privileged)
        return FakeResult(self.owned)


def test_runtime_role_must_be_login_nonprivileged_and_nonowner():
    role = validate_runtime_role(FakeConnection(), "omnivex_app")
    assert role == "omnivex_app"


def test_runtime_role_rejects_superuser_or_bypassrls():
    with pytest.raises(ValueError, match="SUPERUSER or BYPASSRLS"):
        validate_runtime_role(FakeConnection(role_info=(True, False, True)), "omnivex_app")


def test_runtime_role_rejects_inherited_privileged_role():
    with pytest.raises(ValueError, match="member of SUPERUSER or BYPASSRLS"):
        validate_runtime_role(
            FakeConnection(privileged=("cloudsqlsuperuser",)),
            "omnivex_app",
        )


def test_runtime_role_rejects_table_ownership():
    with pytest.raises(ValueError, match="must not own or inherit ownership"):
        validate_runtime_role(
            FakeConnection(owned=("portfolios",)),
            "omnivex_app",
        )
