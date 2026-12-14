"""
analysis.py - FINCH Data Analysis, KPI Extraction & Health Scoring Module
"""
import re
from typing import Any, Dict, List

import numpy as np
import pandas as pd

_NON_NUMERIC_HEADER_RE = re.compile(
    r"\b(id|code|zip|phone|status|email|year|month|day|index|ref|date|time)\b",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"[₦$€£¥,\s]")
_DATE_LIKE_RE = re.compile(r"^\s*\d{4}[-/]\d{1,2}[-/]\d{1,2}")


def _to_float(val: Any) -> float:
    if val is None or isinstance(val, bool):
        return float("nan")
    if isinstance(val, (int, float, np.number)):
        f = float(val)
        return f if np.isfinite(f) else float("nan")
    text = str(val).strip()
    if not text or _DATE_LIKE_RE.match(text):
        return float("nan")
    cleaned = _CURRENCY_RE.sub("", text)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1].strip()
    try:
        f = float(cleaned)
        return f if np.isfinite(f) else float("nan")
    except ValueError:
        return float("nan")


def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    """Cleans raw dataframe, strips headers, drops empty rows/columns, and parses numeric columns."""
    if df is None or df.empty:
        return pd.DataFrame()

    out = df.copy()
    out.columns = [str(col).strip() for col in out.columns]
    out = out.dropna(how="all").dropna(axis=1, how="all")

    for col in out.columns:
        if col.startswith("_"):
            continue
        if pd.api.types.is_numeric_dtype(out[col]):
            out[col] = pd.to_numeric(out[col], errors="coerce")
        elif out[col].dtype == object and not _NON_NUMERIC_HEADER_RE.search(col):
            parsed = out[col].map(_to_float)
            non_null_orig = out[col].dropna()
            if len(non_null_orig) > 0 and (parsed.notna().sum() / len(non_null_orig)) >= 0.6:
                out[col] = parsed

    return out


def extract_kpis(df: pd.DataFrame) -> Dict[str, Any]:
    """Extracts total revenue, total costs, net profit, and profit margin from a cleaned DataFrame."""
    if df is None or df.empty:
        return {
            "total_revenue": 0.0,
            "total_costs": 0.0,
            "net_profit": 0.0,
            "profit_margin": 0.0,
            "cost_known": False,
        }

    num_cols = [c for c in df.select_dtypes(include=[np.number]).columns if not c.startswith("_")]

    rev_cols: List[str] = []
    cost_cols: List[str] = []
    profit_cols: List[str] = []

    for col in num_cols:
        low = col.lower()
        if any(k in low for k in ("revenue", "sales", "inflow", "turnover", "income")):
            rev_cols.append(col)
        elif any(k in low for k in ("cost", "expense", "spend", "cogs", "outflow", "fee")):
            cost_cols.append(col)
        elif "profit" in low or ("net" in low and "margin" not in low):
            profit_cols.append(col)

    total_revenue = float(df[rev_cols].sum().sum()) if rev_cols else 0.0
    if not rev_cols and num_cols:
        for col in num_cols:
            if not _NON_NUMERIC_HEADER_RE.search(col):
                total_revenue = float(df[col].sum())
                break

    cost_known = bool(cost_cols)
    total_costs = float(df[cost_cols].sum().sum()) if cost_cols else 0.0

    if profit_cols:
        net_profit = float(df[profit_cols].sum().sum())
    elif cost_known:
        net_profit = total_revenue - total_costs
    else:
        net_profit = total_revenue

    profit_margin = float((net_profit / total_revenue) * 100.0) if total_revenue != 0.0 else 0.0

    return {
        "total_revenue": round(total_revenue, 2),
        "total_costs": round(total_costs, 2),
        "net_profit": round(net_profit, 2),
        "profit_margin": round(profit_margin, 2),
        "cost_known": cost_known,
    }


def generate_health_score(df: pd.DataFrame) -> float:
    """Computes a data health score (0-100) from missingness, duplicates, and margin health."""
    if df is None or df.empty:
        return 0.0

    data_cols = [c for c in df.columns if not c.startswith("_")]
    view_df = df[data_cols] if data_cols else df
    total_cells = max(1, len(view_df) * max(1, len(view_df.columns)))
    missing_cells = int(view_df.isna().sum().sum())
    dup_rows = int(view_df.duplicated().sum())

    missing_penalty = (missing_cells / total_cells) * 40.0
    dup_penalty = (dup_rows / max(1, len(view_df))) * 30.0

    kpis = extract_kpis(df)
    margin = float(kpis.get("profit_margin", 0.0) or 0.0)
    margin_bonus = 15.0 if margin >= 15.0 else (5.0 if margin > 0.0 else -10.0)

    score = 85.0 - missing_penalty - dup_penalty + margin_bonus
    return round(float(np.clip(score, 0.0, 100.0)), 1)


def detect_outliers(df: pd.DataFrame) -> List[str]:
    """Detects numerical IQR outliers and returns human-readable descriptions."""
    if df is None or df.empty:
        return []

    findings: List[str] = []
    num_cols = [
        c for c in df.select_dtypes(include=[np.number]).columns
        if not c.startswith("_") and not _NON_NUMERIC_HEADER_RE.search(c)
    ]

    for col in num_cols:
        series = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(series) < 4:
            continue
        q1 = float(series.quantile(0.25))
        q3 = float(series.quantile(0.75))
        iqr = q3 - q1
        if iqr <= 0:
            continue
        upper = q3 + 1.5 * iqr
        lower = q1 - 1.5 * iqr
        flagged = df[(pd.to_numeric(df[col], errors="coerce") > upper) | (pd.to_numeric(df[col], errors="coerce") < lower)]
        for idx, row in flagged.iterrows():
            src = f" [{row['_source_file']}]" if "_source_file" in row and pd.notna(row["_source_file"]) else ""
            val = float(row[col])
            findings.append(f"Row {idx + 1}{src}: {col} = {val:,.2f} (outside normal range)")

    return findings[:20]