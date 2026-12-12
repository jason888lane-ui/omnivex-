"""Truthful, machine-readable inventory of OMNIVEX system capabilities.

This registry describes implemented evidence, not aspirational feature claims.
It intentionally exposes no customer, portfolio, or credential data.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

ModuleStatus = Literal["implemented", "partial", "research_only", "planned"]
ExecutionScope = Literal["read_only", "research_only", "risk_gate", "audit_only", "disabled"]


@dataclass(frozen=True, slots=True)
class ModuleSpec:
    id: str
    name: str
    purpose: str
    status: ModuleStatus
    execution_scope: ExecutionScope
    evidence: tuple[str, ...]


_MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec(
        id="CORE",
        name="Core Quantitative Engine",
        purpose="Validated portfolio calculations, persistence, identity and API foundations.",
        status="implemented",
        execution_scope="read_only",
        evidence=("analytics.py", "optimizer.py", "database.py", "repositories.py", "auth.py"),
    ),
    ModuleSpec(
        id="QUANTUM",
        name="Quantum Research",
        purpose="Evaluate quantum optimization experiments against reproducible classical baselines.",
        status="research_only",
        execution_scope="research_only",
        evidence=("CUDA-Q experiments are documented as research-only; no production quantum execution path is claimed.",),
    ),
    ModuleSpec(
        id="PREDICT",
        name="Forecast Research",
        purpose="Run leakage-aware historical-mean and EWMA walk-forward forecast diagnostics.",
        status="partial",
        execution_scope="research_only",
        evidence=("walk_forward.py", "POST /v1/forecast/walk-forward"),
    ),
    ModuleSpec(
        id="SENTINEL",
        name="Independent Risk Controls",
        purpose="Evaluate concentration, drawdown, cash reserve, turnover and optimizer convergence.",
        status="implemented",
        execution_scope="risk_gate",
        evidence=("risk.py", "RiskDecision", "DEFAULT_LIMITS"),
    ),
    ModuleSpec(
        id="AUTONOMY",
        name="Strategy Agents",
        purpose="Generate separate aggressive and passive research proposals without placing orders.",
        status="partial",
        execution_scope="research_only",
        evidence=("agents.py", "AGENT_PROFILES", "execution disabled"),
    ),
    ModuleSpec(
        id="NEXUS",
        name="Portfolio Console",
        purpose="Present portfolio strategy allocations through the Three.js web console and tenant-scoped API.",
        status="partial",
        execution_scope="read_only",
        evidence=("web/src/main.ts", "web/src/auth.ts", "Vite + TypeScript + Three.js"),
    ),
    ModuleSpec(
        id="PROOF",
        name="Audit and Integrity",
        purpose="Build deterministic SHA-256 Merkle roots and inclusion proofs for tenant audit snapshots.",
        status="implemented",
        execution_scope="audit_only",
        evidence=("merkle.py", "merkle_anchor.py", "audit event repositories"),
    ),
)


def module_inventory() -> dict:
    """Return capability metadata and the non-overridable disabled execution state."""
    return {
        "system": "OMNIVEX",
        "modules": [asdict(module) for module in _MODULES],
        "execution": {
            "status": "disabled",
            "order_submission_enabled": False,
            "reason": (
                "Research and portfolio-control software only. Live execution requires "
                "a separately reviewed authorization, broker, reconciliation and risk-control design."
            ),
        },
    }
