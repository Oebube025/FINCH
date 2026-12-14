"""
reconciler.py - FINCH Multi-File Ledger Reconciliation & Duplicate/Anomaly Detector
Reconciles multiple CSV/Excel/JSON/TXT/PDF-extracted DataFrames cleanly without
dropping legitimate repeat transactions or corrupting non-amount columns.
"""
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

_AMOUNT_HINTS = ("revenue", "sales", "inflow", "income", "amount", "cost", "expense", "spend", "outflow", "profit")
_NON_AMOUNT_EXCLUDE = (
    "id",
    "code",
    "ref",
    "phone",
    "zip",
    "postal",
    "qty",
    "quantity",
    "unit_price",
    "price_per",
    "weight",
    "margin",
    "percent",
    "pct",
    "rate",
    "year",
    "month",
    "day",
    "date",
    "time",
)


def _normalize_col_name(col: Any) -> str:
    return str(col).strip().lower().replace(" ", "_").replace("-", "_")


def _is_likely_amount_col(col_name: str) -> bool:
    norm = _normalize_col_name(col_name)
    if any(excl in norm for excl in _NON_AMOUNT_EXCLUDE):
        return False
    return any(hint in norm for hint in _AMOUNT_HINTS)


def _clean_currency_series(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")

    as_str = series.astype(str).str.strip()
    # Convert accounting parentheses like (1,200.50) -> -1200.50
    neg_mask = as_str.str.match(r"^\(.*\)$")
    cleaned = as_str.str.replace(r"[$₦€£,\s]", "", regex=True)
    cleaned = cleaned.str.replace(r"^\((.*)\)$", r"-\1", regex=True)
    # Guard against stray parentheses turning into double minus
    cleaned = cleaned.str.replace("(", "", regex=False).str.replace(")", "", regex=False)
    num = pd.to_numeric(cleaned, errors="coerce")
    num = np.where(neg_mask & num.notna() & (num > 0), -num, num)
    return pd.Series(num, index=series.index, dtype="float64")


def _build_soft_match_key(df: pd.DataFrame) -> pd.Series:
    preferred = ["date", "reference", "description", "category", "revenue", "cost", "profit", "amount"]
    present = [c for c in preferred if c in df.columns]
    if not present:
        present = [c for c in df.columns if not str(c).startswith("_")][:4]

    if not present:
        return pd.Series([""] * len(df), index=df.index, dtype="object")

    parts: List[pd.Series] = []
    for col in present:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s):
            formatted = s.fillna(0.0).round(2).astype(str)
        else:
            formatted = s.fillna("").astype(str).str.strip().str.lower()
        parts.append(formatted)

    combined = parts[0]
    for p in parts[1:]:
        combined = combined + "|" + p
    return combined


def reconcile_datasets(
    datasets: List[Tuple[str, pd.DataFrame]],
    auto_deduplicate: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Merges and reconciles one or more DataFrames.
    - Removes exact duplicate rows when `auto_deduplicate=True`.
    - Flags soft key collisions separately so legitimate repeat entries aren't silently erased.
    - Detects statistical anomalies on likely monetary columns.
    """
    valid_items = [(str(name or "File"), df.copy()) for name, df in (datasets or []) if isinstance(df, pd.DataFrame) and not df.empty]
    if not valid_items:
        empty_df = pd.DataFrame()
        return empty_df, {
            "total_rows_before": 0,
            "total_rows_after": 0,
            "exact_duplicates_removed": 0,
            "soft_duplicate_warnings": 0,
            "duplicate_rows": 0,
            "dup_amount": 0.0,
            "anomalies": [],
            "columns_reconciled": [],
        }

    frames: List[pd.DataFrame] = []
    for fname, df in valid_items:
        renamed_cols = {c: _normalize_col_name(c) for c in df.columns}
        temp = df.rename(columns=renamed_cols).copy()
        temp["_source_file"] = fname

        for col in list(temp.columns):
            if col == "_source_file":
                continue
            if _is_likely_amount_col(col) and not pd.api.types.is_numeric_dtype(temp[col]):
                coerced = _clean_currency_series(temp[col])
                non_null_ratio = coerced.notna().mean() if len(coerced) > 0 else 0.0
                if non_null_ratio >= 0.5:
                    temp[col] = coerced

        frames.append(temp)

    merged = pd.concat(frames, ignore_index=True, sort=False)
    rows_before = len(merged)

    feature_cols = [c for c in merged.columns if c != "_source_file"]
    exact_dup_mask = merged.duplicated(subset=feature_cols, keep="first") if feature_cols else pd.Series([False] * len(merged))
    exact_dup_count = int(exact_dup_mask.sum())

    soft_keys = _build_soft_match_key(merged)
    soft_dup_mask = (~exact_dup_mask) & soft_keys.ne("") & soft_keys.duplicated(keep="first")
    soft_dup_count = int(soft_dup_mask.sum())

    # Calculate duplicate amount only on exact duplicate rows
    dup_amount = 0.0
    if exact_dup_count > 0:
        amount_cols = [c for c in merged.columns if _is_likely_amount_col(c) and pd.api.types.is_numeric_dtype(merged[c])]
        if amount_cols:
            primary_col = amount_cols[0]
            dup_amount = round(float(merged.loc[exact_dup_mask, primary_col].fillna(0.0).sum()), 2)

    if auto_deduplicate and exact_dup_count > 0:
        merged = merged.loc[~exact_dup_mask].reset_index(drop=True)

    # Detect statistical outliers (IQR rule) on numeric columns with >= 8 values
    anomalies: List[Dict[str, Any]] = []
    numeric_cols = [c for c in merged.select_dtypes(include=[np.number]).columns if c != "_source_file"]
    for col in numeric_cols:
        series = merged[col].dropna()
        if len(series) < 8:
            continue
        q1 = float(series.quantile(0.25))
        q3 = float(series.quantile(0.75))
        iqr = q3 - q1
        if iqr <= 0:
            continue
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        outlier_rows = merged[(merged[col] < lower) | (merged[col] > upper)]
        for idx, row in outlier_rows.head(15).iterrows():
            anomalies.append(
                {
                    "row": int(idx) + 1,
                    "column": col,
                    "value": round(float(row[col]), 2),
                    "source_file": str(row.get("_source_file") or ""),
                    "reason": f"Outside 1.5x IQR bounds ({lower:,.2f} to {upper:,.2f})",
                }
            )

    summary = {
        "total_rows_before": rows_before,
        "total_rows_after": len(merged),
        "exact_duplicates_removed": exact_dup_count if auto_deduplicate else 0,
        "exact_duplicates_found": exact_dup_count,
        "soft_duplicate_warnings": soft_dup_count,
        "duplicate_rows": exact_dup_count if auto_deduplicate else (exact_dup_count + soft_dup_count),
        "dup_amount": dup_amount,
        "anomalies": anomalies,
        "columns_reconciled": [c for c in merged.columns if c != "_source_file"],
    }
    return merged, summary