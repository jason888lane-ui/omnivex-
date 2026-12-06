from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from omnivex.db_models import Base, Membership
from omnivex.repositories import (
    AuthorizationError,
    bootstrap_tenant,
    create_portfolio,
    get_portfolio,
    list_audit_events,
    list_portfolios,
)


def make_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return Session(engine)


def test_tenant_scoped_portfolio_reads_and_lists():
    with make_session() as session:
        tenant_a = bootstrap_tenant(session, name="Tenant A", owner_subject="alice")
        tenant_b = bootstrap_tenant(session, name="Tenant B", owner_subject="bob")
        portfolio_a = create_portfolio(
            session, tenant_id=tenant_a.id, subject="alice", name="A portfolio"
        )
        portfolio_b = create_portfolio(
            session, tenant_id=tenant_b.id, subject="bob", name="B portfolio"
        )

        assert get_portfolio(
            session, tenant_id=tenant_a.id, subject="alice", portfolio_id=portfolio_b.id
        ) is None
        assert [p.id for p in list_portfolios(
            session, tenant_id=tenant_a.id, subject="alice"
        )] == [portfolio_a.id]
        assert [p.id for p in list_portfolios(
            session, tenant_id=tenant_b.id, subject="bob"
        )] == [portfolio_b.id]


def test_inactive_or_missing_membership_denied():
    with make_session() as session:
        tenant = bootstrap_tenant(session, name="Tenant", owner_subject="owner")
        session.add(Membership(tenant_id=tenant.id, subject="former-user", role="member", active=False))
        session.commit()
        try:
            list_portfolios(session, tenant_id=tenant.id, subject="former-user")
            assert False, "inactive membership should be denied"
        except AuthorizationError:
            pass
        try:
            create_portfolio(
                session, tenant_id=tenant.id, subject="outsider", name="Forbidden"
            )
            assert False, "non-member should be denied"
        except AuthorizationError:
            pass


def test_portfolio_creation_writes_tenant_scoped_audit_event():
    with make_session() as session:
        tenant = bootstrap_tenant(session, name="Tenant", owner_subject="owner")
        portfolio = create_portfolio(
            session, tenant_id=tenant.id, subject="owner", name="Retirement"
        )
        events = list_audit_events(session, tenant_id=tenant.id, subject="owner")
        assert len(events) == 1
        assert events[0].action == "portfolio.created"
        assert events[0].resource_id == portfolio.id
        assert events[0].actor_subject == "owner"


def test_currency_validation():
    with make_session() as session:
        tenant = bootstrap_tenant(session, name="Tenant", owner_subject="owner")
        try:
            create_portfolio(
                session, tenant_id=tenant.id, subject="owner",
                name="Invalid", base_currency="USDD",
            )
            assert False, "invalid currency must be rejected"
        except ValueError:
            pass
