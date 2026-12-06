"""Validated domain models shared by strategy and risk services."""
from __future__ import annotations

from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PortfolioSnapshot(StrictModel):
    portfolio_id: str = Field(min_length=1, max_length=128)
    net_asset_value: float = Field(gt=0, allow_inf_nan=False)
    peak_value: float = Field(gt=0, allow_inf_nan=False)
    cash_value: float = Field(ge=0, allow_inf_nan=False)
    holdings: dict[str, float] = Field(default_factory=dict)

    @field_validator("holdings")
    @classmethod
    def validate_holdings(cls, values: dict[str, float]) -> dict[str, float]:
        for symbol, value in values.items():
            if not symbol.strip() or not isfinite(value) or value < 0:
                raise ValueError("holdings require non-empty symbols and finite non-negative values")
        return values

    @model_validator(mode="after")
    def validate_balance(self) -> "PortfolioSnapshot":
        if self.peak_value < self.net_asset_value:
            raise ValueError("peak_value cannot be below current net_asset_value")
        if self.cash_value > self.net_asset_value:
            raise ValueError("cash_value cannot exceed net_asset_value")
        if sum(self.holdings.values()) + self.cash_value > self.net_asset_value * 1.000001:
            raise ValueError("holdings plus cash cannot exceed net asset value")
        return self


class Allocation(StrictModel):
    strategy: Literal["aggressive", "passive"]
    weights: dict[str, float]
    cash_weight: float = Field(ge=0, le=1, allow_inf_nan=False)
    rationale: str = Field(min_length=1, max_length=1000)

    @field_validator("weights")
    @classmethod
    def validate_weights(cls, values: dict[str, float]) -> dict[str, float]:
        for symbol, weight in values.items():
            if not symbol.strip() or not isfinite(weight) or weight < 0 or weight > 1:
                raise ValueError("weights require non-empty symbols and values between 0 and 1")
        return values

    @model_validator(mode="after")
    def validate_total(self) -> "Allocation":
        if abs(sum(self.weights.values()) + self.cash_weight - 1.0) > 1e-8:
            raise ValueError("asset weights and cash_weight must sum to 1")
        return self


class RiskLimits(StrictModel):
    max_single_asset_weight: float = Field(gt=0, le=1)
    max_drawdown: float = Field(gt=0, lt=1)
    min_cash_weight: float = Field(ge=0, le=1)
    max_portfolio_turnover: float = Field(gt=0, le=2)


class RiskDecision(StrictModel):
    approved: bool
    violations: tuple[str, ...]
    observed_drawdown: float
    max_position_weight: float
    requested_turnover: float
