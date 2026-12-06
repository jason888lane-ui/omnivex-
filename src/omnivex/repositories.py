"""Tenant-scoped persistence operations.

Every customer-data operation requires a tenant ID and verifies active membership.
The tenant ID must come from a cryptographically verified identity token, never a
request body. PostgreSQL RLS is scoped before membership lookup.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db_models import (
    AuditEvent,
    MarketDataBar,
    Membership,
    Portfolio,
    Tenant,
    new_id,
)


class AuthorizationError(PermissionError):
    """The subject is not an active member of the requested tenant."""


class DuplicateMarketDataError(ValueError):
    """A source observation already exists for this tenant."""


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


def store_market_data_bars(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    source_id: str,
    source_version: str,
    bars: list[dict],
) -> int:
    """Persist validated source bars and an audit event in one transaction.

    A unique source-observation constraint rejects duplicate ingestion rather than
    silently overwriting historical observations.
    """
    require_active_membership(session, tenant_id, subject)
    if not bars:
        raise ValueError("at least one validated market bar is required")

    batch_id = str(uuid4())
    rows = []
    symbols: set[str] = set()
    for bar in bars:
        symbol = str(bar["symbol"]).strip().upper()
        symbols.add(symbol)
        rows.append(MarketDataBar(
            tenant_id=tenant_id,
            source_id=source_id,
            source_version=source_version,
            symbol=symbol,
            interval=bar["interval"],
            currency=bar["currency"],
            adjustment_basis=bar["adjustment"],
            observed_at=bar["timestamp"],
            open=Decimal(str(bar["open"])),
            high=Decimal(str(bar["high"])),
            low=Decimal(str(bar["low"])),
            close=Decimal(str(bar["close"])),
            volume=Decimal(str(bar["volume"])),
        ))

    session.add_all(rows)
    session.add(AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action="market_data.ingested",
        resource_type="market_data_batch",
        resource_id=batch_id,
        details={
            "source_id": source_id,
            "source_version": source_version,
            "observations": len(rows),
            "symbols": sorted(symbols),
        },
    ))
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateMarketDataError(
            "one or more market observations already exist for this tenant and source"
        ) from exc

    return len(rows)


def list_market_data_bars(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    symbol: str,
    interval: str = "1d",
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 500,
) -> list[MarketDataBar]:
    """Read persisted bars only within the verified tenant context."""
    require_active_membership(session, tenant_id, subject)
    if not 1 <= limit <= 5000:
        raise ValueError("limit must be between 1 and 5000")
    if start is not None and start.tzinfo is None:
        raise ValueError("start must be timezone-aware")
    if end is not None and end.tzinfo is None:
        raise ValueError("end must be timezone-aware")
    if start is not None and end is not None and start >= end:
        raise ValueError("start must be earlier than end")

    statement = select(MarketDataBar).where(
        MarketDataBar.tenant_id == tenant_id,
        MarketDataBar.symbol == symbol.strip().upper(),
        MarketDataBar.interval == interval,
    )
    if start is not None:
        statement = statement.where(MarketDataBar.observed_at >= start)
    if end is not None:
        statement = statement.where(MarketDataBar.observed_at < end)

    return list(session.scalars(
        statement.order_by(MarketDataBar.observed_at.asc()).limit(limit)
    ))
