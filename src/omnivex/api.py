"""Read-only OMNIVEX API. No brokerage or order execution routes exist."""
from fastapi import FastAPI, HTTPException

from . import __version__
from .agents import aggressive_allocation, passive_allocation
from .models import Allocation, PortfolioSnapshot, RiskLimits
from .risk import DEFAULT_LIMITS, evaluate_allocation

app = FastAPI(
    title="OMNIVEX",
    version=__version__,
    description="Quantitative research and risk evaluation API. Live trading is disabled.",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"system": "OMNIVEX", "status": "healthy", "execution": "disabled"}


@app.get("/strategies")
def strategies() -> dict[str, Allocation]:
    return {
        "aggressive": aggressive_allocation(),
        "passive": passive_allocation(),
    }


@app.post("/risk/evaluate")
def risk_evaluate(snapshot: PortfolioSnapshot, strategy: str = "passive") -> dict:
    proposals = {
        "aggressive": aggressive_allocation,
        "passive": passive_allocation,
    }
    if strategy not in proposals:
        raise HTTPException(status_code=422, detail="Unknown strategy")
    allocation = proposals[strategy]()
    decision = evaluate_allocation(allocation, snapshot, DEFAULT_LIMITS)
    return {"allocation": allocation, "risk": decision, "execution": "disabled"}
