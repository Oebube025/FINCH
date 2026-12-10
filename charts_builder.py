"""
charts_builder.py - Claymorphic chart module for FINCH (#0B0F19 / #111827 / #0CA69F / #ECA953 / #EBFFFF).
Provides:
- Live/interactive Plotly figures for Streamlit UI (App1.py), including category, trend,
  what-if comparison, and no-category overview charts.
- Static claymorphic Matplotlib PNG exports for PowerPoint slide generation (deck_builder.py).
"""
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np

try:
    import plotly.graph_objects as go

    HAS_PLOTLY = True
except Exception:
    go = None
    HAS_PLOTLY = False

BG_HEX = "#0B0F19"
SURFACE_HEX = "#111827"
TEAL_HEX = "#0CA69F"
GOLD_HEX = "#ECA953"
TEXT_HEX = "#EBFFFF"
MUTED_HEX = "#9FB3C8"
GRID_HEX = "#1E2D40"
SHADOW_HEX = "#060911"


def _apply_clay_canvas() -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["figure.facecolor"] = BG_HEX
    plt.rcParams["axes.facecolor"] = SURFACE_HEX
    plt.rcParams["text.color"] = TEXT_HEX
    plt.rcParams["axes.labelcolor"] = TEXT_HEX
    plt.rcParams["xtick.color"] = MUTED_HEX
    plt.rcParams["ytick.color"] = MUTED_HEX


def _style_clay_axes(ax, title: str, xlabel: str = "", ylabel: str = "") -> None:
    ax.set_facecolor(SURFACE_HEX)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_title(title, fontsize=12, fontweight="bold", color=TEXT_HEX, pad=12)
    if xlabel:
        ax.set_xlabel(xlabel, fontsize=10, color=TEXT_HEX)
    if ylabel:
        ax.set_ylabel(ylabel, fontsize=10, color=TEXT_HEX)
    ax.tick_params(colors=TEXT_HEX, labelsize=9.5)


def _draw_clay_bar(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    color_hex: str,
    radius: float = 0.08,
) -> None:
    """Draws a rounded claymorphic bar with offset drop shadow, bottom shade, and top rim highlight."""
    if abs(w) < 1e-9 or abs(h) < 1e-9:
        return
    bx = x if w >= 0 else x + w
    bw = abs(w)
    by = y if h >= 0 else y + h
    bh = abs(h)

    shadow = patches.FancyBboxPatch(
        (bx + bw * 0.03, by - bh * 0.015),
        bw,
        bh,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=SHADOW_HEX,
        edgecolor="none",
        alpha=0.70,
        zorder=2,
        clip_on=True,
    )
    ax.add_patch(shadow)

    body = patches.FancyBboxPatch(
        (bx, by),
        bw,
        bh,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=color_hex,
        edgecolor="none",
        alpha=0.96,
        zorder=3,
        clip_on=True,
    )
    ax.add_patch(body)

    shade = patches.FancyBboxPatch(
        (bx + bw * 0.03, by),
        bw * 0.94,
        max(bh * 0.16, 0.01),
        boxstyle=f"round,pad=0,rounding_size={radius * 0.6}",
        facecolor=SHADOW_HEX,
        edgecolor="none",
        alpha=0.25,
        zorder=4,
        clip_on=True,
    )
    ax.add_patch(shade)

    rim = patches.FancyBboxPatch(
        (bx + bw * 0.03, by + bh * 0.80),
        bw * 0.94,
        max(bh * 0.16, 0.01),
        boxstyle=f"round,pad=0,rounding_size={radius * 0.6}",
        facecolor=TEXT_HEX,
        edgecolor="none",
        alpha=0.28,
        zorder=5,
        clip_on=True,
    )
    ax.add_patch(rim)


def _to_png(fig) -> bytes:
    buf = BytesIO()
    fig.tight_layout(pad=1.5)
    fig.savefig(buf, format="png", dpi=150, facecolor=BG_HEX, edgecolor="none")
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()


def _normalize_categories(rev_by_cat: Dict[str, Any], limit: int = 7) -> List[Tuple[str, float]]:
    items: List[Tuple[str, float]] = []
    if isinstance(rev_by_cat, dict):
        for k, v in rev_by_cat.items():
            try:
                val = float(v or 0.0)
            except (TypeError, ValueError):
                val = 0.0
            if str(k).strip():
                items.append((str(k).strip(), val))
    items.sort(key=lambda x: x[1], reverse=True)
    return items[:limit]


def _normalize_trend(trend_points: List[Dict[str, Any]]) -> List[Tuple[str, float]]:
    clean: List[Tuple[str, float]] = []
    if isinstance(trend_points, list):
        for pt in trend_points:
            if isinstance(pt, dict):
                p = str(pt.get("period") or pt.get("label") or "").strip()
                raw = pt.get("value") if pt.get("value") is not None else pt.get("revenue")
                try:
                    v = float(raw or 0.0)
                except (TypeError, ValueError):
                    v = 0.0
                if p:
                    clean.append((p, v))
    return clean


# --- Static Claymorphic Matplotlib PNGs for PowerPoint Export (deck_builder.py) ---

def build_clay_category_chart(rev_by_cat: Dict[str, Any], currency: str = "₦") -> bytes:
    """Static claymorphic horizontal bar chart of Money Coming In by category for PPTX slides."""
    _apply_clay_canvas()
    fig, ax = plt.subplots(figsize=(8.6, 4.5))
    fig.patch.set_facecolor(BG_HEX)

    items = _normalize_categories(rev_by_cat, limit=7)
    if not items:
        _style_clay_axes(ax, "Money Coming In by Category")
        ax.text(
            0.5,
            0.5,
            "No category column detected in this file.",
            ha="center",
            va="center",
            color=MUTED_HEX,
            fontsize=11,
            transform=ax.transAxes,
        )
        ax.set_xticks([])
        ax.set_yticks([])
        return _to_png(fig)

    labels = [x[0] for x in items][::-1]
    vals = [x[1] for x in items][::-1]
    max_v = max((abs(v) for v in vals), default=1.0)
    scale = 1e6 if max_v >= 1e6 else (1e3 if max_v >= 1e3 else 1.0)
    unit = "M" if scale == 1e6 else ("K" if scale == 1e3 else "")
    scaled = [v / scale for v in vals]

    _style_clay_axes(ax, "Money Coming In by Category", xlabel=f"Amount ({currency}{unit})")
    ax.set_xlim(0, max(scaled) * 1.25)
    ax.set_ylim(-0.65, len(labels) - 0.25)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontweight="bold")
    ax.grid(axis="x", linestyle="--", linewidth=0.8, color=GRID_HEX, alpha=0.85, zorder=1)

    bar_h = 0.50
    for idx, (raw_v, sv) in enumerate(zip(vals, scaled)):
        c_hex = GOLD_HEX if idx == len(scaled) - 1 else TEAL_HEX
        _draw_clay_bar(ax, 0.0, idx - bar_h / 2, sv, bar_h, c_hex, radius=0.08)
        ax.text(
            sv + max(scaled) * 0.02,
            idx,
            f"{currency}{raw_v:,.0f}",
            va="center",
            ha="left",
            color=TEXT_HEX,
            fontsize=9.5,
            fontweight="bold",
            zorder=6,
        )

    return _to_png(fig)


def build_clay_trend_chart(trend_points: List[Dict[str, Any]], currency: str = "₦") -> bytes:
    """Static claymorphic trend chart with soft shaded area for PPTX slides."""
    _apply_clay_canvas()
    fig, ax = plt.subplots(figsize=(8.6, 4.5))
    fig.patch.set_facecolor(BG_HEX)

    clean = _normalize_trend(trend_points)
    if len(clean) < 2:
        _style_clay_axes(ax, "Money Coming In Over Time")
        ax.text(
            0.5,
            0.5,
            "Add a date or month column with at least 2 periods to view trends.",
            ha="center",
            va="center",
            color=MUTED_HEX,
            fontsize=11,
            transform=ax.transAxes,
        )
        ax.set_xticks([])
        ax.set_yticks([])
        return _to_png(fig)

    periods = [x[0] for x in clean]
    vals = [x[1] for x in clean]
    max_v = max((abs(v) for v in vals), default=1.0)
    scale = 1e6 if max_v >= 1e6 else (1e3 if max_v >= 1e3 else 1.0)
    unit = "M" if scale == 1e6 else ("K" if scale == 1e3 else "")
    scaled = np.array([v / scale for v in vals])
    x = np.arange(len(periods))

    _style_clay_axes(ax, "Money Coming In Over Time", ylabel=f"Amount ({currency}{unit})")
    ax.set_xticks(x)
    ax.set_xticklabels(periods, rotation=35, ha="right", fontsize=9)
    ax.grid(axis="y", linestyle="--", linewidth=0.8, color=GRID_HEX, alpha=0.85, zorder=1)

    ax.fill_between(x, scaled, color=TEAL_HEX, alpha=0.16, zorder=2)
    ax.plot(
        x,
        scaled,
        color=TEAL_HEX,
        linewidth=3.0,
        marker="o",
        markersize=7.5,
        markerfacecolor=GOLD_HEX,
        markeredgecolor=TEXT_HEX,
        markeredgewidth=1.3,
        zorder=4,
    )

    return _to_png(fig)


def build_clay_what_if_chart(
    base_rev: float,
    base_cost: float,
    base_profit: float,
    sim_rev: float,
    sim_cost: float,
    sim_profit: float,
    currency: str = "₦",
) -> bytes:
    """Static claymorphic grouped bar chart comparing Current File vs. What-If Scenario for PPTX."""
    _apply_clay_canvas()
    fig, ax = plt.subplots(figsize=(9.2, 4.6))
    fig.patch.set_facecolor(BG_HEX)

    labels = ["Money Coming In", "Total Spending", "Money Kept"]
    b_vals = [float(base_rev or 0.0), float(base_cost or 0.0), float(base_profit or 0.0)]
    s_vals = [float(sim_rev or 0.0), float(sim_cost or 0.0), float(sim_profit or 0.0)]

    max_v = max([abs(x) for x in b_vals + s_vals] or [1.0])
    scale = 1e6 if max_v >= 1e6 else (1e3 if max_v >= 1e3 else 1.0)
    unit = "M" if scale == 1e6 else ("K" if scale == 1e3 else "")

    b_scaled = [v / scale for v in b_vals]
    s_scaled = [v / scale for v in s_vals]

    _style_clay_axes(ax, "Current vs. What-If Scenario", ylabel=f"Amount ({currency}{unit})")
    x = np.arange(len(labels))
    w = 0.34
    top_lim = max(b_scaled + s_scaled + [0.1]) * 1.22
    bot_lim = min(b_scaled + s_scaled + [0.0]) * 1.18
    ax.set_ylim(bot_lim, top_lim)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontweight="bold")
    ax.axhline(0, color=MUTED_HEX, linewidth=0.9, alpha=0.5, zorder=1)
    ax.grid(axis="y", linestyle="--", linewidth=0.8, color=GRID_HEX, alpha=0.85, zorder=1)

    for i, (bv, sv) in enumerate(zip(b_scaled, s_scaled)):
        _draw_clay_bar(ax, i - w - 0.03, 0.0, w, bv, TEAL_HEX, radius=0.06)
        _draw_clay_bar(ax, i + 0.03, 0.0, w, sv, GOLD_HEX, radius=0.06)

        b_offset = max(top_lim * 0.02, 0.05) if bv >= 0 else -max(abs(bot_lim) * 0.02, 0.05)
        s_offset = max(top_lim * 0.02, 0.05) if sv >= 0 else -max(abs(bot_lim) * 0.02, 0.05)
        ax.text(
            i - w / 2 - 0.03,
            bv + b_offset,
            f"{currency}{bv:.1f}{unit}",
            ha="center",
            va="bottom" if bv >= 0 else "top",
            fontsize=8.8,
            color=TEXT_HEX,
            fontweight="bold",
            zorder=6,
        )
        ax.text(
            i + w / 2 + 0.03,
            sv + s_offset,
            f"{currency}{sv:.1f}{unit}",
            ha="center",
            va="bottom" if sv >= 0 else "top",
            fontsize=8.8,
            color=TEXT_HEX,
            fontweight="bold",
            zorder=6,
        )

    p1 = patches.Patch(facecolor=TEAL_HEX, label="Current File")
    p2 = patches.Patch(facecolor=GOLD_HEX, label="What-If Scenario")
    leg = ax.legend(handles=[p1, p2], loc="upper right", frameon=True, facecolor=BG_HEX, edgecolor=GRID_HEX)
    for t in leg.get_texts():
        t.set_color(TEXT_HEX)

    return _to_png(fig)


# --- Live / Interactive Clay-Styled Charts for Streamlit UI (App1.py) ---

def make_live_overview_figure(
    revenue: float,
    costs: float,
    net_profit: float,
    currency: str = "₦",
) -> Optional[Any]:
    """Returns a live interactive Plotly overview chart in FINCH's claymorphic palette."""
    if not HAS_PLOTLY:
        return None

    labels = ["Money Coming In", "Money Kept", "Total Spending"]
    vals = [float(revenue or 0.0), float(net_profit or 0.0), float(costs or 0.0)]
    colors = [TEAL_HEX, GOLD_HEX, TEAL_HEX]

    fig = go.Figure(
        go.Bar(
            x=labels,
            y=vals,
            marker=dict(
                color=colors,
                line=dict(color=TEXT_HEX, width=1.2),
            ),
            text=[f"{currency}{v:,.0f}" for v in vals],
            textposition="outside",
            hovertemplate=f"<b>%{{x}}</b>: {currency}%{{y:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(
        paper_bgcolor=BG_HEX,
        plot_bgcolor=SURFACE_HEX,
        font=dict(color=TEXT_HEX, family="DejaVu Sans"),
        margin=dict(l=16, r=20, t=30, b=24),
        height=310,
        xaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX),
        yaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX, title=f"Amount ({currency})"),
    )
    return fig


def make_live_category_figure(rev_by_cat: Dict[str, Any], currency: str = "₦") -> Optional[Any]:
    """Returns an interactive Plotly category figure for live rendering in Streamlit."""
    if not HAS_PLOTLY:
        return None
    items = _normalize_categories(rev_by_cat, limit=7)
    if not items:
        return None
    labels = [x[0] for x in items][::-1]
    vals = [x[1] for x in items][::-1]
    colors = [GOLD_HEX if i == len(vals) - 1 else TEAL_HEX for i in range(len(vals))]

    fig = go.Figure(
        go.Bar(
            x=vals,
            y=labels,
            orientation="h",
            marker=dict(
                color=colors,
                line=dict(color=TEXT_HEX, width=1.2),
            ),
            text=[f"{currency}{v:,.0f}" for v in vals],
            textposition="outside",
            hovertemplate=f"<b>%{{y}}</b><br>Money Coming In: {currency}%{{x:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(
        paper_bgcolor=BG_HEX,
        plot_bgcolor=SURFACE_HEX,
        font=dict(color=TEXT_HEX, family="DejaVu Sans"),
        margin=dict(l=10, r=60, t=24, b=24),
        height=310,
        xaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX, title=f"Money Coming In ({currency})"),
        yaxis=dict(gridcolor=GRID_HEX),
    )
    return fig


def make_live_trend_figure(trend_points: List[Dict[str, Any]], currency: str = "₦") -> Optional[Any]:
    """Returns an interactive Plotly trend figure for live rendering in Streamlit."""
    if not HAS_PLOTLY:
        return None
    clean = _normalize_trend(trend_points)
    if len(clean) < 2:
        return None
    periods = [x[0] for x in clean]
    vals = [x[1] for x in clean]

    fig = go.Figure(
        go.Scatter(
            x=periods,
            y=vals,
            mode="lines+markers",
            fill="tozeroy",
            fillcolor="rgba(12, 166, 159, 0.16)",
            line=dict(color=TEAL_HEX, width=3),
            marker=dict(color=GOLD_HEX, size=8, line=dict(color=TEXT_HEX, width=1.5)),
            hovertemplate=f"<b>%{{x}}</b><br>Money Coming In: {currency}%{{y:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(
        paper_bgcolor=BG_HEX,
        plot_bgcolor=SURFACE_HEX,
        font=dict(color=TEXT_HEX, family="DejaVu Sans"),
        margin=dict(l=10, r=20, t=24, b=24),
        height=310,
        xaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX),
        yaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX, title=f"Money Coming In ({currency})"),
    )
    return fig


def make_live_what_if_figure(
    base_rev: float,
    base_cost: float,
    base_profit: float,
    sim_rev: float,
    sim_cost: float,
    sim_profit: float,
    scenario_label: str = "What-If Scenario",
    currency: str = "₦",
) -> Optional[Any]:
    """Returns an interactive Plotly grouped bar figure that updates live as sliders change."""
    if not HAS_PLOTLY:
        return None
    cats = ["Money Coming In", "Total Spending", "Money Kept (Profit)"]
    b_vals = [float(base_rev or 0.0), float(base_cost or 0.0), float(base_profit or 0.0)]
    s_vals = [float(sim_rev or 0.0), float(sim_cost or 0.0), float(sim_profit or 0.0)]

    fig = go.Figure(
        data=[
            go.Bar(
                name="Current File",
                x=cats,
                y=b_vals,
                marker=dict(color=TEAL_HEX, line=dict(color=TEXT_HEX, width=1.2)),
                text=[f"{currency}{v:,.0f}" for v in b_vals],
                textposition="outside",
                hovertemplate=f"<b>%{{x}}</b> (Current): {currency}%{{y:,.2f}}<extra></extra>",
            ),
            go.Bar(
                name=scenario_label,
                x=cats,
                y=s_vals,
                marker=dict(color=GOLD_HEX, line=dict(color=TEXT_HEX, width=1.2)),
                text=[f"{currency}{v:,.0f}" for v in s_vals],
                textposition="outside",
                hovertemplate=f"<b>%{{x}}</b> (What-If): {currency}%{{y:,.2f}}<extra></extra>",
            ),
        ]
    )
    fig.update_layout(
        barmode="group",
        paper_bgcolor=BG_HEX,
        plot_bgcolor=SURFACE_HEX,
        font=dict(color=TEXT_HEX, family="DejaVu Sans"),
        legend=dict(bgcolor=BG_HEX, bordercolor=GRID_HEX, borderwidth=1),
        margin=dict(l=10, r=20, t=30, b=24),
        height=340,
        xaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX),
        yaxis=dict(gridcolor=GRID_HEX, zerolinecolor=GRID_HEX, title=f"Amount ({currency})"),
    )
    return fig