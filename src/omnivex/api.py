"""Read-only research and tenant-scoped portfolio API. Trading is disabled."""
from datetime import datetime
import os

from dotenv import load_dotenv

load_dotenv()
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import __version__
from .analytics import analyze_portfolio
from .agents import aggressive_allocation, build_historical_recommendation, passive_allocation
from .auth import Principal, get_current_principal
from .backtest import backtest_result_dict, run_fixed_allocation_backtest
from .database import get_session
from .market_data import validate_market_batch
from .models import Allocation, PortfolioSnapshot
from .merkle import audit_event_payload, build_merkle_proofs
from .merkle_anchor import AnchorNotConfiguredError, AnchorWriteError, GCSMerkleAnchor
from .optimizer import optimize_mean_variance, optimization_result_dict
from .providers.alpaca import (
    AlpacaMarketDataClient,
    MarketDataProviderError,
    ProviderNotConfiguredError,
)
from .repositories import (
    AuthorizationError,
    DuplicateMarketDataError,
    calculate_portfolio_valuation,
    create_portfolio,
    get_portfolio_price_history,
    list_audit_events,
    list_portfolio_positions,
    list_market_data_bars,
    list_portfolios,
    record_agent_recommendation,
    record_merkle_anchor_event,
    record_portfolio_snapshot,
    require_active_membership,
    store_market_data_bars,
    upsert_portfolio_position,
)
from .risk import DEFAULT_LIMITS, evaluate_allocation
from .stress import run_stress_scenarios
from .walk_forward import run_walk_forward_forecast

app = FastAPI(
    title="OMNIVEX",
    version=__version__,
    description="Authenticated quantitative research API. Live trading is disabled.",
)

_allowed_origins = [
    origin.strip()
    for origin in os.getenv("OMNIVEX_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if "*" in _allowed_origins:
    raise RuntimeError("OMNIVEX_CORS_ORIGINS must not contain a wildcard")
if _allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
        max_age=600,
    )


class AnalyticsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prices: dict[str, Annotated[list[float], Field(min_length=3, max_length=5000)]] = Field(min_length=1, max_length=30)
    weights: dict[str, float] = Field(min_length=1, max_length=30)
    cash_weight: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    annual_risk_free_rate: float = Field(default=0.0, ge=-0.99, le=1.0, allow_inf_nan=False)


class StressTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weights: dict[str, Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]] = Field(min_length=1, max_length=30)
    cash_weight: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    initial_nav: float = Field(default=100000.0, gt=0, allow_inf_nan=False)
    scenarios: dict[str, dict[str, Annotated[float, Field(gt=-1, le=5, allow_inf_nan=False)]]] | None = Field(default=None, max_length=20)


class WalkForwardForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prices: dict[str, Annotated[list[float], Field(min_length=3, max_length=5000)]] = Field(min_length=1, max_length=30)
    method: Literal["historical_mean", "ewma"] = "historical_mean"
    training_window: int = Field(default=252, ge=20, le=1000)
    test_window: int = Field(default=21, ge=5, le=252)
    ewma_decay: float = Field(default=0.94, gt=0.5, lt=1.0, allow_inf_nan=False)


class PortfolioWalkForwardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["historical_mean", "ewma"] = "historical_mean"
    training_window: int = Field(default=252, ge=20, le=1000)
    test_window: int = Field(default=21, ge=5, le=252)
    ewma_decay: float = Field(default=0.94, gt=0.5, lt=1.0, allow_inf_nan=False)


class OptimizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_returns: dict[str, Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=1, max_length=30)
    covariance: dict[str, dict[str, Annotated[float, Field(allow_inf_nan=False)]]] = Field(min_length=1, max_length=30)
    risk_aversion: float = Field(default=2.0, gt=0, le=100, allow_inf_nan=False)
    max_asset_weight: float = Field(default=0.40, gt=0, le=1, allow_inf_nan=False)
    min_cash_weight: float = Field(default=0.05, ge=0, lt=1, allow_inf_nan=False)
    annual_risk_free_rate: float = Field(default=0.0, gt=-0.99, le=1.0, allow_inf_nan=False)
    max_iterations: int = Field(default=10000, ge=1, le=50000)


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_returns: dict[str, Annotated[list[float], Field(min_length=2, max_length=5000)]] = Field(min_length=1, max_length=30)
    target_weights: dict[str, Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=1, max_length=30)
    cash_weight: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    cash_returns: Annotated[list[float], Field(min_length=2, max_length=5000)] | None = None
    initial_capital: float = Field(default=100000.0, gt=0, allow_inf_nan=False)
    rebalance_every: int = Field(default=20, ge=1, le=5000)
    transaction_cost_bps: float = Field(default=5.0, ge=0, le=5000, allow_inf_nan=False)
    slippage_bps: float = Field(default=2.0, ge=0, le=5000, allow_inf_nan=False)
    periods_per_year: int = Field(default=252, ge=1, le=366)


class MarketBarInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=20)
    timestamp: datetime
    interval: str = Field(default="1d", min_length=1, max_length=4)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    adjustment: Literal["raw", "split_adjusted", "dividend_adjusted", "total_return_adjusted", "split_and_dividend_adjusted"] = "raw"
    open: float = Field(gt=0, allow_inf_nan=False)
    high: float = Field(gt=0, allow_inf_nan=False)
    low: float = Field(gt=0, allow_inf_nan=False)
    close: float = Field(gt=0, allow_inf_nan=False)
    volume: float = Field(ge=0, allow_inf_nan=False)


class MarketDataValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=120)
    source_version: str = Field(min_length=1, max_length=80)
    bars: list[MarketBarInput] = Field(min_length=1, max_length=5000)
    max_age_seconds: int = Field(default=300, ge=1, le=86400)


class PortfolioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    base_currency: str = Field(default="USD", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    cash_balance: float = Field(default=0.0, ge=0, allow_inf_nan=False)


class PositionUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: float = Field(gt=0, allow_inf_nan=False)
    average_cost: float = Field(gt=0, allow_inf_nan=False)
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")


def get_authorized_principal(
    principal: Principal = Depends(get_current_principal),
    session: Session = Depends(get_session),
) -> Principal:
    """Require a live database membership after JWT verification."""
    try:
        require_active_membership(session, principal.tenant_id, principal.subject)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail="Active tenant membership required") from exc
    return principal


@app.get("/health/live")
def liveness() -> dict[str, str]:
    """Process liveness probe; does not depend on external services."""
    return {"system": "OMNIVEX", "status": "alive", "execution": "disabled"}


@app.get("/health/ready")
@app.get("/health")
def readiness(session: Session = Depends(get_session)) -> dict[str, str]:
    """Readiness probe that verifies the configured database is reachable."""
    try:
        session.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    return {
        "system": "OMNIVEX",
        "status": "healthy",
        "database": "connected",
        "execution": "disabled",
    }


@app.get("/strategies")
def strategies() -> dict[str, Allocation]:
    """Public strategy specifications contain no customer portfolio data."""
    return {
        "aggressive": aggressive_allocation(),
        "passive": passive_allocation(),
    }


@app.get("/v1/me")
def me(principal: Principal = Depends(get_authorized_principal)) -> dict[str, str]:
    """Return verified identity and tenant context, never credentials."""
    return {"subject": principal.subject, "tenant_id": principal.tenant_id}


@app.get("/v1/portfolios")
def portfolios(
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """List only portfolios owned by the caller's verified tenant."""
    rows = list_portfolios(session, tenant_id=principal.tenant_id, subject=principal.subject)
    return [
        {
            "id": row.id,
            "name": row.name,
            "base_currency": row.base_currency,
            "cash_balance": float(row.cash_balance),
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]


@app.post("/v1/portfolios", status_code=status.HTTP_201_CREATED)
def create_portfolio_route(
    request: PortfolioCreate,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Create a tenant-scoped portfolio and append an audit event."""
    try:
        row = create_portfolio(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            name=request.name,
            base_currency=request.base_currency,
            cash_balance=request.cash_balance,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "id": row.id,
        "name": row.name,
        "base_currency": row.base_currency,
        "cash_balance": float(row.cash_balance),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }




@app.get("/v1/portfolios/{portfolio_id}/recommendations/{strategy}")
def portfolio_agent_recommendation(
    portfolio_id: str,
    strategy: Literal["aggressive", "passive"],
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Generate a historical-data research allocation; never submits orders."""
    try:
        valuation = calculate_portfolio_valuation(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            portfolio_id=portfolio_id,
        )
        if not valuation["valuation_complete"]:
            raise HTTPException(
                status_code=409,
                detail="Portfolio valuation is incomplete; sync raw daily prices first.",
            )
        if not valuation["data_fresh"]:
            raise HTTPException(
                status_code=409,
                detail="Portfolio contains stale market data; sync raw daily prices first.",
            )
        history = get_portfolio_price_history(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            portfolio_id=portfolio_id,
            limit=504,
            minimum_observations=252,
        )
        current_weights = {
            item["symbol"]: item["weight"]
            for item in valuation["positions"]
        }
        if any(weight is None for weight in current_weights.values()):
            raise ValueError("current portfolio weights are unavailable")
        recommendation = build_historical_recommendation(
            history["prices"],
            current_weights,
            cash_weight=valuation["cash_weight"],
            strategy=strategy,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        status_code = 404 if str(exc) == "portfolio not found" else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    snapshot_record = record_portfolio_snapshot(
        session,
        tenant_id=principal.tenant_id,
        subject=principal.subject,
        portfolio_id=portfolio_id,
        valuation=valuation,
    )
    portfolio_snapshot = PortfolioSnapshot(
        portfolio_id=portfolio_id,
        net_asset_value=valuation["total_value"],
        peak_value=snapshot_record["peak_value"],
        cash_value=valuation["cash_balance"],
        holdings={
            item["symbol"]: item["market_value"]
            for item in valuation["positions"]
        },
    )
    proposed_allocation = Allocation(
        strategy=strategy,
        weights=recommendation["recommended_weights"],
        cash_weight=recommendation["recommended_cash_weight"],
        rationale=f"{strategy} historical mean-variance research allocation",
    )
    risk_decision = evaluate_allocation(
        proposed_allocation,
        portfolio_snapshot,
        DEFAULT_LIMITS,
        current_weights={**current_weights, "__cash__": valuation["cash_weight"]},
        optimizer_converged=recommendation["optimization"]["converged"],
    )
    risk_payload = risk_decision.model_dump()
    recommendation["sentinel"] = risk_payload
    audit_event_id = record_agent_recommendation(
        session,
        tenant_id=principal.tenant_id,
        subject=principal.subject,
        portfolio_id=portfolio_id,
        source_id=history["source_id"],
        history_observations=history["observations"],
        history_start=history["start"],
        history_end=history["end"],
        recommendation=recommendation,
        snapshot_id=snapshot_record["snapshot_id"],
        risk_decision=risk_payload,
    )
    return {
        "tenant_id": principal.tenant_id,
        "portfolio_id": portfolio_id,
        "snapshot_id": snapshot_record["snapshot_id"],
        "risk_decision": risk_payload,
        "audit_event_id": audit_event_id,
        "source_id": history["source_id"],
        "history": {
            "observations": history["observations"],
            "start": history["start"],
            "end": history["end"],
            "symbols": history["symbols"],
        },
        "recommendation": recommendation,
        "execution": "disabled",
    }


@app.get("/v1/portfolios/{portfolio_id}/positions")
def portfolio_positions(
    portfolio_id: str,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """List manually maintained positions for a tenant-owned portfolio."""
    try:
        rows = list_portfolio_positions(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            portfolio_id=portfolio_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        {
            "id": row.id,
            "symbol": row.symbol,
            "quantity": float(row.quantity),
            "average_cost": float(row.average_cost),
            "currency": row.currency,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]


@app.put("/v1/portfolios/{portfolio_id}/positions/{symbol}")
def save_portfolio_position(
    portfolio_id: str,
    symbol: str,
    request: PositionUpsert,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Create or update a long-only position and append an audit event."""
    try:
        row = upsert_portfolio_position(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            portfolio_id=portfolio_id,
            symbol=symbol,
            quantity=request.quantity,
            average_cost=request.average_cost,
            currency=request.currency,
        )
    except ValueError as exc:
        status_code = 404 if str(exc) == "portfolio not found" else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "id": row.id,
        "portfolio_id": row.portfolio_id,
        "symbol": row.symbol,
        "quantity": float(row.quantity),
        "average_cost": float(row.average_cost),
        "currency": row.currency,
        "updated_at": row.updated_at,
    }


@app.get("/v1/portfolios/{portfolio_id}/valuation")
def portfolio_valuation(
    portfolio_id: str,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Value positions from the latest stored daily bars; missing prices stay missing."""
    try:
        valuation = calculate_portfolio_valuation(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            portfolio_id=portfolio_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404 if str(exc) == "portfolio not found" else 422, detail=str(exc)) from exc
    return {"tenant_id": principal.tenant_id, **valuation}


@app.get("/v1/audit")
def audit_events(
    limit: int = 100,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Read tenant-scoped audit history; no mutation endpoint is exposed."""
    try:
        rows = list_audit_events(
            session, tenant_id=principal.tenant_id, subject=principal.subject, limit=limit
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return [
        {
            "id": row.id,
            "actor_subject": row.actor_subject,
            "action": row.action,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "details": row.details,
            "created_at": row.created_at,
        }
        for row in rows
    ]



@app.get("/v1/audit/merkle")
def audit_merkle_root(
    limit: int = 500,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Return a Merkle root for the latest bounded tenant audit snapshot."""
    try:
        rows = list_audit_events(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    events = [audit_event_payload(row) for row in reversed(rows)]
    root, leaves, _ = build_merkle_proofs(events)
    return {
        "algorithm": "SHA-256",
        "version": "omnivex:audit:v1",
        "root": root,
        "leaf_count": len(leaves),
        "scope": "latest_n_events_for_authenticated_tenant",
        "limit": limit,
        "ordering": "created_at_ascending_then_id_ascending",
        "first_event_id": events[0]["id"] if events else None,
        "last_event_id": events[-1]["id"] if events else None,
        "externally_anchored": False,
    }



@app.post("/v1/audit/merkle/anchor")
def anchor_audit_merkle_root(
    limit: int = 500,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Anchor a bounded tenant Merkle snapshot to create-only Cloud Storage."""
    membership = require_active_membership(
        session, principal.tenant_id, principal.subject
    )
    if membership.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Tenant owner or admin role is required to anchor audit roots",
        )
    try:
        rows = list_audit_events(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    events = [audit_event_payload(row) for row in reversed(rows)]
    root, leaves, _ = build_merkle_proofs(events)
    root_record = {
        "algorithm": "SHA-256",
        "version": "omnivex:audit:v1",
        "tenant_id": principal.tenant_id,
        "root": root,
        "leaf_count": len(leaves),
        "scope": "latest_n_events_for_authenticated_tenant",
        "limit": limit,
        "ordering": "created_at_ascending_then_id_ascending",
        "first_event_id": events[0]["id"] if events else None,
        "last_event_id": events[-1]["id"] if events else None,
    }
    try:
        anchor = GCSMerkleAnchor.from_env()
    except AnchorNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        anchor_result = anchor.write_root(root_record)
    except AnchorWriteError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    audit_event_id = record_merkle_anchor_event(
        session,
        tenant_id=principal.tenant_id,
        subject=principal.subject,
        root=root,
        anchor=anchor_result,
    )
    return {
        **root_record,
        "anchor": anchor_result,
        "audit_event_id": audit_event_id,
        "externally_anchored": True,
    }


@app.get("/v1/audit/{event_id}/proof")
def audit_event_merkle_proof(
    event_id: str,
    limit: int = 500,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Return an inclusion proof for an event in the latest bounded audit snapshot."""
    try:
        rows = list_audit_events(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    events = [audit_event_payload(row) for row in reversed(rows)]
    root, leaves, proofs = build_merkle_proofs(events)
    try:
        index = next(index for index, event in enumerate(events) if event["id"] == event_id)
    except StopIteration as exc:
        raise HTTPException(status_code=404, detail="audit event is not in the requested snapshot") from exc

    return {
        "algorithm": "SHA-256",
        "version": "omnivex:audit:v1",
        "root": root,
        "leaf_count": len(leaves),
        "index": index,
        "event": events[index],
        "leaf_hash": leaves[index],
        "proof": proofs[index],
        "externally_anchored": False,
    }


@app.post("/v1/risk/stress-test")
def portfolio_stress_test(
    request: StressTestRequest,
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Run deterministic what-if scenarios for an authenticated tenant."""
    try:
        result = run_stress_scenarios(
            request.weights,
            cash_weight=request.cash_weight,
            initial_nav=request.initial_nav,
            scenarios=request.scenarios,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"tenant_id": principal.tenant_id, **result}


@app.post("/v1/analytics/historical")
def historical_analytics(
    request: AnalyticsRequest,
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Analyze explicitly supplied historical prices for an authenticated tenant."""
    try:
        result = analyze_portfolio(
            request.prices,
            request.weights,
            cash_weight=request.cash_weight,
            annual_risk_free_rate=request.annual_risk_free_rate,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"tenant_id": principal.tenant_id, **result, "execution": "disabled"}


@app.post("/v1/forecast/walk-forward")
def walk_forward_forecast(
    request: WalkForwardForecastRequest,
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Evaluate rolling forecasts out of sample; never submits orders."""
    try:
        result = run_walk_forward_forecast(
            request.prices,
            method=request.method,
            training_window=request.training_window,
            test_window=request.test_window,
            ewma_decay=request.ewma_decay,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "tenant_id": principal.tenant_id,
        **result,
        "execution": "disabled",
    }


@app.post("/v1/portfolios/{portfolio_id}/forecast/walk-forward")
def portfolio_walk_forward_forecast(
    portfolio_id: str,
    request: PortfolioWalkForwardRequest,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Evaluate forecasts on the portfolio's stored adjusted price history."""
    required_observations = request.training_window + request.test_window + 1
    history_limit = min(2000, max(252, required_observations))
    try:
        history = get_portfolio_price_history(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            portfolio_id=portfolio_id,
            limit=history_limit,
            minimum_observations=required_observations,
        )
        result = run_walk_forward_forecast(
            history["prices"],
            method=request.method,
            training_window=request.training_window,
            test_window=request.test_window,
            ewma_decay=request.ewma_decay,
        )
    except ValueError as exc:
        status_code = 404 if str(exc) == "portfolio not found" else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "tenant_id": principal.tenant_id,
        "portfolio_id": portfolio_id,
        "source_id": history["source_id"],
        "history": {
            "observations": history["observations"],
            "start": history["start"],
            "end": history["end"],
            "symbols": history["symbols"],
        },
        **result,
        "execution": "disabled",
    }


@app.post("/v1/optimization/mean-variance")
def mean_variance_optimization(
    request: OptimizationRequest,
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Optimize a research allocation from caller-supplied annualized inputs."""
    try:
        result = optimize_mean_variance(
            request.expected_returns,
            request.covariance,
            risk_aversion=request.risk_aversion,
            max_asset_weight=request.max_asset_weight,
            min_cash_weight=request.min_cash_weight,
            annual_risk_free_rate=request.annual_risk_free_rate,
            max_iterations=request.max_iterations,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "tenant_id": principal.tenant_id,
        "optimization": optimization_result_dict(result),
        "execution": "disabled",
    }


@app.post("/v1/backtests/fixed-allocation")
def fixed_allocation_backtest(
    request: BacktestRequest,
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Backtest caller-supplied periodic returns with explicit trading frictions."""
    try:
        result = run_fixed_allocation_backtest(
            request.asset_returns,
            request.target_weights,
            cash_weight=request.cash_weight,
            cash_returns=request.cash_returns,
            initial_capital=request.initial_capital,
            rebalance_every=request.rebalance_every,
            transaction_cost_bps=request.transaction_cost_bps,
            slippage_bps=request.slippage_bps,
            periods_per_year=request.periods_per_year,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "tenant_id": principal.tenant_id,
        "backtest": backtest_result_dict(result),
        "execution": "disabled",
        "result_type": "historical_research",
    }


@app.post("/v1/market-data/validate")
def validate_market_data(
    request: MarketDataValidationRequest,
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Validate provider-supplied market bars without persisting them."""
    try:
        report = validate_market_batch(
            source_id=request.source_id,
            source_version=request.source_version,
            bars=[bar.model_dump() for bar in request.bars],
            max_age_seconds=request.max_age_seconds,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "tenant_id": principal.tenant_id,
        "report": report,
        "execution": "disabled",
    }


@app.post("/v1/market-data/ingest", status_code=status.HTTP_201_CREATED)
def ingest_market_data(
    request: MarketDataValidationRequest,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Validate and persist immutable, tenant-scoped source observations."""
    bars = [bar.model_dump() for bar in request.bars]
    try:
        report = validate_market_batch(
            source_id=request.source_id,
            source_version=request.source_version,
            bars=bars,
            max_age_seconds=request.max_age_seconds,
        )
        stored = store_market_data_bars(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            source_id=request.source_id,
            source_version=request.source_version,
            bars=bars,
        )
    except DuplicateMarketDataError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    report["persisted"] = True
    report["stored_observations"] = stored["inserted"]
    report["duplicates_skipped"] = stored["duplicates_skipped"]
    return {
        "tenant_id": principal.tenant_id,
        "report": report,
        "execution": "disabled",
    }


@app.get("/v1/market-data/{symbol}")
def get_market_data(
    symbol: str,
    interval: str = "1d",
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 500,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Retrieve stored market bars from the caller's verified tenant only."""
    try:
        rows = list_market_data_bars(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            symbol=symbol,
            interval=interval,
            start=start,
            end=end,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "tenant_id": principal.tenant_id,
        "symbol": symbol.strip().upper(),
        "interval": interval,
        "observations": [
            {
                "source_id": row.source_id,
                "source_version": row.source_version,
                "timestamp": row.observed_at.isoformat(),
                "currency": row.currency,
                "adjustment": row.adjustment_basis,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "ingested_at": row.ingested_at.isoformat(),
            }
            for row in rows
        ],
        "execution": "disabled",
    }



@app.post("/v1/market-data/providers/alpaca/{symbol}/sync")
def fetch_alpaca_market_data(
    symbol: str,
    start: datetime,
    end: datetime,
    timeframe: str = "1Day",
    adjustment: Literal["raw", "split", "dividend", "all"] = "raw",
    limit: int = 1000,
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Fetch, validate, and persist historical Alpaca equity bars using server-side market-data credentials."""
    if not 1 <= limit <= 5000:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 5000")
    try:
        provider = AlpacaMarketDataClient.from_env(adjustment=adjustment)
    except ProviderNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    feed = provider.feed
    try:
        bars = provider.fetch_bars(
            symbol,
            timeframe=timeframe,
            start=start,
            end=end,
            limit=limit,
        )
    except MarketDataProviderError as exc:
        status_code = 503 if exc.status_code == 429 else 502
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        provider.close()

    if not bars:
        raise HTTPException(status_code=404, detail="Alpaca returned no bars for the requested range")

    source_id = f"alpaca:{feed}"
    source_version = "market-data-v2"
    try:
        report = validate_market_batch(
            source_id=source_id,
            source_version=source_version,
            bars=bars,
            max_age_seconds=300,
        )
        stored = store_market_data_bars(
            session,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            source_id=source_id,
            source_version=source_version,
            bars=bars,
            skip_existing=True,
        )
    except DuplicateMarketDataError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    report["provider"] = "alpaca"
    report["feed"] = feed
    report["provider_authenticated"] = True
    report["persisted"] = True
    report["stored_observations"] = stored["inserted"]
    report["duplicates_skipped"] = stored["duplicates_skipped"]
    return {
        "tenant_id": principal.tenant_id,
        "report": report,
        "execution": "disabled",
    }

@app.post("/v1/risk/evaluate")
def risk_evaluate(
    snapshot: PortfolioSnapshot,
    strategy: str = "passive",
    principal: Principal = Depends(get_authorized_principal),
) -> dict:
    """Evaluate caller-supplied portfolio data only for an active tenant member."""
    proposals = {
        "aggressive": aggressive_allocation,
        "passive": passive_allocation,
    }
    if strategy not in proposals:
        raise HTTPException(status_code=422, detail="Unknown strategy")
    allocation = proposals[strategy]()
    decision = evaluate_allocation(allocation, snapshot, DEFAULT_LIMITS)
    return {
        "tenant_id": principal.tenant_id,
        "allocation": allocation,
        "risk": decision,
        "execution": "disabled",
    }
