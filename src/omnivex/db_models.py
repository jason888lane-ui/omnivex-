"""Tenant-scoped SQLAlchemy persistence models."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    JSON, Numeric, String, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("tenant_id", "subject", name="uq_membership_tenant_subject"),
        Index("ix_memberships_subject_active", "subject", "active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    subject: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="member")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Portfolio(Base):
    __tablename__ = "portfolios"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_portfolio_tenant_id"),
        Index("ix_portfolios_tenant_created", "tenant_id", "created_at"),
        CheckConstraint("cash_balance >= 0", name="ck_portfolio_cash_nonnegative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    cash_balance: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class PortfolioPosition(Base):
    """Manually maintained long-only portfolio position."""

    __tablename__ = "portfolio_positions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "portfolio_id"],
            ["portfolios.tenant_id", "portfolios.id"],
            ondelete="CASCADE",
            name="fk_position_tenant_portfolio",
        ),
        UniqueConstraint(
            "tenant_id", "portfolio_id", "symbol",
            name="uq_portfolio_position_symbol",
        ),
        Index(
            "ix_positions_tenant_portfolio_symbol",
            "tenant_id", "portfolio_id", "symbol",
        ),
        CheckConstraint("quantity > 0", name="ck_position_quantity_positive"),
        CheckConstraint("average_cost > 0", name="ck_position_average_cost_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    portfolio_id: Mapped[str] = mapped_column(String(36), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    average_cost: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "portfolio_id"],
            ["portfolios.tenant_id", "portfolios.id"],
            ondelete="CASCADE",
            name="fk_snapshot_tenant_portfolio",
        ),
        Index("ix_snapshots_tenant_portfolio_time", "tenant_id", "portfolio_id", "captured_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    portfolio_id: Mapped[str] = mapped_column(String(36), nullable=False)
    net_asset_value: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    peak_value: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    cash_value: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    holdings: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_tenant_created", "tenant_id", "created_at"),
        Index("ix_audit_tenant_resource", "tenant_id", "resource_type", "resource_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    actor_subject: Mapped[str] = mapped_column(String(256), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class MarketDataBar(Base):
    """Immutable tenant-scoped OHLCV observation with explicit source provenance."""

    __tablename__ = "market_data_bars"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "source_id", "symbol", "interval", "observed_at",
            "adjustment_basis", name="uq_market_bar_source_observation",
        ),
        Index(
            "ix_market_bars_tenant_symbol_time",
            "tenant_id", "symbol", "interval", "observed_at",
        ),
        CheckConstraint(
            "high >= open AND high >= low AND high >= close AND low <= open AND low <= close",
            name="ck_market_bar_ohlc_range",
        ),
        CheckConstraint("open > 0 AND high > 0 AND low > 0 AND close > 0", name="ck_market_bar_prices_positive"),
        CheckConstraint("volume >= 0", name="ck_market_bar_volume_nonnegative"),
        CheckConstraint("interval IN ('1m', '5m', '15m', '30m', '1h', '4h', '1d', '1w', '1mo')", name="ck_market_bar_interval"),
        CheckConstraint("adjustment_basis IN ('raw', 'split_adjusted', 'dividend_adjusted', 'total_return_adjusted', 'split_and_dividend_adjusted')", name="ck_market_bar_adjustment_basis"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(String(120), nullable=False)
    source_version: Mapped[str] = mapped_column(String(80), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    interval: Mapped[str] = mapped_column(String(4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    adjustment_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    volume: Mapped[float] = mapped_column(Numeric(28, 8), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
