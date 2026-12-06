"""Strategy proposal layer. Agents propose allocations; they never execute orders."""
from .models import Allocation


def aggressive_allocation() -> Allocation:
    """A growth-oriented research profile with explicit cash reserve."""
    return Allocation(
        strategy="aggressive",
        weights={"broad_equity": 0.45, "growth_equity": 0.25, "bitcoin": 0.10},
        cash_weight=0.20,
        rationale="Growth-oriented research profile; elevated volatility is possible.",
    )


def passive_allocation() -> Allocation:
    """A diversified, lower-turnover research profile."""
    return Allocation(
        strategy="passive",
        weights={"broad_equity": 0.50, "broad_bonds": 0.30, "international_equity": 0.10},
        cash_weight=0.10,
        rationale="Diversified long-horizon research profile; not a return guarantee.",
    )
