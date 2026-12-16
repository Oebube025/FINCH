"""
simulator.py - FINCH What-If Financial Scenario Simulator
"""

from __future__ import annotations

from typing import Any, Dict, Optional


def run_simulation(
    totals: Dict[str, Any],
    revenue_adj_pct: float = 0.0,
    cost_adj_pct: float = 0.0,
    cash_on_hand: Optional[float] = None,
    periods: int = 1,
) -> Dict[str, Any]:
    """
    Simulates percentage adjustments to revenue and costs.
    Guarantees that (0.0, 0.0) reproduces baseline totals exactly.
    When costs are unknown, cost, net_profit, and profit_margin remain None.
    """
    base_rev_raw = totals.get("total_revenue")
    base_rev = float(base_rev_raw) if base_rev_raw is not None else 0.0
    cost_known = bool(totals.get("cost_known", False)) and (totals.get("total_costs") is not None)
    base_costs = float(totals["total_costs"]) if cost_known else None

    sim_revenue = round(base_rev * (1.0 + float(revenue_adj_pct) / 100.0), 2)

    if not cost_known or base_costs is None:
        return {
            "revenue": sim_revenue,
            "costs": None,
            "net_profit": None,
            "profit_margin": None,
            "profit_delta": None,
            "cost_known": False,
            "monthly_burn": None,
            "runway_months": None,
        }

    base_profit = base_rev - base_costs
    sim_costs = round(base_costs * (1.0 + float(cost_adj_pct) / 100.0), 2)
    sim_net_profit = round(base_profit + (sim_revenue - base_rev) - (sim_costs - base_costs), 2)
    sim_margin = round((sim_net_profit / sim_revenue) * 100.0, 2) if sim_revenue != 0 else None
    profit_delta = round(sim_net_profit - base_profit, 2)

    n_periods = max(int(periods or 1), 1)
    monthly_burn: Optional[float] = None
    runway_months: Optional[float] = None
    if sim_net_profit < 0:
        monthly_burn = round(abs(sim_net_profit) / n_periods, 2)
        if cash_on_hand is not None and float(cash_on_hand) >= 0 and monthly_burn > 0:
            runway_months = round(float(cash_on_hand) / monthly_burn, 1)

    return {
        "revenue": sim_revenue,
        "costs": sim_costs,
        "net_profit": sim_net_profit,
        "profit_margin": sim_margin,
        "profit_delta": profit_delta,
        "cost_known": True,
        "monthly_burn": monthly_burn,
        "runway_months": runway_months,
    }