"""Tenant-scoped persistence operations.

Every customer-data operation requires a tenant ID and verifies active membership.
The tenant ID must come from a cryptographically verified identity token, never a
request body. PostgreSQL RLS is scoped before membership lookup.
"""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .db_models import AuditEvent, Membership, Portfolio, Tenant, new_id


class AuthorizationError(PermissionError):
    """The subject is not an active member of the requested tenant."""


def set_tenant_context(session: Session, tenant_id: str) -> None:
    """Set transaction-local PostgreSQL RLS scope from verified JWT tenant context."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(
            text("SELECT set_config('omnivex.tenant_id', :tenant_id, true)"),
            {"tenant_id": tenant_id},
        )


def require_active_membership(session: Session, tenant_id: str, subject: str) -> Membership:
    set_tenant_context(session, tenant_id)
    membership = session.scalar(
        select(Membership).where(
            Membership.tenant_id == tenant_id,
            Membership.subject == subject,
            Membership.active.is_(True),
        )
    )
    if membership is None:
        raise AuthorizationError("Active tenant membership required")
    return membership


def bootstrap_tenant(
    session: Session, *, name: str, owner_subject: str
) -> Tenant:
    """Trusted provisioning operation; never expose as public self-service."""
    tenant_id = new_id()
    set_tenant_context(session, tenant_id)
    tenant = Tenant(id=tenant_id, name=name)
    session.add(tenant)
    session.flush()
    session.add(Membership(tenant_id=tenant.id, subject=owner_subject, role="owner", active=True))
    session.commit()
    set_tenant_context(session, tenant_id)
    session.refresh(tenant)
    return tenant


def create_portfolio(
    session: Session, *, tenant_id: str, subject: str, name: str, base_currency: str = "USD"
) -> Portfolio:
    require_active_membership(session, tenant_id, subject)
    currency = base_currency.upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValueError("base_currency must be a three-letter currency code")
    portfolio = Portfolio(tenant_id=tenant_id, name=name.strip(), base_currency=currency)
    if not portfolio.name:
        raise ValueError("portfolio name is required")
    session.add(portfolio)
    session.flush()
    session.add(AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action="portfolio.created",
        resource_type="portfolio",
        resource_id=portfolio.id,
        details={"name": portfolio.name, "base_currency": currency},
    ))
    session.commit()
    set_tenant_context(session, tenant_id)
    session.refresh(portfolio)
    return portfolio


def get_portfolio(
    session: Session, *, tenant_id: str, subject: str, portfolio_id: str
) -> Portfolio | None:
    require_active_membership(session, tenant_id, subject)
    return session.scalar(
        select(Portfolio).where(
            Portfolio.tenant_id == tenant_id,
            Portfolio.id == portfolio_id,
        )
    )


def list_portfolios(session: Session, *, tenant_id: str, subject: str) -> list[Portfolio]:
    require_active_membership(session, tenant_id, subject)
    return list(session.scalars(
        select(Portfolio)
        .where(Portfolio.tenant_id == tenant_id)
        .order_by(Portfolio.created_at, Portfolio.id)
    ))


def list_audit_events(
    session: Session, *, tenant_id: str, subject: str, limit: int = 100
) -> list[AuditEvent]:
    require_active_membership(session, tenant_id, subject)
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    return list(session.scalars(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tenant_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(limit)
    ))
