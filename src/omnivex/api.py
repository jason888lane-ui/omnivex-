"""Read-only OMNIVEX API. No brokerage or order execution routes exist."""
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.orm import Session

from . import __version__
from .agents import aggressive_allocation, passive_allocation
from .auth import Principal, get_current_principal
from .database import get_session
from .repositories import AuthorizationError, require_active_membership
from .database import get_session
from .models import Allocation, PortfolioSnapshot
from .repositories import AuthorizationError, require_active_membership
from .risk import DEFAULT_LIMITS, evaluate_allocation

app = FastAPI(
    title="OMNIVEX",
    version=__version__,
    description="Authenticated quantitative research API. Live trading is disabled.",
)


def get_authorized_principal(
    principal: Principal = Depends(get_authorized_principal),
    session: Session = Depends(get_session),
) -> Principal:
    """Require a live database membership after JWT verification."""
    try:
        require_active_membership(session, principal.tenant_id, principal.subject)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail="Active tenant membership required") from exc
    return principal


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


@app.get("/health")
def health() -> dict[str, str]:
    return {"system": "OMNIVEX", "status": "healthy", "execution": "disabled"}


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
