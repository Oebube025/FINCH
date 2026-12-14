"""
analysis.py - FINCH Financial Data Cleaning, KPI Extraction & Outlier Detection
Safely cleans tabular financial data, computes accurate totals/margins, and flags outliers
without misinterpreting dates/IDs as currency or fabricating positional differences.
"""
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

_REVENUE_KEYWORDS = ("revenue", "sales", "turnover", "inflow", "income", "gross_sales")
_COST_KEYWORDS = ("cost", "expense", "spend", "outflow", "cogs", "overhead")
_PROFIT_KEYWORDS = ("net_profit", "net_income", "profit", "earnings", "surplus")
_NON_NUMERIC_NAME_HINTS = (
    "date",
    "time",
    "year",
    "month",
    "day",
    "id",
    "code",
    "ref",
    "phone",
    "mobile",
    "zip",
    "postal",
    "account",
    "status",
    "category",
    "description",
    "name",
)
_DATE_LIKE_RE = r"^\s*\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\s*$"


def _norm_col(col: Any) -> str:
    return str(col).strip().lower().replace(" ", "_").replace("-", "_")


def _parse_currency_value(val: Any) -> float:
    if val is None or isinstance(val, bool):
        return np.nan
    if isinstance(val, (int, float, np.number)):
        f = float(val)
        return np.nan if (np.isnan(f) or np.isinf(f)) else f

    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "n/a", "na", "-"):
        return np.nan
    if pd.Series([s]).str.match(_DATE_LIKE_RE).iloc[0]:
        return np.nan

    is_negative = False
    if s.startswith("(") and s.endswith(")"):
        is_negative = True
        s = s[1:-1].strip()
    elif s.startswith("-"):
        is_negative = True
        s = s[1:].strip()

    # Strip common currency symbols, spaces, and thousands separators
    cleaned = s.replace("$", "").replace("₦", "").replace("€", "").replace("£", "").replace(",", "").replace(" ", "")
    cleaned = cleaned.replace("(", "").replace(")", "")
    if not cleaned:
        return np.nan

    try:
        parsed = float(cleaned)
        if np.isnan(parsed) or np.isinf(parsed):
            return np.nan
        return -abs(parsed) if is_negative else parsed
    except ValueError:
        return np.nan


def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    """
    Cleans a financial DataFrame by normalizing column names, trimming whitespace,
    and converting currency/numeric columns safely without corrupting dates, IDs, or labels.
    """
    if not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()

    out = df.copy()
    out.columns = [_norm_col(c) if str(c) != "_source_file" else "_source_file" for c in out.columns]

    for col in list(out.columns):
        if col == "_source_file":
            continue
        series = out[col]
        if pd.api.types.is_numeric_dtype(series):
            out[col] = pd.to_numeric(series, errors="coerce")
            continue

        if any(hint in col for hint in _NON_NUMERIC_NAME_HINTS):
            out[col] = series.astype(str).str.strip().replace({"nan": np.nan, "None": np.nan})
            continue

        non_empty = series.dropna().astype(str).str.strip()
        non_empty = non_empty[~non_empty.str.lower().isin(["", "nan", "none", "null", "n/a", "na"])]
        if non_empty.empty:
            continue

        parsed_vals = non_empty.map(_parse_currency_value)
        valid_ratio = float(parsed_vals.notna().mean())
        if valid_ratio >= 0.6:
            out[col] = series.map(_parse_currency_value)
        else:
            out[col] = series.astype(str).str.strip().replace({"nan": np.nan, "None": np.nan})

    return out


def extract_kpis(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Extracts totals, profit margin, category breakdown, and trend points from a cleaned DataFrame.
    Accumulates matching columns rather than overwriting, and avoids arbitrary positional subtraction.
    """
    if not isinstance(df, pd.DataFrame) or df.empty:
        return {
            "total_revenue": 0.0,
            "total_costs": 0.0,
            "cost_known": False,
            "net_profit": 0.0,
            "profit_margin": 0.0,
            "revenue_by_category": {},
            "trend_points": [],
            "total_rows": 0,
        }

    numeric_cols = [c for c in df.select_dtypes(include=[np.number]).columns if c != "_source_file"]

    rev_cols = [c for c in numeric_cols if any(k in c for k in _REVENUE_KEYWORDS)]
    cost_cols = [
        c
        for c in numeric_cols
        if any(k in c for k in _COST_KEYWORDS) and "margin" not in c and "pct" not in c and "percent" not in c
    ]
    profit_cols = [
        c
        for c in numeric_cols
        if any(k in c for k in _PROFIT_KEYWORDS) and "margin" not in c and "pct" not in c and "percent" not in c
    ]

    total_revenue = 0.0
    for c in rev_cols:
        total_revenue += float(df[c].fillna(0.0).sum())

    total_costs = 0.0
    for c in cost_cols:
        total_costs += float(df[c].fillna(0.0).sum())
    cost_known = len(cost_cols) > 0

    if profit_cols:
        net_profit = 0.0
        for c in profit_cols:
            net_profit += float(df[c].fillna(0.0).sum())
    else:
        net_profit = total_revenue - total_costs

    total_revenue = round(total_revenue, 2)
    total_costs = round(total_costs, 2)
    net_profit = round(net_profit, 2)
    profit_margin = round((net_profit / total_revenue) * 100.0, 2) if total_revenue != 0.0 else 0.0

    # Category breakdown
    rev_by_category: Dict[str, float] = {}
    cat_col = next((c for c in df.columns if "category" in c or "segment" in c or "department" in c), None)
    amt_col_for_cat = rev_cols[0] if rev_cols else (numeric_cols[0] if numeric_cols else None)
    if cat_col and amt_col_for_cat:
        grouped = (
            df.groupby(df[cat_col].fillna("Uncategorized").astype(str).str.strip(), dropna=False)[amt_col_for_cat]
            .sum()
            .sort_values(ascending=False)
        )
        for k, v in grouped.head(10).items():
            label = str(k).strip() or "Uncategorized"
            rev_by_category[label] = round(float(v or 0.0), 2)

    # Trend points over time if a date column exists
    trend_points: List[Dict[str, Any]] = []
    date_col = next((c for c in df.columns if "date" in c or "month" in c or "period" in c), None)
    if date_col:
        parsed_dates = pd.to_datetime(df[date_col], errors="coerce")
        valid_date_mask = parsed_dates.notna()
        if valid_date_mask.any():
            temp_trend = pd.DataFrame(
                {
                    "period": parsed_dates[valid_date_mask].dt.to_period("M").astype(str),
                    "revenue": df.loc[valid_date_mask, rev_cols[0]].fillna(0.0) if rev_cols else 0.0,
                    "cost": df.loc[valid_date_mask, cost_cols[0]].fillna(0.0) if cost_cols else 0.0,
                }
            )
            agg = temp_trend.groupby("period", as_index=False)[["revenue", "cost"]].sum().sort_values("period")
            for _, r in agg.iterrows():
                rev_p = round(float(r["revenue"]), 2)
                cost_p = round(float(r["cost"]), 2)
                trend_points.append(
                    {
                        "period": str(r["period"]),
                        "revenue": rev_p,
                        "cost": cost_p,
                        "net_profit": round(rev_p - cost_p, 2),
                    }
                )

    return {
        "total_revenue": total_revenue,
        "total_costs": total_costs,
        "cost_known": cost_known,
        "net_profit": net_profit,
        "profit_margin": profit_margin,
        "revenue_by_category": rev_by_category,
        "trend_points": trend_points,
        "total_rows": int(len(df)),
    }


def detect_outliers(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """
    Detects statistical outliers using the 1.5x IQR rule on numeric columns
    and returns 1-based row numbers with optional source file metadata.
    """
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []

    outliers: List[Dict[str, Any]] = []
    numeric_cols = [c for c in df.select_dtypes(include=[np.number]).columns if c != "_source_file"]

    for col in numeric_cols:
        series = df[col].dropna()
        if len(series) < 8:
            continue
        q1 = float(series.quantile(0.25))
        q3 = float(series.quantile(0.75))
        iqr = q3 - q1
        if iqr <= 0:
            continue
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr

        flagged = df[(df[col] < lower) | (df[col] > upper)]
        for pos_idx, (_, row) in enumerate(flagged.head(20).iterrows()):
            row_number = pos_idx + 1
            item: Dict[str, Any] = {
                "row": row_number,
                "column": col,
                "value": round(float(row[col]), 2),
                "reason": f"Outside 1.5x IQR range ({lower:,.2f} to {upper:,.2f})",
            }
            if "_source_file" in df.columns:
                item["source_file"] = str(row.get("_source_file") or "")
            outliers.append(item)

    return outliers