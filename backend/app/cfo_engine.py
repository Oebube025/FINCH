"""
cfo_engine.py - Deterministic Financial KPI Engine & Grounded Cohere CFO Advisory Layer
Single source of truth for KPI calculations, missing-data flags, schemas, and advisory generation.
"""
import json
import os
import re
from typing import Any, Dict, List, Optional

import cohere

DEFAULT_COHERE_MODEL = os.getenv("COHERE_MODEL", "command-a-03-2025")

CFO_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "executive_verdict": {"type": "string"},
        "margin_and_cash_diagnosis": {"type": "string"},
        "anomalies_and_red_flags": {
            "type": "array",
            "items": {"type": "string"},
        },
        "action_plan_30_60_90": {
            "type": "object",
            "properties": {
                "days_30": {"type": "array", "items": {"type": "string"}},
                "days_60": {"type": "array", "items": {"type": "string"}},
                "days_90": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["days_30", "days_60", "days_90"],
            "additionalProperties": False,
        },
        "missing_data_flags": {
            "type": "array",
            "items": {"type": "string"},
        },
        "slide_talking_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "slide_title": {"type": "string"},
                    "key_takeaway": {"type": "string"},
                },
                "required": ["slide_title", "key_takeaway"],
                "additionalProperties": False,
            },
        },
    },
    "required": [
        "executive_verdict",
        "margin_and_cash_diagnosis",
        "anomalies_and_red_flags",
        "action_plan_30_60_90",
        "missing_data_flags",
        "slide_talking_points",
    ],
    "additionalProperties": False,
}


def _get_cohere_api_key() -> str:
    val = os.getenv("COHERE_API_KEY", "").strip()
    if val:
        return val
    try:
        import streamlit as st
        if "COHERE_API_KEY" in st.secrets:
            return str(st.secrets["COHERE_API_KEY"]).strip()
    except Exception:
        pass
    return ""


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, bool):
            return default
        f = float(val)
        return default if f != f or f in (float("inf"), float("-inf")) else f
    except (TypeError, ValueError):
        return default


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    text = (raw_text or "").strip()
    if not text:
        return {}
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    candidate = fenced.group(1).strip() if fenced else text
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                parsed = json.loads(candidate[start : end + 1])
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}
        return {}


def compute_python_financial_kpis(
    records: List[Dict[str, Any]],
    currency: str = "₦",
    cash_on_hand: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Computes exact financial totals, category breakdowns, trend series, and missing-data flags
    deterministically in Python before any LLM call.
    """
    safe_records = [r for r in (records or []) if isinstance(r, dict)]
    total_rows = len(safe_records)

    total_revenue = 0.0
    total_costs = 0.0
    explicit_profit_sum = 0.0
    has_explicit_profit = False
    cost_known = False

    rev_by_cat: Dict[str, float] = {}
    period_totals: Dict[str, Dict[str, float]] = {}

    for row in safe_records:
        rev = _safe_float(row.get("revenue"), 0.0)
        cost = _safe_float(row.get("cost"), 0.0)
        if row.get("cost") is not None and row.get("cost") != "":
            cost_known = True

        total_revenue += rev
        total_costs += cost

        if row.get("profit") is not None and row.get("profit") != "":
            explicit_profit_sum += _safe_float(row.get("profit"), 0.0)
            has_explicit_profit = True

        cat = str(row.get("category") or "Uncategorized").strip() or "Uncategorized"
        if rev != 0.0:
            rev_by_cat[cat] = round(rev_by_cat.get(cat, 0.0) + rev, 2)

        raw_date = str(row.get("date") or "").strip()
        if raw_date:
            period = raw_date[:7] if len(raw_date) >= 7 else raw_date
            entry = period_totals.setdefault(period, {"revenue": 0.0, "cost": 0.0})
            entry["revenue"] = round(entry["revenue"] + rev, 2)
            entry["cost"] = round(entry["cost"] + cost, 2)

    net_profit = round(explicit_profit_sum if has_explicit_profit else (total_revenue - total_costs), 2)
    profit_margin = round((net_profit / total_revenue) * 100.0, 2) if total_revenue != 0.0 else 0.0
    cost_ratio = round((total_costs / total_revenue) * 100.0, 2) if total_revenue != 0.0 else 0.0

    sorted_cats = dict(sorted(rev_by_cat.items(), key=lambda kv: kv[1], reverse=True)[:10])
    trend_points = [
        {
            "period": p,
            "revenue": vals["revenue"],
            "cost": vals["cost"],
            "net_profit": round(vals["revenue"] - vals["cost"], 2),
        }
        for p, vals in sorted(period_totals.items(), key=lambda kv: kv[0])
    ]

    cash_val = _safe_float(cash_on_hand, 0.0) if cash_on_hand is not None else None
    monthly_burn = max(0.0, total_costs - total_revenue)
    runway_months: Optional[float] = None
    if cash_val is not None:
        if monthly_burn > 0:
            runway_months = round(cash_val / monthly_burn, 1)
        elif net_profit < 0 and total_rows > 0:
            avg_monthly_loss = abs(net_profit) / max(1, len(trend_points) or 1)
            runway_months = round(cash_val / avg_monthly_loss, 1) if avg_monthly_loss > 0 else None

    missing_flags: List[str] = []
    if total_rows == 0:
        missing_flags.append("No transaction rows were provided for KPI calculation.")
    if not cost_known:
        missing_flags.append("Cost/expense values were not explicitly identified; net profit may reflect revenue-only figures.")
    if not sorted_cats:
        missing_flags.append("No category column or non-zero category revenues were detected.")
    if len(trend_points) < 2:
        missing_flags.append("Fewer than 2 time periods were detected; multi-period trend analysis is limited.")
    if cash_val is None:
        missing_flags.append("Cash on hand was not provided; exact cash runway cannot be computed.")

    return {
        "currency": currency,
        "totals": {
            "total_revenue": round(total_revenue, 2),
            "total_costs": round(total_costs, 2),
            "cost_known": cost_known,
            "net_profit": net_profit,
            "profit_margin": profit_margin,
            "cost_ratio": cost_ratio,
        },
        "metadata": {
            "total_rows": total_rows,
            "periods_count": len(trend_points),
        },
        "revenue_by_category": sorted_cats,
        "trend": {"points": trend_points},
        "cash_on_hand": cash_val,
        "runway_months": runway_months,
        "missing_data_flags": missing_flags,
    }


def _normalize_structured_payload(
    raw_obj: Dict[str, Any],
    kpis: Dict[str, Any],
) -> Dict[str, Any]:
    totals = kpis.get("totals") or {}
    cur = kpis.get("currency") or "₦"
    rev = _safe_float(totals.get("total_revenue"), 0.0)
    profit = _safe_float(totals.get("net_profit"), 0.0)
    margin = _safe_float(totals.get("profit_margin"), 0.0)

    default_verdict = (
        f"Recorded revenue is {cur}{rev:,.2f} with net profit of {cur}{profit:,.2f} "
        f"({margin:.1f}% margin) across {kpis.get('metadata', {}).get('total_rows', 0):,} rows."
    )
    default_diag = (
        f"Costs represent { _safe_float(totals.get('cost_ratio'), 0.0):.1f}% of revenue. "
        + (
            f"Estimated cash runway is {kpis['runway_months']} months."
            if kpis.get("runway_months") is not None
            else "Provide cash on hand and recurring monthly spend to estimate runway."
        )
    )

    plan_raw = raw_obj.get("action_plan_30_60_90") if isinstance(raw_obj.get("action_plan_30_60_90"), dict) else {}

    def _str_list(val: Any, fallback: List[str]) -> List[str]:
        if isinstance(val, list):
            cleaned = [str(x).strip() for x in val if str(x).strip()]
            if cleaned:
                return cleaned
        return fallback

    combined_missing = _str_list(raw_obj.get("missing_data_flags"), [])
    for flag in kpis.get("missing_data_flags") or []:
        if flag not in combined_missing:
            combined_missing.append(flag)

    talking_points_raw = raw_obj.get("slide_talking_points")
    talking_points: List[Dict[str, str]] = []
    if isinstance(talking_points_raw, list):
        for item in talking_points_raw:
            if isinstance(item, dict):
                stitle = str(item.get("slide_title") or "").strip()
                stake = str(item.get("key_takeaway") or "").strip()
                if stitle or stake:
                    talking_points.append({"slide_title": stitle or "Key Insight", "key_takeaway": stake})

    if not talking_points:
        talking_points = [
            {"slide_title": "Executive Snapshot", "key_takeaway": default_verdict},
            {"slide_title": "Margin & Cash", "key_takeaway": default_diag},
        ]

    return {
        "executive_verdict": str(raw_obj.get("executive_verdict") or "").strip() or default_verdict,
        "margin_and_cash_diagnosis": str(raw_obj.get("margin_and_cash_diagnosis") or "").strip() or default_diag,
        "anomalies_and_red_flags": _str_list(
            raw_obj.get("anomalies_and_red_flags"),
            ["Review top expense categories and unusual transaction amounts for supporting documentation."],
        ),
        "action_plan_30_60_90": {
            "days_30": _str_list(
                plan_raw.get("days_30"),
                ["Reconcile key ledger entries and verify missing cost or category fields."],
            ),
            "days_60": _str_list(
                plan_raw.get("days_60"),
                ["Tighten high-spend categories and accelerate receivables collection."],
            ),
            "days_90": _str_list(
                plan_raw.get("days_90"),
                ["Review margin progress against targets and build a dedicated cash reserve."],
            ),
        },
        "missing_data_flags": combined_missing,
        "slide_talking_points": talking_points,
    }


def generate_grounded_cfo_report(
    records: List[Dict[str, Any]],
    currency: str = "₦",
    cash_on_hand: Optional[float] = None,
    context_note: str = "",
    model: str = DEFAULT_COHERE_MODEL,
) -> Dict[str, Any]:
    """
    Two-pass CFO report generator:
      Pass 1: Deterministic Python KPI calculation.
      Pass 2: Grounded Cohere structured JSON generation using only computed facts.
    """
    kpis = compute_python_financial_kpis(records=records, currency=currency, cash_on_hand=cash_on_hand)
    api_key = _get_cohere_api_key()

    if not api_key:
        structured = _normalize_structured_payload({}, kpis)
        return {
            "kpis": kpis,
            "structured_advisory": structured,
            "advisory_text": (
                f"**Executive Verdict:** {structured['executive_verdict']}\n\n"
                f"**Margin & Cash Diagnosis:** {structured['margin_and_cash_diagnosis']}"
            ),
            "ai_generated": False,
        }

    client = cohere.ClientV2(api_key=api_key)
    prompt = (
        "You are FINCH, an executive CFO advisor for SMEs. "
        "Use ONLY the verified Python financial facts below. Do not invent numbers or claim missing fields exist.\n\n"
        f"Verified KPIs & Facts:\n{json.dumps(kpis, indent=2)}\n\n"
        f"Additional Context: {context_note or 'None provided.'}\n\n"
        "Return a valid JSON object matching the required schema."
    )

    try:
        response = client.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            response_format={
                "type": "json_object",
                "json_schema": CFO_RESPONSE_SCHEMA,
            },
            temperature=0.2,
        )
        raw_content = ""
        if getattr(response, "message", None) and getattr(response.message, "content", None):
            for block in response.message.content:
                if getattr(block, "text", None):
                    raw_content += block.text
        parsed_obj = _extract_json_object(raw_content)
        structured = _normalize_structured_payload(parsed_obj, kpis)
        ai_generated = bool(parsed_obj)
    except Exception as e:
        print(f"Cohere CFO generation fallback: {e}")
        structured = _normalize_structured_payload({}, kpis)
        ai_generated = False

    red_flags_md = "\n".join(f"- {item}" for item in structured["anomalies_and_red_flags"])
    p30_md = "\n".join(f"- {item}" for item in structured["action_plan_30_60_90"]["days_30"])
    p60_md = "\n".join(f"- {item}" for item in structured["action_plan_30_60_90"]["days_60"])
    p90_md = "\n".join(f"- {item}" for item in structured["action_plan_30_60_90"]["days_90"])

    advisory_text = (
        f"### Executive Verdict\n{structured['executive_verdict']}\n\n"
        f"### Margin & Cash Diagnosis\n{structured['margin_and_cash_diagnosis']}\n\n"
        f"### Anomalies & Red Flags\n{red_flags_md}\n\n"
        f"### 30 / 60 / 90-Day Action Plan\n"
        f"**First 30 Days:**\n{p30_md}\n\n"
        f"**Days 31–60:**\n{p60_md}\n\n"
        f"**Days 61–90:**\n{p90_md}"
    )

    return {
        "kpis": kpis,
        "structured_advisory": structured,
        "advisory_text": advisory_text,
        "ai_generated": ai_generated,
    }


def generate_cfo_advisory_payload(
    records: List[Dict[str, Any]],
    currency: str = "₦",
    cash_on_hand: Optional[float] = None,
    context_note: str = "",
) -> Dict[str, Any]:
    """Convenience wrapper used by API endpoints and callers needing the full advisory payload."""
    return generate_grounded_cfo_report(
        records=records,
        currency=currency,
        cash_on_hand=cash_on_hand,
        context_note=context_note,
    )