"""
main.py - FINCH FastAPI Backend Service (Deterministic Math + Structured Cohere CFO)
"""
import json
import os
from typing import Any, Dict, List, Optional

import cohere
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="FINCH AI CFO Backend", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CFO_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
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


class AdvisoryRequest(BaseModel):
    verified_stats: Dict[str, Any] = Field(default_factory=dict)
    saved_scenarios: List[Dict[str, Any]] = Field(default_factory=list)
    currency: str = "₦"
    cash_on_hand: Optional[float] = None
    deep_committee: bool = False


def compute_python_kpis(
    verified_stats: Dict[str, Any],
    saved_scenarios: Optional[List[Dict[str, Any]]] = None,
    cash_on_hand: Optional[float] = None,
) -> Dict[str, Any]:
    """Computes exact financial KPIs, period variances, concentration, and missing-data flags in Python."""
    totals = verified_stats.get("totals") or {}
    meta = verified_stats.get("metadata") or {}
    rev_by_cat = verified_stats.get("revenue_by_category") or {}
    trend_points = (verified_stats.get("trend") or {}).get("points") or []

    revenue = float(totals.get("total_revenue") or 0.0)
    costs = float(totals.get("total_costs") or 0.0)
    net_profit = float(
        totals.get("net_profit") if totals.get("net_profit") is not None else (revenue - costs)
    )

    net_margin_pct = round((net_profit / revenue) * 100.0, 2) if revenue > 0 else 0.0
    cost_ratio_pct = round((costs / revenue) * 100.0, 2) if revenue > 0 else 0.0

    missing_flags: List[str] = [str(w) for w in (verified_stats.get("warnings") or []) if w]
    if revenue <= 0:
        missing_flags.append("Total revenue is zero or missing in the uploaded dataset.")
    if costs <= 0 and not bool(totals.get("cost_known")):
        missing_flags.append("Total costs/expenses are zero or missing; margin and burn figures are partial.")

    monthly_burn = round(max(0.0, costs - revenue), 2) if costs > revenue else 0.0
    runway_months: Optional[float] = None
    if cash_on_hand is not None and cash_on_hand >= 0:
        runway_months = round(cash_on_hand / monthly_burn, 1) if monthly_burn > 0 else None
    else:
        missing_flags.append("Cash balance on hand was not provided; cash runway months cannot be calculated.")

    pop_variance: Dict[str, Any] = {"available": False}
    if isinstance(trend_points, list) and len(trend_points) >= 2:
        prev_pt = trend_points[-2]
        curr_pt = trend_points[-1]
        prev_val = float(prev_pt.get("value") or prev_pt.get("revenue") or 0.0)
        curr_val = float(curr_pt.get("value") or curr_pt.get("revenue") or 0.0)
        delta = round(curr_val - prev_val, 2)
        pct_change = round((delta / abs(prev_val)) * 100.0, 2) if prev_val != 0 else None
        pop_variance = {
            "available": True,
            "previous_period": str(prev_pt.get("period") or prev_pt.get("label") or "Previous"),
            "current_period": str(curr_pt.get("period") or curr_pt.get("label") or "Current"),
            "previous_value": round(prev_val, 2),
            "current_value": round(curr_val, 2),
            "delta": delta,
            "pct_change": pct_change,
        }
    else:
        missing_flags.append("No multi-period trend points were available for period-over-period variance.")

    concentration: Dict[str, Any] = {"available": False}
    if isinstance(rev_by_cat, dict) and rev_by_cat:
        ranked = sorted(
            ((str(k), float(v or 0.0)) for k, v in rev_by_cat.items()),
            key=lambda x: x[1],
            reverse=True,
        )
        total_cat_val = sum(v for _, v in ranked)
        if total_cat_val > 0 and ranked:
            top_name, top_val = ranked[0]
            concentration = {
                "available": True,
                "top_category": top_name,
                "top_category_value": round(top_val, 2),
                "top_category_share_pct": round((top_val / total_cat_val) * 100.0, 2),
                "top_3_categories": [
                    {
                        "category": k,
                        "amount": round(v, 2),
                        "share_pct": round((v / total_cat_val) * 100.0, 2),
                    }
                    for k, v in ranked[:3]
                ],
            }
    else:
        missing_flags.append("No category breakdown was available to compute revenue/expense concentration.")

    deduped_missing: List[str] = []
    seen = set()
    for item in missing_flags:
        key = item.strip().lower()
        if key and key not in seen:
            seen.add(key)
            deduped_missing.append(item.strip())

    return {
        "metadata": meta,
        "kpis": {
            "total_revenue": round(revenue, 2),
            "total_costs": round(costs, 2),
            "net_profit": round(net_profit, 2),
            "net_margin_pct": net_margin_pct,
            "cost_to_revenue_pct": cost_ratio_pct,
            "monthly_net_burn": monthly_burn,
            "cash_on_hand": cash_on_hand,
            "estimated_runway_months": runway_months,
        },
        "period_over_period": pop_variance,
        "concentration": concentration,
        "anomalies": (verified_stats.get("anomalies") or [])[:10],
        "saved_scenarios": saved_scenarios or [],
        "missing_data_flags": deduped_missing,
    }


def _call_cohere_structured(
    client: cohere.ClientV2,
    system_prompt: str,
    user_prompt: str,
    models: List[str],
) -> Dict[str, Any]:
    last_error: Optional[Exception] = None
    for model_name in models:
        clean_model = (model_name or "").strip()
        if not clean_model:
            continue
        try:
            response = client.chat(
                model=clean_model,
                temperature=0.2,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={
                    "type": "json_object",
                    "schema": CFO_JSON_SCHEMA,
                },
            )
            content_items = getattr(response.message, "content", None) or []
            raw_json = ""
            for item in content_items:
                text_val = getattr(item, "text", None)
                if text_val:
                    raw_json = text_val
                    break
            if not raw_json:
                raise ValueError("Empty content returned from Cohere model.")
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                raise ValueError("Model response did not parse into a JSON object.")
            return parsed
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"Unable to generate structured CFO report: {last_error}")


def generate_cfo_advisory_payload(
    verified_stats: Dict[str, Any],
    saved_scenarios: Optional[List[Dict[str, Any]]] = None,
    currency: str = "₦",
    cash_on_hand: Optional[float] = None,
    deep_committee: bool = False,
) -> Dict[str, Any]:
    """Generates a grounded CFO report using 1 structured call by default or 3 passes if deep_committee=True."""
    api_key = (os.getenv("COHERE_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("COHERE_API_KEY is not configured on the backend.")

    python_payload = compute_python_kpis(
        verified_stats=verified_stats,
        saved_scenarios=saved_scenarios,
        cash_on_hand=cash_on_hand,
    )

    client = cohere.ClientV2(api_key=api_key)
    primary_model = (os.getenv("COHERE_MODEL") or "command-a-03-2025").strip()
    models = [primary_model, "command-r7b-12-2024"]

    system_prompt = (
        f"You are FINCH's fractional CFO. Currency symbol: {currency}. "
        "Generate a JSON object strictly matching the requested schema. "
        "Cite ONLY numbers, periods, categories, and anomalies present in PYTHON_FINANCIAL_PAYLOAD. "
        "Never fabricate figures or assume missing data; explicitly include items from missing_data_flags "
        "in missing_data_flags and note data limitations clearly."
    )

    single_pass_prompt = (
        "Generate a JSON CFO advisory grounded strictly in PYTHON_FINANCIAL_PAYLOAD:\n"
        f"{json.dumps(python_payload, indent=2)}"
    )

    if not deep_committee:
        return _call_cohere_structured(client, system_prompt, single_pass_prompt, models)

    pass1 = _call_cohere_structured(
        client,
        system_prompt,
        "Generate a JSON CFO diagnostic focusing on margins, variances, concentration, and anomalies:\n"
        f"{json.dumps(python_payload, indent=2)}",
        models,
    )
    pass2 = _call_cohere_structured(
        client,
        system_prompt,
        "Generate a JSON CFO scenario & risk analysis with concrete 30/60/90-day actions grounded in data:\n"
        f"PYTHON_FINANCIAL_PAYLOAD:\n{json.dumps(python_payload, indent=2)}\n"
        f"DIAGNOSTIC_PASS:\n{json.dumps(pass1, indent=2)}",
        models,
    )
    return _call_cohere_structured(
        client,
        system_prompt,
        "Generate a JSON executive board synthesis combining diagnostic findings, action plan, "
        "slide talking points, and missing_data_flags:\n"
        f"PYTHON_FINANCIAL_PAYLOAD:\n{json.dumps(python_payload, indent=2)}\n"
        f"PASS_1:\n{json.dumps(pass1, indent=2)}\n"
        f"PASS_2:\n{json.dumps(pass2, indent=2)}",
        models,
    )


def format_advisory_markdown(report: Dict[str, Any]) -> str:
    """Formats structured JSON fields into clean markdown text."""
    parts: List[str] = []
    if report.get("executive_verdict"):
        parts.append(f"**Executive Verdict:** {report['executive_verdict']}")
    if report.get("margin_and_cash_diagnosis"):
        parts.append(f"**Margin & Cash Diagnosis:** {report['margin_and_cash_diagnosis']}")

    anomalies = report.get("anomalies_and_red_flags") or []
    if anomalies:
        parts.append("**Anomalies & Red Flags:**\n" + "\n".join(f"- {item}" for item in anomalies))

    plan = report.get("action_plan_30_60_90") or {}
    for label, key in [("30-Day Plan", "days_30"), ("60-Day Plan", "days_60"), ("90-Day Plan", "days_90")]:
        steps = plan.get(key) or []
        if steps:
            parts.append(f"**{label}:**\n" + "\n".join(f"- {item}" for item in steps))

    slides = report.get("slide_talking_points") or []
    if slides:
        slide_lines = []
        for s in slides:
            if isinstance(s, dict):
                slide_lines.append(f"- **{s.get('slide_title', 'Slide')}:** {s.get('key_takeaway', '')}")
        if slide_lines:
            parts.append("**Slide Talking Points:**\n" + "\n".join(slide_lines))

    missing = report.get("missing_data_flags") or []
    if missing:
        parts.append("**Missing Data Flags:**\n" + "\n".join(f"- {item}" for item in missing))

    return "\n\n".join(parts)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/api/ai-advisory")
def run_ai_advisory(req: AdvisoryRequest, x_api_key: Optional[str] = Header(default=None)):
    expected_key = (os.getenv("BACKEND_SECRET_KEY") or "").strip()
    if expected_key and x_api_key != expected_key:
        raise HTTPException(status_code=401, detail="Unauthorized request.")

    try:
        structured = generate_cfo_advisory_payload(
            verified_stats=req.verified_stats,
            saved_scenarios=req.saved_scenarios,
            currency=req.currency,
            cash_on_hand=req.cash_on_hand,
            deep_committee=req.deep_committee,
        )
        return {
            "advisory": format_advisory_markdown(structured),
            "structured_advisory": structured,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))