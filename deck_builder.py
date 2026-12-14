"""
deck_builder.py - FINCH 12-Slide Executive Presentation Generator
Builds a 12-slide PowerPoint (.pptx) deck using:
- Strict FINCH palette (#0B0F19 canvas, #111827 clay cards, #0CA69F teal, #ECA953 gold, #EBFFFF ice white)
- Claymorphic rounded cards with soft outer shadow & top rim highlight
- Static claymorphic Matplotlib charts from charts_builder.py embedded into slides
- Plain-English explanations alongside finance terms, single-source-of-truth metrics, and honest empty states
"""
from io import BytesIO
from typing import Any, Dict, List, Optional

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from charts_builder import (
    build_clay_category_chart,
    build_clay_trend_chart,
    build_clay_what_if_chart,
)

# --- Strict FINCH Palette ---
BG_RGB = RGBColor(11, 15, 25)         # #0B0F19
SURFACE_RGB = RGBColor(17, 24, 39)    # #111827
TEAL_RGB = RGBColor(12, 166, 159)     # #0CA69F
GOLD_RGB = RGBColor(236, 169, 83)     # #ECA953
TEXT_RGB = RGBColor(235, 255, 255)    # #EBFFFF
MUTED_RGB = RGBColor(159, 179, 200)   # #9FB3C8
SHADOW_RGB = RGBColor(6, 9, 17)       # #060911


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        f = float(val)
        return default if f != f else f  # NaN guard
    except (TypeError, ValueError):
        return default


def _configure_text_frame(tf, margin_lr: float = 0.05, margin_tb: float = 0.04, vertical: MSO_ANCHOR = MSO_ANCHOR.TOP):
    tf.word_wrap = True
    tf.margin_left = Inches(margin_lr)
    tf.margin_right = Inches(margin_lr)
    tf.margin_top = Inches(margin_tb)
    tf.margin_bottom = Inches(margin_tb)
    tf.vertical_anchor = vertical
    return tf


def _normalize_facts(facts: Dict[str, Any], scenarios: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Normalizes incoming audit facts without inventing missing metrics or breaking grounded net_profit."""
    raw_totals = facts.get("totals") if isinstance(facts.get("totals"), dict) else {}
    rev = _to_float(raw_totals.get("total_revenue"), 0.0)
    costs = _to_float(raw_totals.get("total_costs"), 0.0)
    cost_known = bool(raw_totals.get("cost_known", costs > 0.0))

    if "net_profit" in raw_totals and raw_totals.get("net_profit") is not None:
        net_profit = _to_float(raw_totals.get("net_profit"), rev - costs)
    else:
        net_profit = rev - costs

    if "profit_margin" in raw_totals and raw_totals.get("profit_margin") is not None:
        margin = _to_float(raw_totals.get("profit_margin"), 0.0)
    else:
        margin = (net_profit / rev * 100.0) if rev != 0.0 else 0.0

    meta = facts.get("metadata") if isinstance(facts.get("metadata"), dict) else {}
    total_rows = int(_to_float(meta.get("total_rows"), 0))
    health_score = int(round(_to_float(meta.get("data_health_index"), 0)))
    missing_cells = int(_to_float(meta.get("missing_cells"), 0))
    dup_rows = int(_to_float(meta.get("duplicate_rows"), 0))
    anomaly_count = int(_to_float(meta.get("anomaly_count"), 0))

    rbc_raw = facts.get("revenue_by_category") if isinstance(facts.get("revenue_by_category"), dict) else {}
    rev_by_cat: Dict[str, float] = {}
    for k, v in rbc_raw.items():
        if str(k).strip():
            rev_by_cat[str(k).strip()] = _to_float(v, 0.0)

    trend_raw = facts.get("trend") if isinstance(facts.get("trend"), dict) else {}
    trend_points = trend_raw.get("points") if isinstance(trend_raw.get("points"), list) else []

    anomalies = facts.get("anomalies") if isinstance(facts.get("anomalies"), list) else []
    cash_on_hand = facts.get("cash_on_hand")
    cash_val = _to_float(cash_on_hand, 0.0) if cash_on_hand is not None else None

    structured = facts.get("structured_advisory") if isinstance(facts.get("structured_advisory"), dict) else {}
    talking_points = facts.get("slide_talking_points")
    if not isinstance(talking_points, list):
        talking_points = structured.get("slide_talking_points") if isinstance(structured.get("slide_talking_points"), list) else []

    plan_30_60_90 = structured.get("action_plan_30_60_90") if isinstance(structured.get("action_plan_30_60_90"), dict) else {}
    missing_flags = structured.get("missing_data_flags") if isinstance(structured.get("missing_data_flags"), list) else []

    active_wi = facts.get("active_what_if") if isinstance(facts.get("active_what_if"), dict) else None
    sc_list = scenarios if isinstance(scenarios, list) else []

    return {
        "rev": rev,
        "costs": costs,
        "cost_known": cost_known,
        "net_profit": net_profit,
        "margin": margin,
        "total_rows": total_rows,
        "health_score": health_score,
        "missing_cells": missing_cells,
        "dup_rows": dup_rows,
        "anomaly_count": anomaly_count,
        "rev_by_cat": rev_by_cat,
        "trend_points": trend_points,
        "anomalies": anomalies,
        "cash_on_hand": cash_val,
        "verdict": structured.get("executive_verdict") or "",
        "diagnosis": structured.get("margin_and_cash_diagnosis") or "",
        "anomalies_notes": structured.get("anomalies_and_red_flags") or [],
        "plan_30_60_90": plan_30_60_90,
        "missing_flags": missing_flags,
        "talking_points": talking_points,
        "active_wi": active_wi,
        "scenarios": sc_list,
    }


def _set_bg(slide):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = BG_RGB


def _add_clay_card(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    accent_rgb: RGBColor = TEAL_RGB,
):
    """Adds a claymorphic rounded card with offset drop shadow and top rim accent."""
    shadow = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(left + 0.04),
        Inches(top + 0.06),
        Inches(width),
        Inches(height),
    )
    shadow.fill.solid()
    shadow.fill.fore_color.rgb = SHADOW_RGB
    shadow.line.fill.background()

    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(left),
        Inches(top),
        Inches(width),
        Inches(height),
    )
    card.fill.solid()
    card.fill.fore_color.rgb = SURFACE_RGB
    card.line.color.rgb = accent_rgb
    card.line.width = Pt(1.5)

    rim = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(left + 0.14),
        Inches(top + 0.02),
        Inches(max(width - 0.28, 0.2)),
        Inches(0.04),
    )
    rim.fill.solid()
    rim.fill.fore_color.rgb = GOLD_RGB if accent_rgb == GOLD_RGB else TEXT_RGB
    rim.line.fill.background()

    return card


def _add_header(slide, eyebrow: str, title: str, subtitle: str = "", slide_num: Optional[int] = None):
    tb = slide.shapes.add_textbox(Inches(0.75), Inches(0.35), Inches(11.0), Inches(1.15))
    tf = _configure_text_frame(tb.text_frame, margin_lr=0.0, margin_tb=0.0)

    p0 = tf.paragraphs[0]
    p0.text = eyebrow.upper()
    p0.font.size = Pt(10)
    p0.font.bold = True
    p0.font.color.rgb = GOLD_RGB

    p1 = tf.add_paragraph()
    p1.text = title
    p1.font.size = Pt(24)
    p1.font.bold = True
    p1.font.color.rgb = TEXT_RGB

    if subtitle:
        p2 = tf.add_paragraph()
        p2.text = subtitle
        p2.font.size = Pt(11)
        p2.font.color.rgb = MUTED_RGB

    if slide_num is not None:
        nb = slide.shapes.add_textbox(Inches(11.85), Inches(0.4), Inches(0.85), Inches(0.4))
        ntf = _configure_text_frame(nb.text_frame, margin_lr=0.0, margin_tb=0.0)
        np0 = ntf.paragraphs[0]
        np0.alignment = PP_ALIGN.RIGHT
        np0.text = f"{slide_num} / 12"
        np0.font.size = Pt(11)
        np0.font.bold = True
        np0.font.color.rgb = TEAL_RGB


def _add_kpi_card(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    plain_label: str,
    value_text: str,
    note_text: str,
    accent_rgb: RGBColor = TEAL_RGB,
):
    _add_clay_card(slide, left, top, width, height, accent_rgb=accent_rgb)
    tb = slide.shapes.add_textbox(Inches(left + 0.18), Inches(top + 0.14), Inches(width - 0.36), Inches(height - 0.22))
    tf = _configure_text_frame(tb.text_frame, margin_lr=0.04, margin_tb=0.02, vertical=MSO_ANCHOR.TOP)

    p_lbl = tf.paragraphs[0]
    p_lbl.text = plain_label.upper()
    p_lbl.font.size = Pt(9.5)
    p_lbl.font.bold = True
    p_lbl.font.color.rgb = MUTED_RGB

    p_val = tf.add_paragraph()
    p_val.text = value_text
    p_val.font.size = Pt(19)
    p_val.font.bold = True
    p_val.font.color.rgb = GOLD_RGB if accent_rgb == GOLD_RGB else TEXT_RGB

    p_note = tf.add_paragraph()
    p_note.text = note_text
    p_note.font.size = Pt(9.5)
    p_note.font.color.rgb = MUTED_RGB


def _write_bullets(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    heading: str,
    bullets: List[str],
    heading_color: RGBColor = GOLD_RGB,
):
    _add_clay_card(slide, left, top, width, height, accent_rgb=heading_color)
    tb = slide.shapes.add_textbox(Inches(left + 0.25), Inches(top + 0.18), Inches(width - 0.5), Inches(height - 0.3))
    tf = _configure_text_frame(tb.text_frame, margin_lr=0.04, margin_tb=0.02, vertical=MSO_ANCHOR.TOP)

    p_h = tf.paragraphs[0]
    p_h.text = heading.upper()
    p_h.font.size = Pt(11.5)
    p_h.font.bold = True
    p_h.font.color.rgb = heading_color

    for b in bullets:
        p = tf.add_paragraph()
        p.text = f"• {b}"
        p.font.size = Pt(12)
        p.font.color.rgb = TEXT_RGB
        p.space_before = Pt(5)


def _add_chart_image(slide, png_bytes: Optional[bytes], left: float, top: float, width: float):
    if png_bytes:
        slide.shapes.add_picture(BytesIO(png_bytes), Inches(left), Inches(top), width=Inches(width))
    else:
        _add_clay_card(slide, left, top, width, 4.6, accent_rgb=TEAL_RGB)
        tb = slide.shapes.add_textbox(Inches(left + 0.3), Inches(top + 1.8), Inches(width - 0.6), Inches(1.0))
        tf = _configure_text_frame(tb.text_frame, vertical=MSO_ANCHOR.MIDDLE)
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        p.text = "Chart data not available in this dataset."
        p.font.size = Pt(12)
        p.font.color.rgb = MUTED_RGB


def create_executive_deck(
    facts: Dict[str, Any],
    currency: str = "₦",
    filename: str = "Dataset",
    scenarios: Optional[List[Dict[str, Any]]] = None,
) -> bytes:
    """Generates a 12-slide FINCH executive PowerPoint deck with static claymorphic charts."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    d = _normalize_facts(facts or {}, scenarios=scenarios)
    rev_str = f"{currency}{d['rev']:,.2f}"
    cost_str = f"{currency}{d['costs']:,.2f}" if d["cost_known"] else "Not provided in file"
    profit_str = (
        f"{currency}{d['net_profit']:,.2f}"
        if (d["cost_known"] or "net_profit" in (facts.get("totals") or {}))
        else "Not available"
    )
    margin_str = f"{d['margin']:.1f}%"

    has_categories = bool(d["rev_by_cat"])
    has_trend = len(d["trend_points"]) >= 2

    wi = d["active_wi"]
    has_what_if = bool(wi) or bool(d["scenarios"])
    if wi:
        sim_rev = _to_float(wi.get("rev"), d["rev"])
        sim_cost = _to_float(wi.get("cost"), d["costs"])
        sim_profit = _to_float(wi.get("profit"), sim_rev - sim_cost)
    elif d["scenarios"]:
        first_sc = d["scenarios"][0]
        sim_rev = _to_float(first_sc.get("revenue"), d["rev"])
        sim_cost = _to_float(first_sc.get("costs"), d["costs"])
        sim_profit = _to_float(first_sc.get("net_profit"), sim_rev - sim_cost)
    else:
        sim_rev = d["rev"]
        sim_cost = d["costs"]
        sim_profit = d["net_profit"]

    cat_png = build_clay_category_chart(d["rev_by_cat"], currency=currency) if has_categories else None
    trend_png = build_clay_trend_chart(d["trend_points"], currency=currency) if has_trend else None
    what_if_png = (
        build_clay_what_if_chart(
            base_rev=d["rev"],
            base_cost=d["costs"],
            base_profit=d["net_profit"],
            sim_rev=sim_rev,
            sim_cost=sim_cost,
            sim_profit=sim_profit,
            currency=currency,
        )
        if has_what_if
        else None
    )

    # --- Slide 1: Cover Slide ---
    s1 = prs.slides.add_slide(blank)
    _set_bg(s1)
    _add_clay_card(s1, 0.9, 1.35, 11.5, 4.7, accent_rgb=GOLD_RGB)
    tb1 = s1.shapes.add_textbox(Inches(1.35), Inches(1.75), Inches(10.6), Inches(3.9))
    tf1 = _configure_text_frame(tb1.text_frame)

    p = tf1.paragraphs[0]
    p.text = "FINCH EXECUTIVE CFO REPORT"
    p.font.size = Pt(13)
    p.font.bold = True
    p.font.color.rgb = GOLD_RGB

    p = tf1.add_paragraph()
    p.text = f"Plain-English Financial Audit: {filename}"
    p.font.size = Pt(32)
    p.font.bold = True
    p.font.color.rgb = TEXT_RGB
    p.space_before = Pt(8)

    p = tf1.add_paragraph()
    p.text = (
        f"Money Coming In (Revenue): {rev_str}  •  Money Left Over (Net Profit): {profit_str}  •  "
        f"Share Kept (Profit Margin): {margin_str}"
    )
    p.font.size = Pt(14)
    p.font.color.rgb = TEAL_RGB
    p.space_before = Pt(14)

    p = tf1.add_paragraph()
    p.text = (
        "Written in everyday language so anyone on the team can read what happened, "
        "see what-if scenarios, and follow a clear 30 / 60 / 90-day plan."
    )
    p.font.size = Pt(13)
    p.font.color.rgb = MUTED_RGB
    p.space_before = Pt(10)

    # --- Slide 2: Executive Snapshot & Plain-English Glossary ---
    s2 = prs.slides.add_slide(blank)
    _set_bg(s2)
    _add_header(
        s2,
        "Slide 2 • Big Picture",
        "Core Numbers in Plain English",
        "Every finance term is paired with everyday wording so nothing feels hidden.",
        slide_num=2,
    )
    _add_kpi_card(s2, 0.75, 1.65, 2.8, 1.55, "Money Coming In (Revenue)", rev_str, "Total sales/inflows recorded", TEAL_RGB)
    _add_kpi_card(s2, 3.78, 1.65, 2.8, 1.55, "Total Spending (Costs)", cost_str, "Direct + operating expenses", GOLD_RGB)
    _add_kpi_card(s2, 6.81, 1.65, 2.8, 1.55, "Money Left Over (Net Profit)", profit_str, "Inflow minus spending", TEAL_RGB)
    _add_kpi_card(s2, 9.84, 1.65, 2.75, 1.55, "Share Kept (Profit Margin)", margin_str, "Cents/naira kept per 100 earned", GOLD_RGB)

    glossary_bullets = [
        "Money Coming In (Revenue): All money brought in from customers or sales in this file.",
        "Total Spending (Costs): Money paid out to deliver work (direct costs) and run daily operations (overhead).",
        "Money Left Over (Net Profit): What remains after subtracting spending from money coming in.",
        "Share Kept (Profit Margin): The percentage of money coming in that stays as profit.",
    ]
    _write_bullets(s2, 0.75, 3.45, 11.8, 3.3, "Quick Plain-English Guide to Terms on These Slides", glossary_bullets, TEAL_RGB)

    # --- Slide 3: Category Performance + Static Claymorphic Chart ---
    s3 = prs.slides.add_slide(blank)
    _set_bg(s3)
    _add_header(
        s3,
        "Slide 3 • Where Money Comes From",
        "Money Coming In by Category",
        "Static claymorphic chart showing top revenue categories from your file.",
        slide_num=3,
    )
    _add_chart_image(s3, cat_png, 0.75, 1.65, 7.6)

    if has_categories:
        cat_lines = [f"{k}: {currency}{v:,.2f}" for k, v in list(d["rev_by_cat"].items())[:6]]
    else:
        cat_lines = [
            "No category column was found in this spreadsheet.",
            "Add a Category column to compare product or service lines.",
        ]
    _write_bullets(s3, 8.55, 1.65, 4.05, 5.15, "Top Categories Recorded", cat_lines, GOLD_RGB)

    # --- Slide 4: Trend Over Time + Static Claymorphic Chart ---
    s4 = prs.slides.add_slide(blank)
    _set_bg(s4)
    _add_header(
        s4,
        "Slide 4 • Timeline",
        "How Money Moves Over Time",
        "Static claymorphic chart tracking chronological movement across recorded periods.",
        slide_num=4,
    )
    _add_chart_image(s4, trend_png, 0.75, 1.65, 7.6)

    if has_trend:
        trend_lines = [
            f"Periods tracked: {len(d['trend_points'])} (from {d['trend_points'][0].get('period')} to {d['trend_points'][-1].get('period')}).",
            "Look for months where inflows jump or dip to plan staffing and cash reserves ahead of time.",
        ]
    else:
        trend_lines = [
            "No multi-period date column was detected in this dataset.",
            "Include dates across multiple months to spot seasonal peaks and slowdowns.",
        ]
    _write_bullets(s4, 8.55, 1.65, 4.05, 5.15, "What This Timeline Tells Us", trend_lines, TEAL_RGB)

    # --- Slide 5: Spending & Profit Breakdown ---
    s5 = prs.slides.add_slide(blank)
    _set_bg(s5)
    _add_header(
        s5,
        "Slide 5 • Spending & Profit",
        "Where Your Money Goes & What Stays",
        "Comparing money coming in against spending and what is kept.",
        slide_num=5,
    )
    spend_bullets = [
        f"Recorded Money Coming In: {rev_str}.",
        f"Recorded Total Spending: {cost_str}.",
        f"Money Left Over (Net Profit): {profit_str} ({margin_str} share kept).",
        "Tip: Review the largest spending items first—even a small percentage trim boosts money kept.",
    ]
    _write_bullets(s5, 0.75, 1.7, 11.8, 5.0, "Spending & Profit Takeaways", spend_bullets, GOLD_RGB)

    # --- Slide 6: Cash Cushion & Runway (Plain English) ---
    s6 = prs.slides.add_slide(blank)
    _set_bg(s6)
    _add_header(
        s6,
        "Slide 6 • Cash Cushion",
        "Cash on Hand & How Long Cash Lasts (Runway)",
        "Runway simply means how many months your business can operate if no extra cash arrives.",
        slide_num=6,
    )
    if d["cash_on_hand"] is not None:
        cash_str = f"{currency}{d['cash_on_hand']:,.2f}"
        cash_note = "Cash balance provided for this review"
    else:
        cash_str = "Not entered"
        cash_note = "Enter bank cash in the audit step to calculate exact runway"

    _add_kpi_card(s6, 0.75, 1.75, 3.8, 1.65, "Cash in Bank (Entered)", cash_str, cash_note, GOLD_RGB)
    _add_kpi_card(s6, 4.75, 1.75, 3.8, 1.65, "Money Left Over in File", profit_str, "Net profit from analyzed rows", TEAL_RGB)
    _add_kpi_card(s6, 8.75, 1.75, 3.85, 1.65, "Rows Audited", f"{d['total_rows']:,}", "Verified transaction records", TEAL_RGB)

    cash_bullets = [
        "If money left over is positive, operations generate surplus rather than draining cash—provided cash is actually collected on time.",
        "Always track unpaid customer invoices separately from accounting profit so you don't run short on bills.",
    ]
    _write_bullets(s6, 0.75, 3.7, 11.85, 3.0, "Practical Cash Check", cash_bullets, TEAL_RGB)

    # --- Slide 7: What-If Scenario + Static Claymorphic Chart ---
    s7 = prs.slides.add_slide(blank)
    _set_bg(s7)
    _add_header(
        s7,
        "Slide 7 • What-If Modeling",
        "What-If Scenario Comparison",
        "Static claymorphic chart comparing your current numbers against your selected what-if scenario.",
        slide_num=7,
    )
    _add_chart_image(s7, what_if_png, 0.75, 1.65, 7.6)

    sim_margin = (sim_profit / sim_rev * 100.0) if sim_rev != 0.0 else 0.0
    wi_bullets = [
        f"What-If Money Coming In: {currency}{sim_rev:,.2f}",
        f"What-If Total Spending: {currency}{sim_cost:,.2f}",
        f"What-If Money Kept: {currency}{sim_profit:,.2f} ({sim_margin:.1f}% share kept)",
        "Use what-if modeling to test realistic price, volume, or cost changes before committing budget.",
    ]
    _write_bullets(s7, 8.55, 1.65, 4.05, 5.15, "Scenario Summary", wi_bullets, GOLD_RGB)

    # --- Slide 8: Data Health & Quality Check ---
    s8 = prs.slides.add_slide(blank)
    _set_bg(s8)
    _add_header(
        s8,
        "Slide 8 • Data Trustworthiness",
        "Data Health & Quality Check",
        "A high health score means fewer blank cells, duplicates, or messy rows to mislead decisions.",
        slide_num=8,
    )
    _add_kpi_card(s8, 0.75, 1.7, 2.85, 1.55, "Data Health Score", f"{d['health_score']}/100", "Overall cleanliness score", TEAL_RGB)
    _add_kpi_card(s8, 3.82, 1.7, 2.85, 1.55, "Blank / Missing Cells", f"{d['missing_cells']:,}", "Empty spots in spreadsheet", GOLD_RGB)
    _add_kpi_card(s8, 6.89, 1.7, 2.85, 1.55, "Duplicate Rows", f"{d['dup_rows']:,}", "Repeated lines detected", TEAL_RGB)
    _add_kpi_card(s8, 9.96, 1.7, 2.65, 1.55, "Unusual Entries", f"{d['anomaly_count']:,}", "Flagged statistical outliers", GOLD_RGB)

    quality_bullets = d["missing_flags"] if d["missing_flags"] else [
        "Clean up missing cells and verify any repeated rows before sharing numbers externally.",
        "Unusual entries ('outliers') are not automatically mistakes—check if they are real bulk orders or typos.",
    ]
    _write_bullets(s8, 0.75, 3.55, 11.85, 3.2, "Data Gaps & Cleanup Notes", quality_bullets[:4], GOLD_RGB)

    # --- Slide 9: Plain-English CFO Diagnosis ---
    s9 = prs.slides.add_slide(blank)
    _set_bg(s9)
    _add_header(
        s9,
        "Slide 9 • CFO Diagnosis",
        "What the Numbers Mean in Everyday Language",
        "Key takeaways from the audit brief without heavy jargon.",
        slide_num=9,
    )
    diag_bullets: List[str] = []
    if d["verdict"]:
        diag_bullets.append(d["verdict"])
    if d["diagnosis"]:
        diag_bullets.append(d["diagnosis"])
    if not diag_bullets:
        diag_bullets = [
            f"Across {d['total_rows']:,} rows, money coming in is {rev_str} and money left over is {profit_str} ({margin_str} share kept).",
            "Generate the CFO Audit Brief in the app first to include customized narrative takeaways here.",
        ]
    _write_bullets(s9, 0.75, 1.7, 11.8, 5.0, "Plain-English CFO Assessment", diag_bullets[:4], TEAL_RGB)

    # --- Slide 10: Watchouts & Unusual Entries ---
    s10 = prs.slides.add_slide(blank)
    _set_bg(s10)
    _add_header(
        s10,
        "Slide 10 • Watchouts",
        "Unusual Entries & Things to Double-Check",
        "Spotting big swings or missing details early prevents surprises later.",
        slide_num=10,
    )
    watch_bullets = d["anomalies_notes"] if d["anomalies_notes"] else [
        f"Flagged {d['anomaly_count']:,} unusual entries in the dataset; confirm supporting receipts or invoices for top items.",
        "Watch out for reliance on just one or two categories or single large clients.",
    ]
    _write_bullets(s10, 0.75, 1.7, 11.8, 5.0, "Priority Checks", watch_bullets[:5], GOLD_RGB)

    # --- Slide 11: 30 / 60 / 90-Day Action Plan ---
    s11 = prs.slides.add_slide(blank)
    _set_bg(s11)
    _add_header(
        s11,
        "Slide 11 • Next Steps",
        "30 / 60 / 90-Day Action Plan",
        "Practical steps broken into three simple windows.",
        slide_num=11,
    )
    p30 = d["plan_30_60_90"].get("days_30") or ["Confirm top spending lines and verify unusual entries."]
    p60 = d["plan_30_60_90"].get("days_60") or ["Tighten cost controls and improve billing/collection speed."]
    p90 = d["plan_30_60_90"].get("days_90") or ["Double down on top-performing offerings and review progress."]

    _write_bullets(s11, 0.75, 1.7, 3.75, 5.0, "First 30 Days", list(p30)[:3], TEAL_RGB)
    _write_bullets(s11, 4.8, 1.7, 3.75, 5.0, "Days 31 to 60", list(p60)[:3], GOLD_RGB)
    _write_bullets(s11, 8.85, 1.7, 3.75, 5.0, "Days 61 to 90", list(p90)[:3], TEAL_RGB)

    # --- Slide 12: Presentation Talking Points & Closing ---
    s12 = prs.slides.add_slide(blank)
    _set_bg(s12)
    _add_header(
        s12,
        "Slide 12 • Wrap-Up",
        "Summary Talking Points & Next Decision",
        "Ready-to-use points for your team or leadership review.",
        slide_num=12,
    )
    tp_clean: List[str] = []
    for item in d["talking_points"][:4]:
        if isinstance(item, dict):
            stitle = item.get("slide_title") or "Key Point"
            stake = item.get("key_takeaway") or ""
            tp_clean.append(f"{stitle}: {stake}".strip(": "))
        elif isinstance(item, str) and item.strip():
            tp_clean.append(item.strip())
    if not tp_clean:
        tp_clean = [
            f"Current snapshot: {rev_str} coming in and {profit_str} left over ({margin_str} share kept).",
            "Decide which what-if assumptions (sales growth vs. cost reduction) to target next.",
        ]
    _write_bullets(s12, 0.75, 1.7, 11.8, 4.9, "Closing Takeaways", tp_clean, GOLD_RGB)

    out = BytesIO()
    prs.save(out)
    out.seek(0)
    return out.getvalue()