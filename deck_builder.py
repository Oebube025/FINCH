"""
deck_builder.py - Grounded 12-Slide Executive CFO PowerPoint Generator for FINCH
"""
from io import BytesIO
from typing import Any, Dict, List, Optional

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

# FINCH Palette (#0B0F19 background, teal, gold, crisp light text)
BG_COLOR = RGBColor(11, 15, 25)
CARD_COLOR = RGBColor(17, 24, 39)
TEAL_COLOR = RGBColor(12, 166, 159)
GOLD_COLOR = RGBColor(236, 169, 83)
TEXT_COLOR = RGBColor(235, 255, 255)
MUTED_COLOR = RGBColor(180, 196, 212)
WARN_COLOR = RGBColor(245, 158, 11)
BORDER_TEAL = RGBColor(24, 118, 116)


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        num = float(val)
        return default if num != num else num
    except (TypeError, ValueError):
        return default


def _fmt_money(val: Any, currency: str = "₦") -> str:
    num = _safe_float(val, 0.0)
    sign = "-" if num < 0 else ""
    return f"{sign}{currency}{abs(num):,.2f}"


def _normalize_facts(facts: Dict[str, Any], filename: str = "Dataset") -> Dict[str, Any]:
    """Builds a single, consistent metric dictionary for all 12 slides."""
    totals = facts.get("totals") or {}
    meta = facts.get("metadata") or {}
    kpis_in = facts.get("kpis") or {}

    revenue = _safe_float(totals.get("total_revenue", kpis_in.get("total_revenue")), 0.0)
    costs = _safe_float(totals.get("total_costs", kpis_in.get("total_costs")), 0.0)
    cost_known = bool(totals.get("cost_known", costs > 0))

    if totals.get("net_profit") is not None:
        net_profit = round(_safe_float(totals.get("net_profit")), 2)
    elif kpis_in.get("net_profit") is not None:
        net_profit = round(_safe_float(kpis_in.get("net_profit")), 2)
    else:
        net_profit = round(revenue - costs, 2)

    if totals.get("profit_margin") is not None and _safe_float(totals.get("profit_margin")) != 0.0:
        net_margin_pct = round(_safe_float(totals.get("profit_margin")), 2)
    elif revenue > 0:
        net_margin_pct = round((net_profit / revenue) * 100.0, 2)
    else:
        net_margin_pct = 0.0

    cost_to_rev_ratio = round(costs / revenue, 2) if revenue > 0 else 0.0
    cost_pct_of_rev = round((costs / revenue) * 100.0, 2) if revenue > 0 else 0.0

    monthly_deficit = round(max(0.0, costs - revenue), 2)
    cash_raw = facts.get("cash_on_hand", kpis_in.get("cash_on_hand"))
    cash_val: Optional[float] = _safe_float(cash_raw) if cash_raw is not None else None

    if cash_val is not None and cash_val >= 0:
        if monthly_deficit > 0:
            runway_text = f"~{cash_val / monthly_deficit:.1f} months (at current deficit)"
        else:
            runway_text = "No cost-over-revenue deficit on current totals"
    else:
        runway_text = "Cash balance not provided (runway not calculated)"

    rev_by_cat = facts.get("revenue_by_category") or {}
    clean_cats: List[tuple[str, float]] = []
    if isinstance(rev_by_cat, dict):
        for k, v in rev_by_cat.items():
            label = str(k).strip()
            amount = round(_safe_float(v, 0.0), 2)
            if label and amount != 0.0:
                clean_cats.append((label, amount))
    clean_cats.sort(key=lambda item: abs(item[1]), reverse=True)

    trend_points_raw = (facts.get("trend") or {}).get("points") or []
    clean_trend: List[tuple[str, float]] = []
    if isinstance(trend_points_raw, list):
        for pt in trend_points_raw:
            if isinstance(pt, dict):
                period = str(pt.get("period") or pt.get("label") or "").strip()
                val = round(
                    _safe_float(
                        pt.get("value") if pt.get("value") is not None else pt.get("revenue"),
                        0.0,
                    ),
                    2,
                )
                if period:
                    clean_trend.append((period, val))

    # Deterministic scenarios grounded in revenue and costs
    scen_a_rev = round(revenue, 2)
    scen_a_cost = round(costs * 0.60, 2)
    scen_a_profit = round(scen_a_rev - scen_a_cost, 2)
    scen_a_margin = round((scen_a_profit / scen_a_rev) * 100.0, 1) if scen_a_rev > 0 else 0.0

    scen_b_rev = round(revenue * 1.40, 2)
    scen_b_cost = round(costs * 1.10, 2)
    scen_b_profit = round(scen_b_rev - scen_b_cost, 2)
    scen_b_margin = round((scen_b_profit / scen_b_rev) * 100.0, 1) if scen_b_rev > 0 else 0.0

    scen_c_rev = round(revenue * 1.20, 2)
    scen_c_cost = round(costs * 0.75, 2)
    scen_c_profit = round(scen_c_rev - scen_c_cost, 2)
    scen_c_margin = round((scen_c_profit / scen_c_rev) * 100.0, 1) if scen_c_rev > 0 else 0.0

    health_score = _safe_float(meta.get("data_health_index"), 0.0)
    total_rows = int(_safe_float(meta.get("total_rows"), 0))
    missing_cells = int(_safe_float(meta.get("missing_cells"), 0))
    dup_rows = int(_safe_float(meta.get("duplicate_rows"), 0))
    anomaly_count = int(_safe_float(meta.get("anomaly_count"), len(facts.get("anomalies") or [])))

    structured = facts.get("structured_advisory") or {}
    talking_points = facts.get("slide_talking_points") or structured.get("slide_talking_points") or []

    missing_flags: List[str] = [str(x).strip() for x in (structured.get("missing_data_flags") or []) if str(x).strip()]
    if not clean_cats:
        missing_flags.append("No category breakdown was available in the uploaded dataset.")
    if len(clean_trend) < 2:
        missing_flags.append("Fewer than two time periods were available for period-over-period trend.")
    if cash_val is None:
        missing_flags.append("Cash balance on hand was not provided; runway months are omitted.")

    dedup_flags: List[str] = []
    seen = set()
    for flag in missing_flags:
        key = flag.lower()
        if key not in seen:
            seen.add(key)
            dedup_flags.append(flag)

    return {
        "filename": filename,
        "revenue": revenue,
        "costs": costs,
        "cost_known": cost_known,
        "net_profit": net_profit,
        "net_margin_pct": net_margin_pct,
        "cost_to_rev_ratio": cost_to_rev_ratio,
        "cost_pct_of_rev": cost_pct_of_rev,
        "monthly_deficit": monthly_deficit,
        "cash_val": cash_val,
        "runway_text": runway_text,
        "categories": clean_cats,
        "trend": clean_trend,
        "scenarios": [
            ("Cost Cut (-40% Costs, Flat Rev)", scen_a_rev, scen_a_cost, scen_a_profit, scen_a_margin),
            ("Volume Growth (+40% Rev, +10% Costs)", scen_b_rev, scen_b_cost, scen_b_profit, scen_b_margin),
            ("Balanced Turnaround (+20% Rev, -25% Costs)", scen_c_rev, scen_c_cost, scen_c_profit, scen_c_margin),
        ],
        "health_score": health_score,
        "total_rows": total_rows,
        "missing_cells": missing_cells,
        "dup_rows": dup_rows,
        "anomaly_count": anomaly_count,
        "anomalies": facts.get("anomalies") or [],
        "structured": structured if isinstance(structured, dict) else {},
        "talking_points": talking_points if isinstance(talking_points, list) else [],
        "missing_flags": dedup_flags,
    }


def _set_bg(slide):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = BG_COLOR


def _add_header(slide, tag: str, title: str, subtitle: str = ""):
    tb_tag = slide.shapes.add_textbox(Inches(0.65), Inches(0.32), Inches(12.0), Inches(0.32))
    p_tag = tb_tag.text_frame.paragraphs[0]
    p_tag.text = tag.upper()
    p_tag.font.size = Pt(11)
    p_tag.font.bold = True
    p_tag.font.color.rgb = TEAL_COLOR

    tb_title = slide.shapes.add_textbox(Inches(0.65), Inches(0.64), Inches(12.0), Inches(0.52))
    tf_title = tb_title.text_frame
    tf_title.word_wrap = True
    p_title = tf_title.paragraphs[0]
    p_title.text = title
    p_title.font.size = Pt(25)
    p_title.font.bold = True
    p_title.font.color.rgb = TEXT_COLOR

    if subtitle:
        tb_sub = slide.shapes.add_textbox(Inches(0.65), Inches(1.18), Inches(12.0), Inches(0.36))
        tf_sub = tb_sub.text_frame
        tf_sub.word_wrap = True
        p_sub = tf_sub.paragraphs[0]
        p_sub.text = subtitle
        p_sub.font.size = Pt(12.5)
        p_sub.font.color.rgb = MUTED_COLOR


def _add_card(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    heading: str,
    bullets: List[str],
    accent: RGBColor = TEAL_COLOR,
):
    panel = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    panel.fill.solid()
    panel.fill.fore_color.rgb = CARD_COLOR
    panel.line.color.rgb = accent
    panel.line.width = Pt(1.25)

    tb = slide.shapes.add_textbox(Inches(left + 0.22), Inches(top + 0.16), Inches(width - 0.44), Inches(height - 0.30))
    tf = tb.text_frame
    tf.word_wrap = True

    p0 = tf.paragraphs[0]
    p0.text = heading
    p0.font.size = Pt(14.5)
    p0.font.bold = True
    p0.font.color.rgb = accent
    p0.space_after = Pt(6)

    for b in bullets:
        p = tf.add_paragraph()
        p.text = f"• {b}"
        p.font.size = Pt(12)
        p.font.color.rgb = TEXT_COLOR
        p.space_after = Pt(4)


def create_executive_deck(facts: Dict[str, Any], currency: str = "₦", filename: str = "Dataset") -> bytes:
    """Generates a 12-slide executive CFO deck with consistent numbers and grounded data status."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    d = _normalize_facts(facts, filename=filename)
    rev_str = _fmt_money(d["revenue"], currency)
    cost_str = _fmt_money(d["costs"], currency)
    profit_str = _fmt_money(d["net_profit"], currency)
    margin_str = f"{d['net_margin_pct']:.2f}%"
    structured = d["structured"]

    # Slide 1: Cover & Executive Snapshot
    s1 = prs.slides.add_slide(blank)
    _set_bg(s1)
    _add_header(
        s1,
        "FINCH Executive CFO Report",
        f"Financial Diagnostic: {d['filename']}",
        f"Net Margin: {margin_str}  |  Net Profit: {profit_str}  |  Records: {d['total_rows']:,}",
    )
    _add_card(
        s1, 0.65, 1.75, 5.85, 4.9,
        "Core Financial Position",
        [
            f"Total Revenue: {rev_str}",
            f"Total Costs: {cost_str}" if d["cost_known"] else "Total Costs: Not explicitly mapped",
            f"Net Profit: {profit_str} ({margin_str} margin)",
            f"Cost-to-Revenue Ratio: {d['cost_to_rev_ratio']:.2f}x ({d['cost_pct_of_rev']:.1f}%)",
        ],
        TEAL_COLOR,
    )
    verdict = structured.get("executive_verdict") or (
        f"Reported net profit is {profit_str} ({margin_str} margin) on {rev_str} revenue and {cost_str} costs."
    )
    _add_card(
        s1, 6.8, 1.75, 5.85, 4.9,
        "Executive Verdict & Data Readiness",
        [verdict, f"Missing Data Flags Identified: {len(d['missing_flags'])}"],
        GOLD_COLOR,
    )

    # Slide 2: Core KPIs
    s2 = prs.slides.add_slide(blank)
    _set_bg(s2)
    _add_header(s2, "Slide 02 • Core Metrics", "Revenue, Costs & Net Margin", "Verified totals from the cleaned dataset")
    _add_card(
        s2, 0.65, 1.75, 12.0, 4.9,
        "Key Financial Metrics",
        [
            f"Total Revenue: {rev_str}",
            f"Total Costs: {cost_str}",
            f"Net Profit: {profit_str}",
            f"Net Profit Margin: {margin_str}",
            f"Data Health Index: {d['health_score']:.0f} / 100",
        ],
        TEAL_COLOR,
    )

    # Slide 3: Category Distribution
    s3 = prs.slides.add_slide(blank)
    _set_bg(s3)
    _add_header(s3, "Slide 03 • Category Breakdown", "Segment & Category Distribution", "Only shows categories present in the dataset")
    if d["categories"]:
        cat_lines = [f"{name}: {_fmt_money(amt, currency)}" for name, amt in d["categories"][:8]]
    else:
        cat_lines = [
            "No category column was mapped in this dataset.",
            "Category concentration is marked unavailable rather than estimated.",
        ]
    _add_card(s3, 0.65, 1.75, 12.0, 4.9, "Category Totals", cat_lines, GOLD_COLOR)

    # Slide 4: Chronological Trend
    s4 = prs.slides.add_slide(blank)
    _set_bg(s4)
    _add_header(s4, "Slide 04 • Performance Trends", "Period-over-Period Trajectory", "Only shows chronological periods detected in the dataset")
    if len(d["trend"]) >= 2:
        trend_lines = [f"{period}: {_fmt_money(val, currency)}" for period, val in d["trend"][-8:]]
    else:
        trend_lines = [
            "Fewer than two chronological periods were available in this file.",
            "Include a date or reporting period column to compute period-over-period changes.",
        ]
    _add_card(s4, 0.65, 1.75, 12.0, 4.9, "Period Series", trend_lines, TEAL_COLOR)

    # Slide 5: Cost Architecture
    s5 = prs.slides.add_slide(blank)
    _set_bg(s5)
    _add_header(s5, "Slide 05 • Cost Architecture", "Cost Load & Margin Diagnosis", "Grounded in recorded cost figures and CFO margin analysis")
    diag_text = structured.get("margin_and_cash_diagnosis") or (
        f"Costs total {cost_str} ({d['cost_pct_of_rev']:.1f}% of revenue), leaving {profit_str} in net profit."
    )
    _add_card(
        s5, 0.65, 1.75, 12.0, 4.9,
        "Cost & Margin Summary",
        [
            f"Total Revenue: {rev_str}",
            f"Total Costs: {cost_str}",
            f"Cost-to-Revenue Ratio: {d['cost_to_rev_ratio']:.2f}x",
            diag_text,
        ],
        GOLD_COLOR,
    )

    # Slide 6: Cash & Runway
    s6 = prs.slides.add_slide(blank)
    _set_bg(s6)
    _add_header(s6, "Slide 06 • Cash & Runway", "Deficit Exposure & Liquidity Runway", "Explicitly flags missing cash balances instead of guessing runway")
    _add_card(
        s6, 0.65, 1.75, 12.0, 4.9,
        "Cash & Runway Status",
        [
            f"Cost-over-Revenue Deficit (when costs > revenue): {_fmt_money(d['monthly_deficit'], currency)}",
            f"Cash on Hand Provided: {_fmt_money(d['cash_val'], currency)}" if d["cash_val"] is not None else "Cash on Hand Provided: Not supplied",
            f"Runway Status: {d['runway_text']}",
        ],
        TEAL_COLOR,
    )

    # Slide 7: Anomalies & Red Flags
    s7 = prs.slides.add_slide(blank)
    _set_bg(s7)
    _add_header(s7, "Slide 07 • Risk & Anomalies", "Detected Outliers & Red Flags", "Exceptions flagged by statistical checks and CFO review")
    red_flags: List[str] = [str(x).strip() for x in (structured.get("anomalies_and_red_flags") or []) if str(x).strip()]
    for a in (d["anomalies"] or [])[:4]:
        red_flags.append(f"Statistical outlier: {a}")
    if not red_flags:
        red_flags = [f"Detected outlier count: {d['anomaly_count']}. Inspect extreme rows in the source file."]
    _add_card(s7, 0.65, 1.75, 12.0, 4.9, "Red Flags & Exceptions", red_flags[:6], WARN_COLOR)

    # Slide 8: Sensitivity Scenarios
    s8 = prs.slides.add_slide(blank)
    _set_bg(s8)
    _add_header(s8, "Slide 08 • Scenario Forecast", "Sensitivity Scenarios", "Deterministic adjustments applied to verified revenue and costs")
    scen_lines = [
        f"{label}: Rev {_fmt_money(r, currency)} | Cost {_fmt_money(c, currency)} | Net {_fmt_money(p, currency)} ({m:.1f}% margin)"
        for label, r, c, p, m in d["scenarios"]
    ]
    _add_card(s8, 0.65, 1.75, 12.0, 4.9, "Modeled Cases", scen_lines, GOLD_COLOR)

    # Slide 9: Data Governance & Missing Data Flags
    s9 = prs.slides.add_slide(blank)
    _set_bg(s9)
    _add_header(s9, "Slide 09 • Data Governance", "Ledger Completeness & Missing Data Flags", "Transparent accounting of data health and gaps")
    gov_lines = [
        f"Data Health Score: {d['health_score']:.0f}/100 across {d['total_rows']:,} rows",
        f"Missing Cells: {d['missing_cells']:,}  |  Duplicate Rows: {d['dup_rows']:,}",
    ] + [f"Flag: {mf}" for mf in d["missing_flags"][:5]]
    _add_card(s9, 0.65, 1.75, 12.0, 4.9, "Governance & Gaps", gov_lines, TEAL_COLOR)

    # Slide 10: 30 / 60 / 90-Day Action Plan
    s10 = prs.slides.add_slide(blank)
    _set_bg(s10)
    _add_header(s10, "Slide 10 • Action Roadmap", "30 / 60 / 90-Day Execution Plan", "Concrete steps grounded in verified figures and flags")
    plan = structured.get("action_plan_30_60_90") or {}
    p30 = [str(x).strip() for x in (plan.get("days_30") or []) if str(x).strip()] or ["Audit top expense lines and verify missing fields."]
    p60 = [str(x).strip() for x in (plan.get("days_60") or []) if str(x).strip()] or ["Review vendor pricing and margin drivers."]
    p90 = [str(x).strip() for x in (plan.get("days_90") or []) if str(x).strip()] or ["Track net margin and cash buffer against targets."]
    _add_card(s10, 0.65, 1.75, 3.82, 4.9, "First 30 Days", p30[:3], TEAL_COLOR)
    _add_card(s10, 4.76, 1.75, 3.82, 4.9, "Days 31–60", p60[:3], GOLD_COLOR)
    _add_card(s10, 8.87, 1.75, 3.82, 4.9, "Days 61–90", p90[:3], TEAL_COLOR)

    # Slide 11: Board Talking Points
    s11 = prs.slides.add_slide(blank)
    _set_bg(s11)
    _add_header(s11, "Slide 11 • Board Talking Points", "Key Takeaways for Leadership", "Structured talking points from the CFO advisory")
    tp_lines: List[str] = []
    for item in d["talking_points"][:6]:
        if isinstance(item, dict):
            tp_lines.append(f"{item.get('slide_title', 'Topic')}: {item.get('key_takeaway', '')}")
    if not tp_lines:
        tp_lines = [
            f"Verified position: {rev_str} revenue, {cost_str} costs, {profit_str} net profit ({margin_str} margin).",
            "Supply category, date period, and cash-on-hand inputs to expand segment and runway coverage.",
        ]
    _add_card(s11, 0.65, 1.75, 12.0, 4.9, "Leadership Talking Points", tp_lines, GOLD_COLOR)

    # Slide 12: Closing & Verification
    s12 = prs.slides.add_slide(blank)
    _set_bg(s12)
    _add_header(
        s12,
        "Slide 12 • Verification & Next Steps",
        "Audit Complete • FINCH CFO Workspace",
        "All metrics above reflect deterministic Python calculations and reported dataset fields.",
    )
    _add_card(
        s12, 0.65, 1.75, 12.0, 4.9,
        "Pre-Board Checklist",
        [
            "Confirm source columns for revenue, costs, categories, dates, and cash balances.",
            "Re-run the FINCH audit after updating assumptions or uploading a revised ledger.",
            "Save each run in Audit History to compare period-over-period performance.",
        ],
        TEAL_COLOR,
    )

    out = BytesIO()
    prs.save(out)
    out.seek(0)
    return out.getvalue()