"""
analysis.py - FINCH Data Cleaning, Column Role Detection, Date Parsing, KPI & Health Engine
Single source of truth for KPIs and data quality metrics.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger("finch.analysis")

ROLE_REVENUE = "revenue"
ROLE_COST = "cost"
ROLE_PROFIT = "profit"
ROLE_AMOUNT = "amount"
ROLE_DATE = "date"
ROLE_CATEGORY = "category"
ROLE_ID = "id"
ROLE_QUANTITY = "quantity"
ROLE_PERCENT = "percent"
ROLE_TYPE = "type"
ROLE_UNKNOWN = "unknown"

_REVENUE_TOKENS = {"revenue", "sales", "income", "turnover", "inflow", "takings", "receipts", "proceeds"}
_COST_TOKENS = {"cost", "costs", "expense", "expenses", "opex", "cogs", "outflow", "spend", "spending", "overhead", "bill", "bills"}
_PROFIT_TOKENS = {"profit", "earnings", "surplus", "ebit", "ebitda"}
_AMOUNT_TOKENS = {"amount", "total", "subtotal", "value", "balance", "price", "charge"}
_DATE_TOKENS = {"date", "day", "month", "year", "period", "timestamp", "created", "posted", "txn_date", "tx_date"}
_CATEGORY_TOKENS = {"category", "cat", "department", "dept", "product", "item", "service", "segment", "line", "class", "channel"}
_ID_TOKENS = {"id", "uuid", "guid", "code", "sku", "ref", "reference", "phone", "mobile", "tel", "zip", "postal", "account", "acct", "invoice", "order", "ticket", "ssn", "nin", "bvn"}
_QUANTITY_TOKENS = {"qty", "quantity", "units", "count", "volume", "headcount"}
_PERCENT_TOKENS = {"margin", "pct", "percent", "percentage", "rate", "ratio", "roi", "roa", "roe", "apr"}
_TYPE_TOKENS = {"type", "txn_type", "tx_type", "entry_type", "direction", "dr_cr", "debit_credit"}
_NON_REVENUE_SCORE_TOKENS = {"score", "rating", "stars", "review", "rank", "index"}

_COMMON_DATE_FORMATS = [
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d/%m/%y",
    "%d-%m-%y",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%m/%d/%Y",
]


def tokenize_header(col_name: str) -> List[str]:
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(col_name or "").strip().lower())
    normalized = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    return [tok for tok in normalized.split("_") if tok]


def parse_currency_value(val: Any) -> Optional[float]:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float, np.number)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    if isinstance(val, Decimal):
        fval = float(val)
        return fval if math.isfinite(fval) else None

    s = str(val).strip()
    if not s or s.lower() in {"na", "n/a", "nan", "none", "null", "-", "--", "tbd"}:
        return None

    if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", s) or re.fullmatch(r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}", s):
        return None

    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    if s.startswith("-"):
        negative = True
        s = s[1:].strip()
    elif s.startswith("+"):
        s = s[1:].strip()

    s = re.sub(r"\b(ngn|usd|eur|gbp|cad|aud|zar|kes|ghs)\b", "", s, flags=re.IGNORECASE).strip()
    s = s.replace("₦", "").replace("$", "").replace("€", "").replace("£", "").replace("%", "").strip()
    s = s.replace(" ", "")

    if not s:
        return None

    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = f"{parts[0]}.{parts[1]}"
        else:
            s = "".join(parts)

    if not re.fullmatch(r"\d+(?:\.\d+)?", s):
        return None

    try:
        num = float(s)
        if not math.isfinite(num):
            return None
        return -num if negative else num
    except ValueError:
        return None


def coerce_numeric_series(series: pd.Series, allow_id_like: bool = False) -> pd.Series:
    col_tokens = set(tokenize_header(str(series.name or "")))
    if not allow_id_like and (col_tokens & _ID_TOKENS):
        return pd.Series([np.nan] * len(series), index=series.index, dtype="float64")
    parsed = series.map(parse_currency_value)
    return pd.to_numeric(parsed, errors="coerce").astype("float64")


def parse_dates_safely(series: pd.Series) -> Tuple[pd.Series, float, Optional[str]]:
    """
    Parses dates using dayfirst=True and format inference.
    Returns (parsed_series, parse_ratio, best_format).
    Does NOT mutate the input series in place.
    """
    if len(series) == 0:
        return pd.Series([], index=series.index, dtype="datetime64[ns]"), 0.0, None

    if pd.api.types.is_datetime64_any_dtype(series):
        parsed = pd.to_datetime(series, errors="coerce")
        ratio = float(parsed.notna().mean())
        return parsed, ratio, "datetime64"

    non_null = series.dropna().astype(str).str.strip()
    non_null = non_null[non_null != ""]
    if len(non_null) == 0:
        return pd.Series([pd.NaT] * len(series), index=series.index, dtype="datetime64[ns]"), 0.0, None

    best_series = pd.Series([pd.NaT] * len(series), index=series.index, dtype="datetime64[ns]")
    best_ratio = 0.0
    best_fmt: Optional[str] = None

    for fmt in _COMMON_DATE_FORMATS:
        try:
            candidate = pd.to_datetime(series, format=fmt, errors="coerce")
            ratio = float(candidate.notna().mean())
            if ratio > best_ratio:
                best_ratio = ratio
                best_series = candidate
                best_fmt = fmt
        except Exception:
            continue

    fallback = pd.to_datetime(series, errors="coerce", dayfirst=True)
    fb_ratio = float(fallback.notna().mean())
    if fb_ratio > best_ratio:
        best_ratio = fb_ratio
        best_series = fallback
        best_fmt = "dayfirst_infer"

    return best_series, best_ratio, best_fmt


def detect_column_roles(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Single column-role detector using token matching on snake_case headers.
    """
    roles_by_col: Dict[str, str] = {}
    notes: List[str] = []

    revenue_candidates: List[str] = []
    cost_candidates: List[str] = []
    profit_candidates: List[str] = []
    amount_candidates: List[str] = []
    date_candidates: List[Tuple[str, float]] = []
    category_candidates: List[str] = []
    id_candidates: List[str] = []
    quantity_candidates: List[str] = []
    percent_candidates: List[str] = []
    type_candidates: List[str] = []

    for col in df.columns:
        tokens = tokenize_header(str(col))
        tok_set = set(tokens)
        series = df[col]

        if tok_set & _PERCENT_TOKENS or any(t.endswith("pct") or t.endswith("rate") for t in tokens):
            roles_by_col[col] = ROLE_PERCENT
            percent_candidates.append(col)
            continue

        if tok_set & _ID_TOKENS or col.lower().endswith("_id") or col.lower().endswith("_code") or col.lower().endswith("_no"):
            roles_by_col[col] = ROLE_ID
            id_candidates.append(col)
            continue

        if tok_set & _TYPE_TOKENS:
            roles_by_col[col] = ROLE_TYPE
            type_candidates.append(col)
            continue

        if (tok_set & _NON_REVENUE_SCORE_TOKENS) and not (tok_set & _REVENUE_TOKENS):
            roles_by_col[col] = ROLE_UNKNOWN
            notes.append(f"Excluded '{col}' from financial totals (score/rating column).")
            continue

        is_cogs = ("cost" in tok_set and "sales" in tok_set) or ("cogs" in tok_set)
        if is_cogs or (tok_set & _COST_TOKENS):
            roles_by_col[col] = ROLE_COST
            cost_candidates.append(col)
            continue

        if (tok_set & _PROFIT_TOKENS) or ("net" in tok_set and ("profit" in tok_set or "income" in tok_set)):
            roles_by_col[col] = ROLE_PROFIT
            profit_candidates.append(col)
            continue

        if (tok_set & _REVENUE_TOKENS) or ("net" in tok_set and "sales" in tok_set):
            roles_by_col[col] = ROLE_REVENUE
            revenue_candidates.append(col)
            continue

        if tok_set & _QUANTITY_TOKENS:
            roles_by_col[col] = ROLE_QUANTITY
            quantity_candidates.append(col)
            continue

        if tok_set & _AMOUNT_TOKENS:
            roles_by_col[col] = ROLE_AMOUNT
            amount_candidates.append(col)
            continue

        parsed_dates, dt_ratio, _ = parse_dates_safely(series)
        if (tok_set & _DATE_TOKENS) or dt_ratio >= 0.8:
            roles_by_col[col] = ROLE_DATE
            date_candidates.append((col, dt_ratio))
            continue

        if tok_set & _CATEGORY_TOKENS:
            roles_by_col[col] = ROLE_CATEGORY
            category_candidates.append(col)
            continue

        if pd.api.types.is_string_dtype(series) or pd.api.types.is_object_dtype(series):
            non_null = series.dropna().astype(str).str.strip()
            if len(non_null) > 0:
                unique_ratio = non_null.nunique() / max(len(non_null), 1)
                if non_null.nunique() <= 50 and unique_ratio <= 0.6:
                    roles_by_col[col] = ROLE_CATEGORY
                    category_candidates.append(col)
                    continue

        roles_by_col[col] = ROLE_UNKNOWN

    chosen_revenue: Optional[str] = None
    if revenue_candidates:
        total_like = [c for c in revenue_candidates if "total" in set(tokenize_header(c)) or "net" in set(tokenize_header(c))]
        chosen_revenue = total_like[0] if total_like else revenue_candidates[0]
        if len(revenue_candidates) > 1:
            notes.append(f"Selected '{chosen_revenue}' among multiple revenue columns {revenue_candidates} to avoid double-counting.")
    elif amount_candidates:
        total_like = [c for c in amount_candidates if "total" in set(tokenize_header(c)) or "amount" in set(tokenize_header(c))]
        chosen_revenue = total_like[0] if total_like else amount_candidates[0]
        notes.append(f"Mapped '{chosen_revenue}' as primary amount/revenue column.")
    else:
        notes.append("No revenue column auto-detected; please select one in the sidebar if needed.")

    chosen_cost: Optional[str] = cost_candidates[0] if cost_candidates else None
    if len(cost_candidates) > 1:
        total_cost_like = [c for c in cost_candidates if "total" in set(tokenize_header(c)) or "cogs" in set(tokenize_header(c))]
        if total_cost_like:
            chosen_cost = total_cost_like[0]
        notes.append(f"Selected '{chosen_cost}' among cost columns {cost_candidates}.")

    chosen_profit: Optional[str] = profit_candidates[0] if profit_candidates else None
    chosen_type: Optional[str] = type_candidates[0] if type_candidates else None

    chosen_date: Optional[str] = None
    if date_candidates:
        ranked_dates = sorted(
            date_candidates,
            key=lambda item: (1 if (set(tokenize_header(item[0])) & _DATE_TOKENS) else 0, item[1]),
            reverse=True,
        )
        chosen_date = ranked_dates[0][0]

    chosen_category: Optional[str] = None
    valid_cats = [c for c in category_candidates if roles_by_col.get(c) not in {ROLE_ID, ROLE_DATE}]
    if valid_cats:
        explicit_cats = [c for c in valid_cats if set(tokenize_header(c)) & _CATEGORY_TOKENS]
        chosen_category = explicit_cats[0] if explicit_cats else valid_cats[0]

    confidence = "high" if (chosen_revenue and (chosen_cost or chosen_type)) else ("medium" if chosen_revenue else "low")

    return {
        "roles_by_col": roles_by_col,
        "revenue_column": chosen_revenue,
        "cost_column": chosen_cost,
        "profit_column": chosen_profit,
        "type_column": chosen_type,
        "date_column": chosen_date,
        "category_column": chosen_category,
        "quantity_columns": quantity_candidates,
        "percent_columns": percent_candidates,
        "id_columns": id_candidates,
        "confidence": confidence,
        "notes": notes,
    }


def clean_data(df: pd.DataFrame, column_overrides: Optional[Dict[str, Optional[str]]] = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    cleaned = df.copy()
    role_info = detect_column_roles(cleaned)
    overrides = column_overrides or {}

    for key, role_key in [
        ("revenue_col", "revenue_column"),
        ("cost_col", "cost_column"),
        ("category_col", "category_column"),
        ("date_col", "date_column"),
        ("type_col", "type_column"),
    ]:
        if key in overrides and overrides[key] is not None:
            role_info[role_key] = overrides[key] or None

    parse_issues = 0
    invalid_date_count = 0

    for col in list(cleaned.columns):
        if col in {"_source_file", "_source_row", "_dup_status", "_dup_action", "_is_duplicate", "_dup_key"}:
            continue
        role = role_info["roles_by_col"].get(col, ROLE_UNKNOWN)
        if col == role_info.get("date_column") or role == ROLE_DATE:
            parsed_dt, ratio, _ = parse_dates_safely(cleaned[col])
            non_null_raw = int(cleaned[col].notna().sum())
            invalid_date_count += max(0, non_null_raw - int(parsed_dt.notna().sum()))
            if ratio >= 0.90:
                cleaned[col] = parsed_dt
            else:
                cleaned[f"{col}__parsed_date"] = parsed_dt
        elif role in {ROLE_REVENUE, ROLE_COST, ROLE_PROFIT, ROLE_AMOUNT, ROLE_QUANTITY, ROLE_PERCENT}:
            before_non_null = int(cleaned[col].notna().sum())
            coerced = coerce_numeric_series(cleaned[col], allow_id_like=False)
            after_non_null = int(coerced.notna().sum())
            if after_non_null > 0 or before_non_null == 0:
                parse_issues += max(0, before_non_null - after_non_null)
                cleaned[col] = coerced

    lower_cols = {c.lower(): c for c in cleaned.columns}
    if not role_info.get("date_column") and "year" in lower_cols and "month" in lower_cols:
        yr_num = coerce_numeric_series(cleaned[lower_cols["year"]], allow_id_like=True)
        mo_num = coerce_numeric_series(cleaned[lower_cols["month"]], allow_id_like=True)
        valid_ym = yr_num.notna() & mo_num.notna() & (mo_num >= 1) & (mo_num <= 12)
        if valid_ym.any():
            period_col = pd.Series([None] * len(cleaned), index=cleaned.index, dtype="object")
            for idx in cleaned.index[valid_ym]:
                period_col.loc[idx] = f"{int(yr_num.loc[idx]):04d}-{int(mo_num.loc[idx]):02d}"
            cleaned["_derived_period"] = period_col
            role_info["date_column"] = "_derived_period"

    ledger_summary: Dict[str, Any] = {"is_ledger": False, "inflow_total": 0.0, "outflow_total": 0.0}
    rev_col = role_info.get("revenue_column")
    type_col = role_info.get("type_column")
    if rev_col and rev_col in cleaned.columns:
        rev_series = coerce_numeric_series(cleaned[rev_col])
        if type_col and type_col in cleaned.columns:
            t_series = cleaned[type_col].astype(str).str.strip().str.lower()
            is_outflow = t_series.isin({"debit", "dr", "outflow", "expense", "payment", "withdraw", "withdrawal"})
            is_inflow = t_series.isin({"credit", "cr", "inflow", "deposit", "receipt", "income", "sale"})
            if is_outflow.any() or is_inflow.any():
                inflow_val = float(rev_series[is_inflow].abs().sum()) if is_inflow.any() else float(rev_series[~is_outflow & (rev_series > 0)].sum())
                outflow_val = float(rev_series[is_outflow].abs().sum())
                ledger_summary = {
                    "is_ledger": True,
                    "inflow_total": round(inflow_val, 2),
                    "outflow_total": round(outflow_val, 2),
                }
                if not role_info.get("cost_column") and outflow_val > 0:
                    cleaned["_ledger_outflow"] = np.where(is_outflow, rev_series.abs(), 0.0)
                    cleaned[rev_col] = np.where(is_inflow, rev_series.abs(), np.where(~is_outflow & (rev_series > 0), rev_series, 0.0))
                    role_info["cost_column"] = "_ledger_outflow"

    meta = {
        "rows": int(len(cleaned)),
        "columns": int(len(cleaned.columns)),
        "parse_issues": int(parse_issues),
        "invalid_date_count": int(invalid_date_count),
        "role_detection": role_info,
        "ledger_summary": ledger_summary,
    }
    return cleaned, meta


def generate_health_score(
    df: pd.DataFrame,
    missing_cells: Optional[int] = None,
    duplicate_rows: int = 0,
    parse_issues: int = 0,
    invalid_id_count: int = 0,
    invalid_date_count: int = 0,
) -> Dict[str, Any]:
    """
    Measures ONLY data quality (missing cells, duplicates, unparseable values, ID/date validity).
    Never includes a profit-margin bonus.
    """
    total_cells = max(int(df.shape[0]) * max(int(df.shape[1]), 1), 1)
    if missing_cells is None:
        missing_cells = int(df.isna().sum().sum())

    missing_ratio = float(missing_cells) / total_cells
    dup_ratio = float(max(0, duplicate_rows)) / max(int(len(df)), 1)
    parse_ratio = float(max(0, parse_issues)) / total_cells
    id_penalty = min(15.0, float(max(0, invalid_id_count)) * 0.5)
    date_penalty = min(15.0, float(max(0, invalid_date_count)) * 0.5)

    score = 100.0 - (missing_ratio * 45.0) - (dup_ratio * 30.0) - (parse_ratio * 25.0) - id_penalty - date_penalty
    final_score = round(max(0.0, min(100.0, score)), 1)

    if final_score >= 85.0:
        grade = "A"
        label = "High Reliability"
    elif final_score >= 70.0:
        grade = "B"
        label = "Good With Minor Gaps"
    elif final_score >= 50.0:
        grade = "C"
        label = "Needs Cleanup"
    else:
        grade = "D"
        label = "Low Data Quality"

    return {
        "score": final_score,
        "grade": grade,
        "label": label,
        "missing_cells": int(missing_cells),
        "duplicate_rows": int(duplicate_rows),
        "parse_issues": int(parse_issues),
        "invalid_id_count": int(invalid_id_count),
        "invalid_date_count": int(invalid_date_count),
    }


def detect_outliers(
    df: pd.DataFrame,
    numeric_cols: Optional[List[str]] = None,
    source_file_col: str = "_source_file",
    source_row_col: str = "_source_row",
    header_offset: int = 1,
    max_per_col: int = 20,
) -> List[Dict[str, Any]]:
    if df.empty:
        return []

    target_cols = numeric_cols or [
        c for c in df.select_dtypes(include=[np.number]).columns
        if not c.startswith("_") and c not in set(tokenize_header(c)) & _ID_TOKENS
    ]

    anomalies: List[Dict[str, Any]] = []
    for col in target_cols:
        if col not in df.columns:
            continue
        series = pd.to_numeric(df[col], errors="coerce")
        non_zero = series[series.notna() & (series != 0)]
        if len(non_zero) < 4:
            continue

        q1 = float(np.percentile(non_zero, 25))
        q3 = float(np.percentile(non_zero, 75))
        iqr = q3 - q1

        if iqr > 0:
            lower = q1 - 1.5 * iqr
            upper = q3 + 1.5 * iqr
            mask = non_zero[(non_zero < lower) | (non_zero > upper)]
        else:
            median = float(np.median(non_zero))
            mad = float(np.median(np.abs(non_zero - median)))
            if mad == 0:
                continue
            modified_z = 0.6745 * (non_zero - median) / mad
            mask = non_zero[np.abs(modified_z) > 3.5]

        col_count = 0
        for idx, val in mask.items():
            if col_count >= max_per_col:
                break
            src_file = str(df.loc[idx, source_file_col]) if source_file_col in df.columns and pd.notna(df.loc[idx, source_file_col]) else "uploaded_file"
            raw_row = df.loc[idx, source_row_col] if source_row_col in df.columns and pd.notna(df.loc[idx, source_row_col]) else idx
            try:
                display_row = int(raw_row) + int(header_offset)
            except (TypeError, ValueError):
                display_row = int(idx) + 1 + int(header_offset)

            anomalies.append({
                "column": col,
                "value": round(float(val), 2),
                "row_number": display_row,
                "source_file": src_file,
                "location": f"Row {display_row} in {src_file}",
                "direction": "high" if float(val) > (q3 if iqr > 0 else float(np.median(non_zero))) else "low",
            })
            col_count += 1

    return anomalies


def extract_kpis(
    df: pd.DataFrame,
    column_overrides: Optional[Dict[str, Optional[str]]] = None,
    cash_on_hand: Optional[float] = None,
    duplicate_rows: int = 0,
    reconciliation_summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cleaned_df, clean_meta = clean_data(df, column_overrides=column_overrides)
    role_info = clean_meta["role_detection"]
    rev_col = role_info.get("revenue_column")
    cost_col = role_info.get("cost_column")
    cat_col = role_info.get("category_column")
    date_col = role_info.get("date_column")

    warnings: List[str] = list(role_info.get("notes") or [])

    if rev_col and rev_col in cleaned_df.columns:
        rev_series = coerce_numeric_series(cleaned_df[rev_col])
        total_revenue: Optional[float] = round(float(rev_series.fillna(0.0).sum()), 2)
        revenue_known = True
    else:
        total_revenue = None
        revenue_known = False
        warnings.append("Revenue column not detected; select one in the sidebar to compute revenue totals.")

    if cost_col and cost_col in cleaned_df.columns:
        cost_series = coerce_numeric_series(cleaned_df[cost_col])
        total_costs: Optional[float] = round(float(cost_series.fillna(0.0).sum()), 2)
        cost_known = True
    else:
        total_costs = None
        cost_known = False
        warnings.append("Not available - add a cost/expense column to calculate costs, profit, and margin.")

    if total_revenue is not None and cost_known and total_costs is not None:
        net_profit: Optional[float] = round(total_revenue - total_costs, 2)
        profit_margin: Optional[float] = round((net_profit / total_revenue) * 100.0, 2) if total_revenue != 0 else None
    else:
        net_profit = None
        profit_margin = None

    invalid_id_count = 0
    for id_c in role_info.get("id_columns") or []:
        if id_c in cleaned_df.columns:
            s_id = cleaned_df[id_c].dropna().astype(str).str.strip()
            invalid_id_count += int((s_id == "").sum())

    missing_cells = int(cleaned_df.isna().sum().sum())
    health = generate_health_score(
        cleaned_df,
        missing_cells=missing_cells,
        duplicate_rows=duplicate_rows,
        parse_issues=clean_meta.get("parse_issues", 0),
        invalid_id_count=invalid_id_count,
        invalid_date_count=clean_meta.get("invalid_date_count", 0),
    )

    anomalies = detect_outliers(cleaned_df)

    revenue_by_category: Dict[str, float] = {}
    if cat_col and cat_col in cleaned_df.columns and rev_col and rev_col in cleaned_df.columns:
        cat_labels = cleaned_df[cat_col].fillna("Uncategorized").astype(str).str.strip()
        cat_labels = cat_labels.replace("", "Uncategorized")
        rev_vals = coerce_numeric_series(cleaned_df[rev_col]).fillna(0.0)
        grouped = rev_vals.groupby(cat_labels).sum().sort_values(ascending=False)
        revenue_by_category = {str(k): round(float(v), 2) for k, v in grouped.head(20).items()}

    trend_points: List[Dict[str, Any]] = []
    if date_col and date_col in cleaned_df.columns and rev_col and rev_col in cleaned_df.columns:
        rev_vals = coerce_numeric_series(cleaned_df[rev_col]).fillna(0.0)
        if pd.api.types.is_datetime64_any_dtype(cleaned_df[date_col]):
            dt_ser = cleaned_df[date_col]
            valid_mask = dt_ser.notna()
            if valid_mask.any():
                periods = dt_ser[valid_mask].dt.to_period("M").astype(str)
                t_grp = rev_vals[valid_mask].groupby(periods).sum().sort_index()
                trend_points = [{"period": str(p), "revenue": round(float(val), 2)} for p, val in t_grp.items()]
        else:
            p_ser = cleaned_df[date_col].dropna().astype(str).str.strip()
            valid_idx = p_ser[p_ser != ""].index
            if len(valid_idx) > 0:
                t_grp = rev_vals.loc[valid_idx].groupby(p_ser.loc[valid_idx]).sum().sort_index()
                trend_points = [{"period": str(p), "revenue": round(float(val), 2)} for p, val in t_grp.items()]

    periods_count = max(len(trend_points), 1)
    monthly_burn: Optional[float] = None
    runway_months: Optional[float] = None
    if net_profit is not None and net_profit < 0:
        monthly_burn = round(abs(net_profit) / periods_count, 2)
        if cash_on_hand is not None and cash_on_hand >= 0 and monthly_burn > 0:
            runway_months = round(float(cash_on_hand) / monthly_burn, 1)

    return {
        "metadata": {
            "total_records": int(len(cleaned_df)),
            "periods_detected": int(periods_count),
            "data_health_index": health["score"],
            "health_grade": health["grade"],
            "health_label": health["label"],
            "missing_cells": missing_cells,
            "duplicate_rows": int(duplicate_rows),
            "anomaly_count": int(len(anomalies)),
            "revenue_column": rev_col,
            "cost_column": cost_col,
            "category_column": cat_col,
            "date_column": date_col,
            "role_confidence": role_info.get("confidence", "low"),
        },
        "role_detection": role_info,
        "health": health,
        "totals": {
            "total_revenue": total_revenue,
            "revenue_known": revenue_known,
            "total_costs": total_costs,
            "cost_known": cost_known,
            "net_profit": net_profit,
            "profit_margin": profit_margin,
            "cash_on_hand": cash_on_hand,
            "monthly_burn": monthly_burn,
            "runway_months": runway_months,
            "ledger_summary": clean_meta.get("ledger_summary", {}),
        },
        "revenue_by_category": revenue_by_category,
        "trend": {"points": trend_points},
        "anomalies": anomalies,
        "reconciliation": reconciliation_summary or {},
        "warnings": warnings,
        "cleaned_df": cleaned_df,
    }


def make_json_safe(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, Decimal):
        fval = float(obj)
        return fval if math.isfinite(fval) else None
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        fval = float(obj)
        return fval if math.isfinite(fval) else None
    if isinstance(obj, (datetime, date, pd.Timestamp)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): make_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [make_json_safe(item) for item in obj]
    return str(obj)