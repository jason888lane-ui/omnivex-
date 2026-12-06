"""Tenant-scoped persistence operations.

Every customer-data operation requires a tenant ID and verifies active membership.
The tenant ID must come from a cryptographically verified identity token, never a
request body. PostgreSQL RLS is scoped before membership lookup.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from math import isfinite
import re
from uuid import uuid4

from sqlalchemy import select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db_models import (
    AuditEvent,
    MarketDataBar,
    Membership,
    Portfolio,
    PortfolioPosition,
    PortfolioSnapshot as PortfolioSnapshotRow,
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
    session: Session, *, tenant_id: str, subject: str, name: str, base_currency: str = "USD", cash_balance: float = 0.0
) -> Portfolio:
    require_active_membership(session, tenant_id, subject)
    currency = base_currency.upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValueError("base_currency must be a three-letter currency code")
    if not isfinite(cash_balance) or cash_balance < 0:
        raise ValueError("cash_balance must be finite and non-negative")
    portfolio = Portfolio(tenant_id=tenant_id, name=name.strip(), base_currency=currency, cash_balance=Decimal(str(cash_balance)))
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
    skip_existing: bool = False,
) -> dict[str, int]:
    """Persist validated source bars and an audit event in one transaction.

    Manual ingestion rejects duplicates. Provider synchronization can skip already
    stored immutable observations, making repeated date-window syncs idempotent.
    """
    require_active_membership(session, tenant_id, subject)
    if not bars:
        raise ValueError("at least one validated market bar is required")

    # Serialize source ingestion for this tenant on PostgreSQL, then inspect existing keys.
    session.scalar(select(Tenant).where(Tenant.id == tenant_id).with_for_update())
    symbols: set[str] = set()
    normalized_bars = []
    for bar in bars:
        symbol = str(bar["symbol"]).strip().upper()
        symbols.add(symbol)
        normalized_bars.append({**bar, "symbol": symbol})

    existing_keys: set[tuple[str, str, str, str]] = set()
    if skip_existing:
        keys = [
            (
                bar["symbol"],
                bar["interval"],
                bar["timestamp"],
                bar["adjustment"],
            )
            for bar in normalized_bars
        ]
        for offset in range(0, len(keys), 200):
            rows = session.execute(
                select(
                    MarketDataBar.symbol,
                    MarketDataBar.interval,
                    MarketDataBar.observed_at,
                    MarketDataBar.adjustment_basis,
                ).where(
                    MarketDataBar.tenant_id == tenant_id,
                    MarketDataBar.source_id == source_id,
                    tuple_(
                        MarketDataBar.symbol,
                        MarketDataBar.interval,
                        MarketDataBar.observed_at,
                        MarketDataBar.adjustment_basis,
                    ).in_(keys[offset:offset + 200]),
                )
            ).all()
            for symbol, interval, observed_at, adjustment in rows:
                if observed_at.tzinfo is None or observed_at.utcoffset() is None:
                    observed_at = observed_at.replace(tzinfo=timezone.utc)
                existing_keys.add((
                    symbol,
                    interval,
                    observed_at.astimezone(timezone.utc).isoformat(),
                    adjustment,
                ))

    new_bars = []
    duplicates_skipped = 0
    for bar in normalized_bars:
        observed_at = bar["timestamp"]
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("market bar timestamp must be timezone-aware")
        key = (
            bar["symbol"],
            bar["interval"],
            observed_at.astimezone(timezone.utc).isoformat(),
            bar["adjustment"],
        )
        if skip_existing and key in existing_keys:
            duplicates_skipped += 1
            continue
        new_bars.append(bar)

    batch_id = str(uuid4())
    rows_to_add = [
        MarketDataBar(
            tenant_id=tenant_id,
            source_id=source_id,
            source_version=source_version,
            symbol=bar["symbol"],
            interval=bar["interval"],
            currency=bar["currency"],
            adjustment_basis=bar["adjustment"],
            observed_at=bar["timestamp"],
            open=Decimal(str(bar["open"])),
            high=Decimal(str(bar["high"])),
            low=Decimal(str(bar["low"])),
            close=Decimal(str(bar["close"])),
            volume=Decimal(str(bar["volume"])),
        )
        for bar in new_bars
    ]
    session.add_all(rows_to_add)
    session.add(AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action="market_data.synced" if skip_existing else "market_data.ingested",
        resource_type="market_data_batch",
        resource_id=batch_id,
        details={
            "source_id": source_id,
            "source_version": source_version,
            "observations_fetched": len(bars),
            "observations_inserted": len(rows_to_add),
            "duplicates_skipped": duplicates_skipped,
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

    return {
        "inserted": len(rows_to_add),
        "duplicates_skipped": duplicates_skipped,
    }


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



_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,19}$")


def upsert_portfolio_position(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    portfolio_id: str,
    symbol: str,
    quantity: float,
    average_cost: float,
    currency: str = "USD",
) -> PortfolioPosition:
    """Create or update a long-only position and append an audit event."""
    require_active_membership(session, tenant_id, subject)
    normalized_symbol = symbol.strip().upper()
    normalized_currency = currency.strip().upper()
    if not _SYMBOL_PATTERN.fullmatch(normalized_symbol):
        raise ValueError("symbol has an invalid format")
    if len(normalized_currency) != 3 or not normalized_currency.isalpha():
        raise ValueError("currency must be a three-letter code")
    if not isfinite(quantity) or quantity <= 0:
        raise ValueError("quantity must be finite and positive")
    if not isfinite(average_cost) or average_cost <= 0:
        raise ValueError("average_cost must be finite and positive")

    portfolio = session.scalar(
        select(Portfolio)
        .where(Portfolio.tenant_id == tenant_id, Portfolio.id == portfolio_id)
        .with_for_update()
    )
    if portfolio is None:
        raise ValueError("portfolio not found")
    if normalized_currency != portfolio.base_currency:
        raise ValueError("position currency must match the portfolio base currency")

    position = session.scalar(
        select(PortfolioPosition).where(
            PortfolioPosition.tenant_id == tenant_id,
            PortfolioPosition.portfolio_id == portfolio_id,
            PortfolioPosition.symbol == normalized_symbol,
        )
    )
    action = "position.created"
    if position is None:
        position = PortfolioPosition(
            tenant_id=tenant_id,
            portfolio_id=portfolio_id,
            symbol=normalized_symbol,
            quantity=Decimal(str(quantity)),
            average_cost=Decimal(str(average_cost)),
            currency=normalized_currency,
        )
        session.add(position)
    else:
        action = "position.updated"
        position.quantity = Decimal(str(quantity))
        position.average_cost = Decimal(str(average_cost))
        position.currency = normalized_currency

    session.flush()
    session.add(AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action=action,
        resource_type="portfolio_position",
        resource_id=position.id,
        details={
            "portfolio_id": portfolio_id,
            "symbol": normalized_symbol,
            "quantity": str(quantity),
            "average_cost": str(average_cost),
            "currency": normalized_currency,
        },
    ))
    session.commit()
    set_tenant_context(session, tenant_id)
    session.refresh(position)
    return position


def list_portfolio_positions(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    portfolio_id: str,
) -> list[PortfolioPosition]:
    """List only positions belonging to a verified tenant portfolio."""
    require_active_membership(session, tenant_id, subject)
    portfolio = session.scalar(
        select(Portfolio).where(
            Portfolio.tenant_id == tenant_id,
            Portfolio.id == portfolio_id,
        )
    )
    if portfolio is None:
        raise ValueError("portfolio not found")
    return list(session.scalars(
        select(PortfolioPosition)
        .where(
            PortfolioPosition.tenant_id == tenant_id,
            PortfolioPosition.portfolio_id == portfolio_id,
        )
        .order_by(PortfolioPosition.symbol)
    ))


def calculate_portfolio_valuation(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    portfolio_id: str,
    now: datetime | None = None,
    max_price_age_seconds: int = 432000,
) -> dict:
    """Mark positions to the latest stored daily bar; never invent missing prices."""
    require_active_membership(session, tenant_id, subject)
    if max_price_age_seconds < 1:
        raise ValueError("max_price_age_seconds must be positive")
    portfolio = session.scalar(
        select(Portfolio).where(
            Portfolio.tenant_id == tenant_id,
            Portfolio.id == portfolio_id,
        )
    )
    if portfolio is None:
        raise ValueError("portfolio not found")

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("valuation time must be timezone-aware")

    positions = list(session.scalars(
        select(PortfolioPosition)
        .where(
            PortfolioPosition.tenant_id == tenant_id,
            PortfolioPosition.portfolio_id == portfolio_id,
        )
        .order_by(PortfolioPosition.symbol)
    ))

    priced: list[dict] = []
    missing_symbols: list[str] = []
    stale_symbols: list[str] = []
    market_value_total = Decimal("0")
    pnl_total = Decimal("0")

    for position in positions:
        bar = session.scalar(
            select(MarketDataBar)
            .where(
                MarketDataBar.tenant_id == tenant_id,
                MarketDataBar.symbol == position.symbol,
                MarketDataBar.interval == "1d",
                MarketDataBar.currency == position.currency,
                MarketDataBar.adjustment_basis == "raw",
            )
            .order_by(MarketDataBar.observed_at.desc(), MarketDataBar.ingested_at.desc())
            .limit(1)
        )
        if bar is None:
            missing_symbols.append(position.symbol)
            priced.append({
                "symbol": position.symbol,
                "quantity": float(position.quantity),
                "average_cost": float(position.average_cost),
                "currency": position.currency,
                "price": None,
                "market_value": None,
                "cost_basis": None,
                "unrealized_pnl": None,
                "price_as_of": None,
                "price_age_seconds": None,
                "data_status": "missing",
                "weight": None,
            })
            continue

        observed_at = bar.observed_at
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            observed_at = observed_at.replace(tzinfo=timezone.utc)
        age_seconds = max((now.astimezone(timezone.utc) - observed_at.astimezone(timezone.utc)).total_seconds(), 0.0)
        stale = age_seconds > max_price_age_seconds
        if stale:
            stale_symbols.append(position.symbol)

        price = Decimal(bar.close)
        quantity = Decimal(position.quantity)
        cost_basis = quantity * Decimal(position.average_cost)
        market_value = quantity * price
        pnl = market_value - cost_basis
        market_value_total += market_value
        pnl_total += pnl
        priced.append({
            "symbol": position.symbol,
            "quantity": float(quantity),
            "average_cost": float(position.average_cost),
            "currency": position.currency,
            "price": float(price),
            "market_value": float(market_value),
            "cost_basis": float(cost_basis),
            "unrealized_pnl": float(pnl),
            "price_as_of": observed_at.isoformat(),
            "price_age_seconds": age_seconds,
            "data_status": "stale" if stale else "fresh",
            "source_id": bar.source_id,
            "adjustment_basis": bar.adjustment_basis,
            "weight": None,
        })

    cash = Decimal(portfolio.cash_balance)
    total_value = cash + market_value_total
    valuation_complete = not missing_symbols
    data_fresh = not stale_symbols and valuation_complete

    if valuation_complete and total_value > 0:
        for item in priced:
            item["weight"] = item["market_value"] / float(total_value)
        cash_weight = float(cash / total_value)
    else:
        cash_weight = None

    return {
        "portfolio_id": portfolio.id,
        "base_currency": portfolio.base_currency,
        "cash_balance": float(cash),
        "market_value": float(market_value_total),
        "total_value": float(total_value),
        "unrealized_pnl": float(pnl_total) if valuation_complete else None,
        "valuation_complete": valuation_complete,
        "data_fresh": data_fresh,
        "missing_symbols": missing_symbols,
        "stale_symbols": stale_symbols,
        "cash_weight": cash_weight,
        "positions": priced,
        "valuation_as_of": now.astimezone(timezone.utc).isoformat(),
    }


def get_portfolio_price_history(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    portfolio_id: str,
    limit: int = 504,
    minimum_observations: int = 252,
) -> dict:
    """Return aligned split-and-dividend-adjusted daily histories from one source."""
    require_active_membership(session, tenant_id, subject)
    if not 252 <= limit <= 2000:
        raise ValueError("history limit must be between 252 and 2000")
    if minimum_observations < 252 or minimum_observations > limit:
        raise ValueError("minimum observations must be between 252 and the history limit")

    portfolio = session.scalar(
        select(Portfolio).where(
            Portfolio.tenant_id == tenant_id,
            Portfolio.id == portfolio_id,
        )
    )
    if portfolio is None:
        raise ValueError("portfolio not found")

    positions = list(session.scalars(
        select(PortfolioPosition)
        .where(
            PortfolioPosition.tenant_id == tenant_id,
            PortfolioPosition.portfolio_id == portfolio_id,
        )
        .order_by(PortfolioPosition.symbol)
    ))
    if not positions:
        raise ValueError("portfolio has no positions")

    histories: dict[str, dict[str, float]] = {}
    source_ids: set[str] = set()
    for position in positions:
        source_id = session.scalar(
            select(MarketDataBar.source_id)
            .where(
                MarketDataBar.tenant_id == tenant_id,
                MarketDataBar.symbol == position.symbol,
                MarketDataBar.interval == "1d",
                MarketDataBar.currency == position.currency,
                MarketDataBar.adjustment_basis == "split_and_dividend_adjusted",
            )
            .order_by(MarketDataBar.observed_at.desc(), MarketDataBar.ingested_at.desc())
            .limit(1)
        )
        if source_id is None:
            raise ValueError(f"{position.symbol} has no raw daily market data")
        source_ids.add(source_id)

        rows = session.execute(
            select(MarketDataBar.observed_at, MarketDataBar.close)
            .where(
                MarketDataBar.tenant_id == tenant_id,
                MarketDataBar.source_id == source_id,
                MarketDataBar.symbol == position.symbol,
                MarketDataBar.interval == "1d",
                MarketDataBar.currency == position.currency,
                MarketDataBar.adjustment_basis == "split_and_dividend_adjusted",
            )
            .order_by(MarketDataBar.observed_at.desc(), MarketDataBar.ingested_at.desc())
            .limit(limit)
        ).all()
        values: dict[str, float] = {}
        for observed_at, close in rows:
            if observed_at.tzinfo is None or observed_at.utcoffset() is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            key = observed_at.astimezone(timezone.utc).isoformat()
            values.setdefault(key, float(close))
        if len(values) < minimum_observations:
            raise ValueError(
                f"{position.symbol} has fewer than {minimum_observations} raw daily prices"
            )
        histories[position.symbol] = values

    if len(source_ids) != 1:
        raise ValueError("all portfolio symbols must use the same market-data source")

    common_timestamps = set.intersection(
        *(set(values) for values in histories.values())
    )
    timestamps = sorted(common_timestamps)
    if len(timestamps) < minimum_observations:
        raise ValueError(
            f"only {len(timestamps)} aligned daily observations; "
            f"{minimum_observations} are required"
        )
    latest_history_time = datetime.fromisoformat(timestamps[-1])
    history_age = (datetime.now(timezone.utc) - latest_history_time).total_seconds()
    if history_age > 432000:
        raise ValueError("adjusted daily market history is stale; sync prices before requesting recommendations")

    prices = {
        symbol: [values[timestamp] for timestamp in timestamps]
        for symbol, values in histories.items()
    }
    return {
        "prices": prices,
        "timestamps": timestamps,
        "observations": len(timestamps),
        "start": timestamps[0],
        "end": timestamps[-1],
        "symbols": sorted(prices),
        "source_id": next(iter(source_ids)),
    }


def record_agent_recommendation(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    portfolio_id: str,
    source_id: str,
    history_observations: int,
    history_start: str,
    history_end: str,
    recommendation: dict,
    snapshot_id: str,
    risk_decision: dict,
) -> str:
    """Append an audit record for a generated research recommendation."""
    require_active_membership(session, tenant_id, subject)
    optimization = recommendation["optimization"]
    event = AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action="agent.recommendation.generated",
        resource_type="portfolio_recommendation",
        resource_id=portfolio_id,
        details={
            "strategy": recommendation["strategy"],
            "source_id": source_id,
            "history_observations": history_observations,
            "history_start": history_start,
            "history_end": history_end,
            "recommended_weights": recommendation["recommended_weights"],
            "recommended_cash_weight": recommendation["recommended_cash_weight"],
            "expected_return": optimization["expected_return"],
            "volatility": optimization["volatility"],
            "risk_aversion": recommendation["constraints"]["risk_aversion"],
            "optimizer_converged": optimization["converged"],
            "snapshot_id": snapshot_id,
            "sentinel": risk_decision,
        },
    )
    session.add(event)
    session.commit()
    return event.id



def record_portfolio_snapshot(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    portfolio_id: str,
    valuation: dict,
) -> dict:
    """Persist a tenant-scoped valuation snapshot and rolling high-water mark."""
    require_active_membership(session, tenant_id, subject)
    if not valuation.get("valuation_complete") or not valuation.get("data_fresh"):
        raise ValueError("only complete and fresh portfolio valuations can be snapshotted")

    portfolio = session.scalar(
        select(Portfolio).where(
            Portfolio.tenant_id == tenant_id,
            Portfolio.id == portfolio_id,
        )
    )
    if portfolio is None:
        raise ValueError("portfolio not found")

    previous_peak = session.scalar(
        select(PortfolioSnapshotRow.peak_value)
        .where(
            PortfolioSnapshotRow.tenant_id == tenant_id,
            PortfolioSnapshotRow.portfolio_id == portfolio_id,
        )
        .order_by(PortfolioSnapshotRow.captured_at.desc())
        .limit(1)
    )
    net_asset_value = Decimal(str(valuation["total_value"]))
    peak_value = max(
        net_asset_value,
        Decimal(previous_peak) if previous_peak is not None else net_asset_value,
    )
    holdings = {
        item["symbol"]: float(item["market_value"])
        for item in valuation["positions"]
        if item["market_value"] is not None
    }
    snapshot = PortfolioSnapshotRow(
        tenant_id=tenant_id,
        portfolio_id=portfolio_id,
        net_asset_value=net_asset_value,
        peak_value=peak_value,
        cash_value=Decimal(str(valuation["cash_balance"])),
        holdings=holdings,
    )
    session.add(snapshot)
    session.flush()
    session.add(AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action="portfolio.snapshot.recorded",
        resource_type="portfolio_snapshot",
        resource_id=snapshot.id,
        details={
            "portfolio_id": portfolio_id,
            "net_asset_value": str(net_asset_value),
            "peak_value": str(peak_value),
            "holdings": holdings,
        },
    ))
    session.commit()
    return {
        "snapshot_id": snapshot.id,
        "peak_value": float(peak_value),
        "net_asset_value": float(net_asset_value),
    }


def record_merkle_anchor_event(
    session: Session,
    *,
    tenant_id: str,
    subject: str,
    root: str,
    anchor: dict,
) -> str:
    """Audit an external root anchor after the anchored snapshot is written."""
    require_active_membership(session, tenant_id, subject)
    event = AuditEvent(
        tenant_id=tenant_id,
        actor_subject=subject,
        action="audit.merkle.anchored",
        resource_type="audit_merkle_root",
        resource_id=root,
        details=anchor,
    )
    session.add(event)
    session.commit()
    return event.id
