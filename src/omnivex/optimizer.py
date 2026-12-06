"""Long-only mean-variance optimizer with explicit cash and exposure constraints.

Inputs must be independently sourced annualized expected returns and covariance.
The optimizer is a research tool; it does not place orders or imply future performance.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite, sqrt
from typing import Mapping

import numpy as np


@dataclass(frozen=True)
class OptimizationResult:
    weights: dict[str, float]
    cash_weight: float
    expected_return: float
    volatility: float
    sharpe_ratio: float | None
    objective_value: float
    risk_aversion: float
    iterations: int
    converged: bool
    covariance_psd_adjusted: bool


def _project_capped_simplex(values: np.ndarray, budget: float, cap: float) -> np.ndarray:
    """Euclidean projection onto 0 <= w_i <= cap and sum(w) <= budget."""
    clipped = np.clip(values, 0.0, cap)
    if float(clipped.sum()) <= budget:
        return clipped

    low = float(np.min(values - cap))
    high = float(np.max(values))
    for _ in range(100):
        threshold = (low + high) / 2.0
        projected = np.clip(values - threshold, 0.0, cap)
        if float(projected.sum()) > budget:
            low = threshold
        else:
            high = threshold
    return np.clip(values - high, 0.0, cap)


def optimize_mean_variance(
    expected_returns: Mapping[str, float],
    covariance: Mapping[str, Mapping[str, float]],
    *,
    risk_aversion: float = 2.0,
    max_asset_weight: float = 0.40,
    min_cash_weight: float = 0.05,
    annual_risk_free_rate: float = 0.0,
    max_iterations: int = 10_000,
    tolerance: float = 1e-10,
) -> OptimizationResult:
    """Maximize mu'w - lambda*w'Sigma*w under long-only exposure constraints."""
    if not expected_returns:
        raise ValueError("at least one expected return is required")
    if len(expected_returns) > 30:
        raise ValueError("at most 30 assets are supported")

    symbols = list(expected_returns)
    if any(not isinstance(symbol, str) or not symbol.strip() for symbol in symbols):
        raise ValueError("asset symbols must be non-empty strings")
    if len({symbol.strip().upper() for symbol in symbols}) != len(symbols):
        raise ValueError("asset symbols must be unique after normalization")
    if set(covariance) != set(symbols) or any(
        set(covariance[symbol]) != set(symbols) for symbol in symbols
    ):
        raise ValueError("covariance must contain a complete numeric matrix for all assets")

    try:
        mu = np.asarray([float(expected_returns[s]) for s in symbols], dtype=float)
        sigma = np.asarray(
            [[float(covariance[s][t]) for t in symbols] for s in symbols],
            dtype=float,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("covariance must contain a complete numeric matrix for all assets") from exc

    if not np.isfinite(mu).all() or not np.isfinite(sigma).all():
        raise ValueError("expected returns and covariance must be finite")
    if not isfinite(risk_aversion) or risk_aversion <= 0:
        raise ValueError("risk_aversion must be finite and positive")
    if not isfinite(max_asset_weight) or not 0 < max_asset_weight <= 1:
        raise ValueError("max_asset_weight must be between zero and one")
    if not isfinite(min_cash_weight) or not 0 <= min_cash_weight < 1:
        raise ValueError("min_cash_weight must be in [0, 1)")
    if not isfinite(annual_risk_free_rate) or not -0.99 < annual_risk_free_rate <= 1:
        raise ValueError("annual_risk_free_rate must be greater than -0.99 and at most 1")
    if not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if not isfinite(tolerance) or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive")

    if not np.allclose(sigma, sigma.T, rtol=1e-8, atol=1e-10):
        raise ValueError("covariance matrix must be symmetric")

    sigma = (sigma + sigma.T) / 2.0
    eigenvalues, eigenvectors = np.linalg.eigh(sigma)
    minimum_eigenvalue = float(eigenvalues.min())
    if minimum_eigenvalue < -1e-8:
        raise ValueError("covariance matrix must be positive semidefinite")

    adjusted = minimum_eigenvalue < 0
    if adjusted:
        eigenvalues = np.maximum(eigenvalues, 0.0)
        sigma = eigenvectors @ np.diag(eigenvalues) @ eigenvectors.T
        sigma = (sigma + sigma.T) / 2.0

    budget = 1.0 - min_cash_weight
    lipschitz = 2.0 * risk_aversion * float(np.linalg.eigvalsh(sigma).max())
    step_size = 1.0 / lipschitz if lipschitz > 1e-12 else 1e6

    weights = np.zeros(len(symbols), dtype=float)
    converged = False
    iterations = 0

    for iterations in range(1, max_iterations + 1):
        gradient = mu - 2.0 * risk_aversion * (sigma @ weights)
        candidate = _project_capped_simplex(
            weights + step_size * gradient,
            budget,
            max_asset_weight,
        )
        difference = float(np.max(np.abs(candidate - weights)))
        weights = candidate
        if difference <= tolerance:
            converged = True
            break

    expected_return = float(mu @ weights)
    variance = max(float(weights @ sigma @ weights), 0.0)
    volatility = sqrt(variance)
    sharpe = (
        (expected_return - annual_risk_free_rate) / volatility
        if volatility > 1e-12 else None
    )
    objective = expected_return - risk_aversion * variance
    invested = float(weights.sum())
    cash_weight = 1.0 - invested

    return OptimizationResult(
        weights={symbol: float(weights[i]) for i, symbol in enumerate(symbols)},
        cash_weight=float(cash_weight),
        expected_return=expected_return,
        volatility=volatility,
        sharpe_ratio=sharpe,
        objective_value=float(objective),
        risk_aversion=float(risk_aversion),
        iterations=iterations,
        converged=converged,
        covariance_psd_adjusted=adjusted,
    )


def optimization_result_dict(result: OptimizationResult) -> dict:
    """Return a JSON-friendly optimizer result."""
    return asdict(result)
