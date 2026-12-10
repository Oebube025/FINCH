"""
cfo_engine.py - Deterministic financial math + Cohere structured CFO generator for FINCH
"""
import json
import os
from typing import Any, Dict, List, Optional
import cohere
import numpy as np
import pandas as pd

CFO_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "executive_verdict",
        "margin_and_cash_diagnosis",
        "anomalies_and_red_flags",
        "action_plan_30_60_90",
        "slide_talking_points",
        "missing_data_flags",
    ],
    "properties": {
        "executive_verdict": {"type": "string"},
        "margin_and_cash_diagnosis": {"type": "string"},
        "anomalies_and_red_flags": {
            "type": "array",
            "items": {"type": "string"},
        },
        "action_plan_30_60_90": {
            "type": "object",
            "additionalProperties": False,
            "required": ["days_30", "days_60", "days_90"],
            "properties": {
                "days_30": {"type": "array", "items": {"type": "string"}},
                "days_60": {"type": "array", "items": {"type": "string"}},
                "days_90": {"type": "array", "items": {"type": "string"}},
            },
        },
        "slide_talking_points": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["slide_title", "key_takeaway"],
                "properties": {
                    "slide_title": {"type": "string"},
                    "key_takeaway": {"type": "string"},
                },
            },
        },
        "missing_data_flags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
}


def compute_python_financial_kpis(
    verified_stats: Dict[str, Any],
    saved_scenarios: Optional[List[Dict[str, Any]]] = None,
    cash_on_hand: Optional[float] = None,
) -> Dict[str, Any]:
    """Computes exact financial ratios, variances, and concentration metrics in Python."""
    totals = verified_stats.get("totals") or {}
    meta = verified_stats.get("metadata") or {}
    rev_by_cat = verified_stats.get("revenue_by_category") or {}
    trend_points = (verified_stats.get("trend") or {}).get("points") or []

    revenue = float(totals.get("total_revenue") or 0.0)
    costs = float(totals.get("total_costs") or 0.0)
    net_profit = float(totals.get("net_profit") if totals.get("net_profit") is not None else (revenue - costs))
    net_margin_pct = round((net_profit / revenue) * 100.0, 2) if revenue > 0 else 0.0
    cost_to_revenue_pct = round((costs / revenue) * 100.0, 2) if revenue > 0 else 0.0

    missing_flags: List[str] = list(verified_stats.get("warnings") or [])
    if revenue <= 0:
        missing_flags.append("Total revenue is missing or zero in the dataset.")
    if costs <= 0 and not bool(totals.get("cost_known")):
        missing_flags.append("Total expenses/costs are missing or zero; margin and burn calculations are partial.")

    monthly_burn = round(max(0.0, costs - revenue), 2) if costs > revenue else 0.0
    runway_months: Optional[float] = None
    if cash_on_hand is not None and cash_on_hand >= 0:
        runway_months = round(cash_on_hand / monthly_burn, 1) if monthly_burn > 0 else None
    else:
        missing_flags.append("Cash balance on hand is not provided; runway months cannot be calculated.")

    # Period-over-period variance if trend points exist
    pop_variance: Dict[str, Any] = {"available": False}
    if isinstance(trend_points, list) and len(trend_points) >= 2:
        p_prev = trend_points[-2]
        p_curr = trend_points[-1]
        v_prev = float(p_prev.get("value") or p_prev.get("revenue") or 0.0)
        v_curr = float(p_curr.get("value") or p_curr.get("revenue") or 0.0)
        diff = round(v_curr - v_prev, 2)
        pct_diff = round((diff / abs(v_prev)) * 100.0, 2) if v_prev != 0 else None
        pop_variance = {
            "available": True,
            "previous_period": str(p_prev.get("period") or p_prev.get("label") or "Previous"),
            "current_period": str(p_curr.get("period") or p_curr.get("label") or "Current"),
            "previous_value": round(v_prev, 2),
            "current_value": round(v_curr, 2),
            "delta": diff,
            "pct_change": pct_diff,
        }
    else:
        missing_flags.append("Period-over-period time series points were not supplied.")

    # Category concentration risk
    concentration: Dict[str, Any] = {"available": False}
    if isinstance(rev_by_cat, dict) and rev_by_cat:
        sorted_cats = sorted(
            ((str(k), float(v or 0.0)) for k, v in rev_by_cat.items()),
            key=lambda item: item[1],
            reverse=True,
        )
        cat_sum = sum(v for _, v in sorted_cats)
        if cat_sum > 0 and sorted_cats:
            top_name, top_val = sorted_cats[0]
            concentration = {
                "available": True,
                "top_category": top_name,
                "top_category_value": round(top_val, 2),
                "top_category_share_pct": round((top_val / cat_sum) * 100.0, 2),
                "top_3_categories": [
                    {"name": k, "value": round(v, 2), "share_pct": round((v / cat_sum) * 100.0, 2)}
                    for k, v in sorted_cats[:3]
                ],
            }

    return {
        "metadata": meta,
        "kpis": {
            "total_revenue": round(revenue, 2),
            "total_costs": round(costs, 2),
            "net_profit": round(net_profit, 2),
            "net_margin_pct": net_margin_pct,
            "cost_to_revenue_pct": cost_to_revenue_pct,
            "monthly_net_burn": monthly_burn,
            "cash_on_hand": cash_on_hand,
            "estimated_runway_months": runway_months,
        },
        "period_over_period": pop_variance,
        "concentration": concentration,
        "anomalies": verified_stats.get("anomalies") or [],
        "saved_scenarios_count": len(saved_scenarios or []),
        "missing_data_flags": missing_flags,
    }


def generate_grounded_cfo_report(
    verified_stats: Dict[str, Any],
    saved_scenarios: Optional[List[Dict[str, Any]]] = None,
    currency: str = "₦",
    cash_on_hand: Optional[float] = None,
    deep_committee: bool = False,
) -> Dict[str, Any]:
    """
    Generates a grounded CFO report using Cohere Chat v2 structured JSON schema.
    Uses 1 pass by default to protect free-tier quotas; runs multi-pass committee only when deep_committee=True.
    """
    api_key = (os.getenv("COHERE_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("COHERE_API_KEY is not configured on the backend.")

    computed_payload = compute_python_financial_kpis(
        verified_stats=verified_stats,
        saved_scenarios=saved_scenarios,
        cash_on_hand=cash_on_hand,
    )

    client = cohere.ClientV2(api_key=api_key)
    models = [
        (os.getenv("COHERE_MODEL") or "command-a-03-2025").strip(),
        "command-r7b-12-2024",
    ]

    system_instruction = (
        f"You are FINCH's fractional CFO. Currency symbol: {currency}. "
        "Ground every statement strictly in COMPUTED_FINANCE_DATA. "
        "Never invent numbers, dates, categories, or cash balances not present in COMPUTED_FINANCE_DATA. "
        "Copy relevant items from missing_data_flags into missing_data_flags and state where data is missing."
    )

    def _call_schema_pass(user_prompt: str) -> Dict[str, Any]:
        last_err: Optional[Exception] = None
        for m in models:
            if not m:
                continue
            try:
                res = client.chat(
                    model=m,
                    temperature=0.2,
                    messages=[
                        {"role": "system", "content": system_instruction},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={
                        "type": "json_object",
                        "json_schema": CFO_RESPONSE_SCHEMA,
                    },
                )
                raw_text = res.message.content[0].text
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"Cohere structured generation failed: {last_err}")

    base_prompt = (
        "Analyze this deterministic financial payload and return JSON matching the schema:\n"
        f"{json.dumps(computed_payload, indent=2)}"
    )

    if not deep_committee:
        return _call_schema_pass(base_prompt)

    # Optional 3-pass CFO Committee when explicitly toggled on
    pass1_diagnostic = _call_schema_pass(
        "PASS 1 (Diagnostic & Variance Analyst): Focus on margin health, period variances, concentration, and anomalies.\n"
        f"{json.dumps(computed_payload, indent=2)}"
    )
    pass2_scenarios = _call_schema_pass(
        "PASS 2 (Scenario & Risk Strategist): Build practical 30/60/90-day levers and risk mitigations grounded in data.\n"
        f"COMPUTED_DATA:\n{json.dumps(computed_payload, indent=2)}\n"
        f"DIAGNOSTIC_DRAFT:\n{json.dumps(pass1_diagnostic, indent=2)}"
    )
    return _call_schema_pass(
        "PASS 3 (Board & Deck Presenter): Synthesize the clearest executive verdict, diagnosis, anomalies, "
        "30/60/90-day plan, slide talking points, and missing data flags.\n"
        f"COMPUTED_DATA:\n{json.dumps(computed_payload, indent=2)}\n"
        f"PASS_1:\n{json.dumps(pass1_diagnostic, indent=2)}\n"
        f"PASS_2:\n{json.dumps(pass2_scenarios, indent=2)}"
    )


def build_data_health_summary_from_df(df: pd.DataFrame) -> Dict[str, Any]:
    """Helper for optional DataFrame inspection on the backend."""
    return {
        "rows": int(len(df)),
        "columns": int(len(df.columns)),
        "numeric_columns": df.select_dtypes(include=[np.number]).columns.tolist(),
    }