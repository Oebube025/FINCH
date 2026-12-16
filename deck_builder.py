"""
deck_builder.py - FINCH 12-Slide Executive PowerPoint Generator
Consumes pre-computed verified_stats from analysis.py without recomputing KPIs.
"""

from __future__ import annotations

import io
from typing import Any, Dict, List, Optional

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

from charts_builder import build_category_bar_png, build_trend_line_png, build_what_if_png

NAVY_HEX = (11, 15, 25)
CARD_HEX = (17, 24, 39)
TEAL_HEX = (12, 166, 159)
GOLD_HEX = (236, 169, 83)
WHITE_HEX = (235, 255, 255)
MUTED_HEX = (148, 163, 184)


def _fit_text(text: str, max_chars: int = 140) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= max_chars:
        return s
    return s[: max_chars - 3].rstrip() + "..."


def _font_size_for_length(text: str, base_pt: int = 13, min_pt: int = 10) -> Pt:
    n = len(str(text or ""))
    if n <= 60:
        return Pt(base_pt)
    if n <= 110:
        return Pt(max(min_pt, base_pt - 1))
    return Pt(min_pt)


def _fmt_money(val: Any, currency: str, fallback: str = "Not available") -> str:
    if val is None:
        return fallback
    try:
        return f"{currency}{float(val):,.2f}"
    except (TypeError, ValueError):
        return fallback


def _fmt_pct(val: Any, fallback: str = "Not available") -> str:
    if val is None:
        return fallback
    try:
        return f"{float(val):.2f}%"
    except (TypeError, ValueError):
        return fallback


def _style_slide_bg(slide: Any) -> None:
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(*NAVY_HEX)


def _add_header(slide: Any, title: str, subtitle: str = "") -> None:
    tb = slide.shapes.add_textbox(Inches(0.6), Inches(0.35), Inches(12.0), Inches(0.85))
    tf = tb.text_frame
    tf.word_wrap = True
    p0 = tf.paragraphs[0]
    p0.text = _fit_text(title, 90)
    p0.font.size = Pt(24)
    p0.font.bold = True
    p0.font.color.rgb = RGBColor(*GOLD_HEX)
    if subtitle:
        p1 = tf.add_paragraph()
        p1.text = _fit_text(subtitle, 130)
        p1.font.size = Pt(12)
        p1.font.color.rgb = RGBColor(*MUTED_HEX)


def _add_bullets(slide: Any, bullets: List[str], left: float = 0.6, top: float = 1.4, width: float = 12.0, height: float = 5.4, max_chars: int = 140) -> None:
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    items = bullets or ["Not available"]
    for idx, raw in enumerate(items[:8]):
        fitted = _fit_text(str(raw), max_chars=max_chars)
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = f"• {fitted}"
        p.font.size = _font_size_for_length(fitted, base_pt=14, min_pt=10)
        p.font.color.rgb = RGBColor(*WHITE_HEX)
        p.space_after = Pt(8)


def _add_picture_safe(slide: Any, png_bytes: bytes, left: float, top: float, width: float, alt_text: str) -> None:
    pic = slide.shapes.add_picture(io.BytesIO(png_bytes), Inches(left), Inches(top), width=Inches(width))
    try:
        pic.name = alt_text[:120]
    except Exception:
        pass


def create_executive_deck(
    verified_stats: Dict[str, Any],
    currency: str = "₦",
    source_filename: str = "dataset",
    simulation_result: Optional[Dict[str, Any]] = None,
    structured_advisory: Optional[Dict[str, Any]] = None,
) -> bytes:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    curr = (currency or "₦").strip() or "₦"
    safe_name = _fit_text(source_filename or "dataset", 42)
    totals = (verified_stats or {}).get("totals") or {}
    meta = (verified_stats or {}).get("metadata") or {}
    rev_by_cat = (verified_stats or {}).get("revenue_by_category") or {}
    trend_pts = ((verified_stats or {}).get("trend") or {}).get("points") or []
    anomalies = (verified_stats or {}).get("anomalies") or []
    warnings = (verified_stats or {}).get("warnings") or []
    adv = structured_advisory or {}

    rev_str = _fmt_money(totals.get("total_revenue"), curr)
    cost_str = _fmt_money(totals.get("total_costs"), curr, fallback="Not available - add a cost/expense column")
    profit_str = _fmt_money(totals.get("net_profit"), curr, fallback="Not available")
    margin_str = _fmt_pct(totals.get("profit_margin"), fallback="Not available")
    burn_str = _fmt_money(totals.get("monthly_burn"), curr, fallback="Not available")
    runway_val = totals.get("runway_months")
    runway_str = f"{float(runway_val):.1f} months" if runway_val is not None else "Not available"

    s1 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s1)
    _add_header(s1, "FINCH Executive Financial Brief", f"Source File: {safe_name}")
    _add_bullets(s1, [
        f"Prepared for dataset: {safe_name}",
        f"Total Records: {meta.get('total_records', 0)} | Data Health Score: {meta.get('data_health_index', 'Not available')}",
        "All figures are derived from verified dataset totals; un-audited management summary.",
    ], top=2.0)

    s2 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s2)
    _add_header(s2, "Core Financial KPIs", "Single-source verified dataset metrics")
    _add_bullets(s2, [
        f"Total Revenue: {rev_str}",
        f"Total Costs / Expenses: {cost_str}",
        f"Net Profit: {profit_str}",
        f"Profit Margin: {margin_str}",
    ])

    s3 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s3)
    _add_header(s3, "Executive Verdict", "High-level business position")
    _add_bullets(s3, [
        adv.get("executive_verdict") or f"Revenue stands at {rev_str} with net profit at {profit_str}.",
        adv.get("margin_and_cash_diagnosis") or f"Margin: {margin_str} | Monthly Burn: {burn_str}",
    ])

    s4 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s4)
    _add_header(s4, "Revenue by Category", "Top categories from verified dataset")
    _add_picture_safe(s4, build_category_bar_png(rev_by_cat, curr, "Category Revenue"), left=0.7, top=1.45, width=7.6, alt_text="Category revenue bar chart")
    cat_lines = [f"{k}: {_fmt_money(v, curr)}" for k, v in list(rev_by_cat.items())[:5]] or ["No category breakdown available."]
    _add_bullets(s4, cat_lines, left=8.5, top=1.5, width=4.3, height=5.0, max_chars=65)

    s5 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s5)
    _add_header(s5, "Period Trend", "Chronological revenue progression")
    _add_picture_safe(s5, build_trend_line_png(trend_pts, curr, "Period Trend"), left=0.7, top=1.45, width=7.6, alt_text="Revenue trend chart")
    t_lines = [f"{p.get('period')}: {_fmt_money(p.get('revenue'), curr)}" for p in trend_pts[-5:]] or ["No time-series periods detected."]
    _add_bullets(s5, t_lines, left=8.5, top=1.5, width=4.3, height=5.0, max_chars=65)

    s6 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s6)
    _add_header(s6, "Cash Runway & Explicit Assumptions", "Liquidity & modeling assumptions")
    sim_profit_val = (simulation_result or {}).get("net_profit")
    sim_runway_val = (simulation_result or {}).get("runway_months")
    _add_bullets(s6, [
        f"Estimated Runway: {runway_str} (Simulated Runway: {f'{float(sim_runway_val):.1f} months' if sim_runway_val is not None else 'Not available'})",
        f"Monthly Net Burn: {burn_str} across {meta.get('periods_detected', 1)} period(s)",
        f"Cash on Hand Input: {_fmt_money(totals.get('cash_on_hand'), curr)}",
        "Assumptions: Runway uses net loss divided by detected periods when net profit is negative; if cost column is absent, profit/margin/burn are Not available.",
        f"Simulated Net Profit (if run): {_fmt_money(sim_profit_val, curr)}",
    ])

    s7 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s7)
    _add_header(s7, "What-If Scenario Simulation", "Baseline vs. adjusted scenario")
    sim_rev_val = (simulation_result or {}).get("revenue", totals.get("total_revenue") or 0.0)
    _add_picture_safe(
        s7,
        build_what_if_png(float(totals.get("total_revenue") or 0.0), float(sim_rev_val or 0.0), totals.get("net_profit"), sim_profit_val, curr),
        left=0.7,
        top=1.45,
        width=7.5,
        alt_text="What-if scenario comparison chart",
    )
    _add_bullets(s7, [
        f"Baseline Revenue: {rev_str} -> Simulated: {_fmt_money(sim_rev_val, curr)}",
        f"Baseline Net Profit: {profit_str} -> Simulated: {_fmt_money(sim_profit_val, curr)}",
    ], left=8.4, top=1.6, width=4.4, height=4.8, max_chars=80)

    s8 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s8)
    _add_header(s8, "Anomalies & Red Flags", "Statistical outliers & risk signals")
    anom_items = [
        f"{a.get('location', 'Row')}: {a.get('column')} = {_fmt_money(a.get('value'), curr)}"
        for a in anomalies[:6]
    ] + list(adv.get("anomalies_and_red_flags") or [])[:3]
    _add_bullets(s8, anom_items or ["No statistical anomalies detected."])

    s9 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s9)
    _add_header(s9, "Data Quality & Missing Data Flags", "Reliability audit")
    health_items = [
        f"Data Health Index: {meta.get('data_health_index', 'Not available')} ({meta.get('health_label', '')})",
        f"Missing Cells: {meta.get('missing_cells', 0)} | Duplicate Rows: {meta.get('duplicate_rows', 0)}",
    ] + [str(w) for w in warnings[:5]] + [str(m) for m in (adv.get("missing_data_flags") or [])[:3]]
    _add_bullets(s9, list(dict.fromkeys(health_items)))

    s10 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s10)
    _add_header(s10, "30 / 60 / 90-Day Action Plan", "Prioritized execution roadmap")
    plan = adv.get("action_plan_30_60_90") or {}
    plan_bullets = (
        [f"[30d] {x}" for x in (plan.get("days_30") or [])[:2]]
        + [f"[60d] {x}" for x in (plan.get("days_60") or [])[:2]]
        + [f"[90d] {x}" for x in (plan.get("days_90") or [])[:2]]
    )
    _add_bullets(s10, plan_bullets or ["Verify financial records, monitor margins weekly, and review cash runway monthly."])

    s11 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s11)
    _add_header(s11, "Key Leadership Talking Points", "Summary takeaways")
    tp_bullets = [
        f"{tp.get('slide_title', 'Point')}: {tp.get('key_takeaway', '')}"
        for tp in (adv.get("slide_talking_points") or [])[:6]
    ]
    _add_bullets(s11, tp_bullets or [f"Revenue: {rev_str}", f"Profit: {profit_str}", f"Margin: {margin_str}"])

    s12 = prs.slides.add_slide(blank_layout)
    _style_slide_bg(s12)
    _add_header(s12, "Governance & Disclaimer", "FINCH audit trail")
    _add_bullets(s12, [
        f"Dataset: {safe_name}",
        "Generated from user-supplied spreadsheets; no figures are fabricated or audited externally.",
        "Confirm accounting entries with a qualified accountant before external filing.",
    ])

    out = io.BytesIO()
    prs.save(out)
    out.seek(0)
    return out.getvalue()