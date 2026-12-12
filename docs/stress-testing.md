# Portfolio stress testing

OMNIVEX exposes deterministic, one-period portfolio stress scenarios at
`POST /v1/risk/stress-test`. The authenticated request supplies long-only asset
weights, a cash weight, optional starting NAV, and optional custom shocks.

Built-in scenarios include a broad-market crash, severe equity selloff, rate shock,
inflation shock, and liquidity event. A scenario may use `__all__` as a fallback
shock and override individual symbols. Returns are weighted linearly, cash is held
unchanged, and results are ordered worst-first with P&L and stressed NAV.

Example:

```json
{
  "weights": {"SPY": 0.6, "BND": 0.3},
  "cash_weight": 0.1,
  "initial_nav": 100000
}
```

This is a transparent what-if calculation, not a forecast, probability estimate,
maximum-loss bound, or trading signal. It does not model leverage, derivatives,
rebalancing, path dependency, taxes, fees, market impact, or liquidity haircuts.
Execution remains disabled.
