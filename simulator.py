"""
simulator.py - FINCH Financial What-If Scenario Simulator
Computes deterministic scenario projections without inventing missing margins or costs.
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


def run_what_if_simulation(
    totals: Dict[str, Any],
    rev_pct: float = 0.0,
    cost_pct: float = 0.0,
    pricing_pct: float = 0.0,
    churn_pct: float = 0.0,
    cash_on_hand: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Applies percentage adjustments to baseline revenue and costs and returns
    deterministic simulated figures without fabricating missing profit margins.
    """
    safe_totals = totals if isinstance(totals, dict) else {}

    base_rev = _safe_float(safe_totals.get("total_revenue"), 0.0)
    raw_cost = safe_totals.get("total_costs")
    base_cost = _safe_float(raw_cost, 0.0)
    cost_known = bool(safe_totals.get("cost_known", raw_cost is not None and _safe_float(raw_cost, 0.0) > 0.0))

    if safe_totals.get("net_profit") is not None:
        base_profit = _safe_float(safe_totals.get("net_profit"), base_rev - base_cost)
    else:
        base_profit = base_rev - base_cost

    r_delta = _safe_float(rev_pct, 0.0) / 100.0
    c_delta = _safe_float(cost_pct, 0.0) / 100.0
    p_delta = _safe_float(pricing_pct, 0.0) / 100.0
    ch_delta = _safe_float(churn_pct, 0.0) / 100.0

    # Combined revenue multiplier: volume/revenue change + pricing uplift - churn drag
    rev_multiplier = max(0.0, (1.0 + r_delta) * (1.0 + p_delta) * (1.0 - ch_delta))
    cost_multiplier = max(0.0, 1.0 + c_delta)

    new_rev = round(base_rev * rev_multiplier, 2)
    new_cost = round(base_cost * cost_multiplier, 2)

    # Preserve explicit net_profit if costs were not provided at all; otherwise compute new_rev - new_cost
    if cost_known or safe_totals.get("net_profit") is None:
        new_profit = round(new_rev - new_cost, 2)
    else:
        new_profit = round(base_profit * rev_multiplier, 2)

    new_margin = round((new_profit / new_rev) * 100.0, 2) if new_rev != 0.0 else 0.0
    base_margin = round((base_profit / base_rev) * 100.0, 2) if base_rev != 0.0 else 0.0

    profit_delta = round(new_profit - base_profit, 2)
    margin_delta = round(new_margin - base_margin, 2)

    cash_val = _safe_float(cash_on_hand, 0.0) if cash_on_hand is not None else None
    runway_months: Optional[float] = None
    if cash_val is not None and cash_val > 0 and new_profit < 0:
        runway_months = round(cash_val / abs(new_profit), 1)

    return {
        "revenue": new_rev,
        "costs": new_cost,
        "cost_known": cost_known,
        "net_profit": new_profit,
        "profit_margin": new_margin,
        "base_revenue": round(base_rev, 2),
        "base_costs": round(base_cost, 2),
        "base_net_profit": round(base_profit, 2),
        "base_profit_margin": base_margin,
        "profit_delta": profit_delta,
        "margin_delta": margin_delta,
        "runway_months": runway_months,
    }