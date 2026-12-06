"""Read-only OMNIVEX API. No brokerage or order execution routes exist."""
from fastapi import Depends, FastAPI, HTTPException

from . import __version__
from .agents import aggressive_allocation, passive_allocation
from .auth import Principal, get_current_principal
from .models import Allocation, PortfolioSnapshot
from .risk import DEFAULT_LIMITS, evaluate_allocation

app = FastAPI(
    title="OMNIVEX",
    version=__version__,
    description="Authenticated quantitative research API. Live trading is disabled.",
)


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
def me(principal: Principal = Depends(get_current_principal)) -> dict[str, str]:
    """Return verified identity and tenant context, never credentials."""
    return {"subject": principal.subject, "tenant_id": principal.tenant_id}


@app.post("/v1/risk/evaluate")
def risk_evaluate(
    snapshot: PortfolioSnapshot,
    strategy: str = "passive",
    principal: Principal = Depends(get_current_principal),
) -> dict:
    """Evaluate caller-supplied portfolio data inside the verified tenant context."""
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
