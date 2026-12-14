"""
simulator.py - FINCH What-If Financial Scenario Simulator
Computes deterministic scenario projections from revenue and cost adjustments.
"""
from typing import Any, Dict, Optional


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, bool):
            return default
        f = float(val)
        return default if f != f or f in (float("inf"), float("-inf")) else f
    except (TypeError, ValueError):
        return default


def run_simulation(
    totals: Dict[str, Any],
    revenue_adj_pct: float = 0.0,
    cost_adj_pct: float = 0.0,
    cash_on_hand: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Simulates adjusted financial performance based on percentage changes
    to revenue and costs without fabricating missing profit margins.
    """
    safe_totals = totals if isinstance(totals, dict) else {}

    base_rev = _safe_float(safe_totals.get("total_revenue"), 0.0)
    raw_cost = safe_totals.get("total_costs")
    base_cost = _safe_float(raw_cost, 0.0)
    cost_known = bool(
        safe_totals.get("cost_known", raw_cost is not None and _safe_float(raw_cost, 0.0) > 0.0)
    )

    if safe_totals.get("net_profit") is not None:
        base_profit = _safe_float(safe_totals.get("net_profit"), base_rev - base_cost)
    else:
        base_profit = base_rev - base_cost

    rev_multiplier = max(0.0, 1.0 + (_safe_float(revenue_adj_pct, 0.0) / 100.0))
    cost_multiplier = max(0.0, 1.0 + (_safe_float(cost_adj_pct, 0.0) / 100.0))

    sim_rev = round(base_rev * rev_multiplier, 2)
    sim_cost = round(base_cost * cost_multiplier, 2)

    if cost_known or safe_totals.get("net_profit") is None:
        sim_profit = round(sim_rev - sim_cost, 2)
    else:
        sim_profit = round(base_profit * rev_multiplier, 2)

    sim_margin = round((sim_profit / sim_rev) * 100.0, 2) if sim_rev != 0.0 else 0.0
    base_margin = round((base_profit / base_rev) * 100.0, 2) if base_rev != 0.0 else 0.0

    cash_val = _safe_float(cash_on_hand, 0.0) if cash_on_hand is not None else None
    runway_months: Optional[float] = None
    if cash_val is not None and cash_val > 0 and sim_profit < 0:
        runway_months = round(cash_val / abs(sim_profit), 1)

    return {
        "revenue": sim_rev,
        "costs": sim_cost,
        "cost_known": cost_known,
        "net_profit": sim_profit,
        "profit_margin": sim_margin,
        "base_revenue": round(base_rev, 2),
        "base_costs": round(base_cost, 2),
        "base_net_profit": round(base_profit, 2),
        "base_profit_margin": base_margin,
        "profit_delta": round(sim_profit - base_profit, 2),
        "margin_delta": round(sim_margin - base_margin, 2),
        "runway_months": runway_months,
    }