"""
charts_builder.py - FINCH Thread-Safe Matplotlib & Plotly Chart Builders
Palette: #0B0F19, #111827, #0CA69F, #ECA953, #EBFFFF
"""

from __future__ import annotations

import io
from typing import Any, Dict, List, Optional

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch
import plotly.graph_objects as go

FINCH_BG = "#0B0F19"
FINCH_CARD = "#111827"
FINCH_TEAL = "#0CA69F"
FINCH_GOLD = "#ECA953"
FINCH_WHITE = "#EBFFFF"
FINCH_MUTED = "#94A3B8"


def _apply_safe_limits(ax: Any, vals: List[float], axis: str = "x") -> None:
    clean = [float(v) for v in vals if v is not None]
    if not clean:
        clean = [0.0]
    lo = min(clean)
    hi = max(clean)
    if lo == hi == 0.0:
        lo, hi = -1.0, 1.0
    else:
        if hi > 0 and lo > 0:
            lo = 0.0
        elif lo < 0 and hi < 0:
            hi = 0.0
        pad = max((hi - lo) * 0.12, 1.0)
        if lo < 0:
            lo -= pad
        if hi > 0:
            hi += pad
    if axis == "x":
        ax.set_xlim(lo, hi)
    else:
        ax.set_ylim(lo, hi)


def build_category_bar_png(
    category_data: Dict[str, float],
    currency: str = "₦",
    title: str = "Revenue by Category",
) -> bytes:
    fig = Figure(figsize=(8.0, 4.4), dpi=150, facecolor=FINCH_BG)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.set_facecolor(FINCH_CARD)

    items = list((category_data or {}).items())[:10]
    if not items:
        items = [("No Category Data", 0.0)]

    labels = [str(k)[:28] for k, _ in items][::-1]
    values = [float(v or 0.0) for _, v in items][::-1]
    y_pos = list(range(len(labels)))

    _apply_safe_limits(ax, values, axis="x")
    x_min, x_max = ax.get_xlim()
    bar_h = 0.56

    for y, val in zip(y_pos, values):
        color = FINCH_TEAL if val >= 0 else FINCH_GOLD
        start = min(0.0, val)
        width = max(abs(val), (x_max - x_min) * 0.005)
        patch = FancyBboxPatch(
            (start, y - bar_h / 2.0),
            width,
            bar_h,
            boxstyle="round,pad=0.0,rounding_size=0.12",
            mutation_aspect=1.0,
            facecolor=color,
            edgecolor="none",
        )
        ax.add_patch(patch)
        ax.text(
            val + ((x_max - x_min) * 0.015 if val >= 0 else -(x_max - x_min) * 0.015),
            y,
            f"{currency}{val:,.0f}",
            va="center",
            ha="left" if val >= 0 else "right",
            color=FINCH_WHITE,
            fontsize=8.5,
            fontweight="bold",
        )

    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, color=FINCH_WHITE, fontsize=9)
    ax.tick_params(axis="x", colors=FINCH_MUTED, labelsize=8.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.grid(axis="x", linestyle="--", alpha=0.2, color=FINCH_MUTED)
    ax.set_title(title, color=FINCH_WHITE, fontsize=11, fontweight="bold", loc="left", pad=10)

    fig.tight_layout(pad=1.2)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=FINCH_BG)
    buf.seek(0)
    return buf.getvalue()


def build_trend_line_png(
    trend_points: List[Dict[str, Any]],
    currency: str = "₦",
    title: str = "Revenue Trend",
) -> bytes:
    fig = Figure(figsize=(8.0, 4.0), dpi=150, facecolor=FINCH_BG)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.set_facecolor(FINCH_CARD)

    pts = trend_points or []
    labels = [str(p.get("period", f"P{i+1}")) for i, p in enumerate(pts)]
    vals = [float(p.get("revenue") or 0.0) for p in pts]

    if not vals:
        labels = ["Baseline"]
        vals = [0.0]

    x_idx = list(range(len(vals)))
    ax.plot(x_idx, vals, color=FINCH_TEAL, linewidth=2.4, marker="o", markersize=5, markerfacecolor=FINCH_GOLD)
    _apply_safe_limits(ax, vals, axis="y")

    ax.set_xticks(x_idx)
    ax.set_xticklabels(labels, color=FINCH_WHITE, fontsize=8.5, rotation=20 if len(labels) > 6 else 0)
    ax.tick_params(axis="y", colors=FINCH_MUTED, labelsize=8.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.grid(axis="y", linestyle="--", alpha=0.2, color=FINCH_MUTED)
    ax.set_title(f"{title} ({currency})", color=FINCH_WHITE, fontsize=11, fontweight="bold", loc="left", pad=10)

    fig.tight_layout(pad=1.2)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=FINCH_BG)
    buf.seek(0)
    return buf.getvalue()


def build_what_if_png(
    base_rev: float,
    sim_rev: float,
    base_profit: Optional[float],
    sim_profit: Optional[float],
    currency: str = "₦",
) -> bytes:
    fig = Figure(figsize=(7.5, 3.8), dpi=150, facecolor=FINCH_BG)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.set_facecolor(FINCH_CARD)

    metrics = ["Revenue"]
    base_vals = [float(base_rev or 0.0)]
    sim_vals = [float(sim_rev or 0.0)]

    if base_profit is not None and sim_profit is not None:
        metrics.append("Net Profit")
        base_vals.append(float(base_profit))
        sim_vals.append(float(sim_profit))

    x = list(range(len(metrics)))
    w = 0.34
    ax.bar([i - w / 2 for i in x], base_vals, width=w, color=FINCH_TEAL, label="Baseline")
    ax.bar([i + w / 2 for i in x], sim_vals, width=w, color=FINCH_GOLD, label="Simulated")

    _apply_safe_limits(ax, base_vals + sim_vals, axis="y")
    ax.set_xticks(x)
    ax.set_xticklabels(metrics, color=FINCH_WHITE, fontsize=9.5, fontweight="bold")
    ax.tick_params(axis="y", colors=FINCH_MUTED, labelsize=8.5)
    ax.legend(facecolor=FINCH_BG, edgecolor=FINCH_MUTED, labelcolor=FINCH_WHITE, fontsize=8.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.grid(axis="y", linestyle="--", alpha=0.2, color=FINCH_MUTED)
    ax.set_title(f"Baseline vs. What-If Scenario ({currency})", color=FINCH_WHITE, fontsize=11, fontweight="bold", loc="left", pad=10)

    fig.tight_layout(pad=1.2)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=FINCH_BG)
    buf.seek(0)
    return buf.getvalue()


def build_plotly_category_chart(category_data: Dict[str, float], currency: str = "₦") -> go.Figure:
    items = list((category_data or {}).items())[:12]
    labels = [str(k) for k, _ in items]
    values = [float(v or 0.0) for _, v in items]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=values,
                marker_color=[FINCH_TEAL if v >= 0 else FINCH_GOLD for v in values],
                hovertemplate=f"%{{x}}: {currency}%{{y:,.2f}}<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        paper_bgcolor=FINCH_BG,
        plot_bgcolor=FINCH_CARD,
        font=dict(color=FINCH_WHITE, size=12),
        margin=dict(l=24, r=24, t=36, b=24),
        title="Revenue by Category",
    )
    return fig


def build_plotly_trend_chart(trend_points: List[Dict[str, Any]], currency: str = "₦") -> go.Figure:
    pts = trend_points or []
    labels = [str(p.get("period", f"P{i+1}")) for i, p in enumerate(pts)]
    values = [float(p.get("revenue") or 0.0) for p in pts]

    fig = go.Figure(
        data=[
            go.Scatter(
                x=labels,
                y=values,
                mode="lines+markers",
                line=dict(color=FINCH_TEAL, width=3),
                marker=dict(color=FINCH_GOLD, size=8),
                hovertemplate=f"%{{x}}: {currency}%{{y:,.2f}}<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        paper_bgcolor=FINCH_BG,
        plot_bgcolor=FINCH_CARD,
        font=dict(color=FINCH_WHITE, size=12),
        margin=dict(l=24, r=24, t=36, b=24),
        title="Chronological Trend",
    )
    return fig