"""Tenant-scoped persistence operations.

Every customer-data operation requires a tenant ID and verifies active membership.
No repository function accepts tenant scope from an untrusted request body.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db_models import AuditEvent, Membership, Portfolio, Tenant


class AuthorizationError(PermissionError):
    """The subject is not an active member of the requested tenant."""


def require_active_membership(session: Session, tenant_id: str, subject: str) -> Membership:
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
    """Trusted operator-only bootstrap. Never expose this as public self-service."""
    tenant = Tenant(name=name)
    session.add(tenant)
    session.flush()
    session.add(Membership(tenant_id=tenant.id, subject=owner_subject, role="owner", active=True))
    session.commit()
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
