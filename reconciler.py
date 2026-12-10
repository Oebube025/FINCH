"""
reconciler.py - Multi-file ingestion, schema normalization, duplicate row detection,
and cross-file financial reconciliation for FINCH (supports mixed .csv, .xlsx, and .xls files).
"""
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


_SYNONYM_MAP = {
    "date": ["date", "trans_date", "transaction_date", "txn_date", "posting_date", "period", "month", "created_at"],
    "reference": ["ref", "reference", "id", "txn_id", "transaction_id", "invoice", "invoice_no", "receipt", "voucher"],
    "description": ["description", "desc", "narration", "memo", "details", "particulars", "item", "product", "name"],
    "category": ["category", "cat", "department", "dept", "segment", "type", "group", "channel"],
    "revenue": ["revenue", "sales", "inflow", "income", "credit", "money_in", "receipts", "turnover"],
    "cost": ["cost", "costs", "expense", "expenses", "spending", "spend", "debit", "outflow", "money_out"],
    "profit": ["profit", "net_profit", "net", "margin", "net_income"],
    "amount": ["amount", "value", "total", "sum", "balance", "price"],
}


def _clean_header(col: Any) -> str:
    s = str(col or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "unnamed_col"


def _map_canonical_column(clean_col: str) -> str:
    for canonical, aliases in _SYNONYM_MAP.items():
        if clean_col == canonical or clean_col in aliases:
            return canonical
    return clean_col


def _coerce_numeric_series(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    cleaned = (
        series.astype(str)
        .str.replace(r"[₦$€£,\s]", "", regex=True)
        .str.replace(r"^\((.*)\)$", r"-\1", regex=True)
        .replace({"": np.nan, "nan": np.nan, "None": np.nan, "null": np.nan, "-": np.nan})
    )
    return pd.to_numeric(cleaned, errors="coerce")


def _normalize_frame(raw_df: pd.DataFrame, source_label: str) -> pd.DataFrame:
    """Normalizes headers, numeric strings, and dates while tagging each row with its source file."""
    df = raw_df.copy()
    df = df.dropna(how="all").reset_index(drop=True)
    if df.empty:
        return pd.DataFrame()

    renamed: Dict[Any, str] = {}
    seen_names: Dict[str, int] = {}
    for col in df.columns:
        base = _map_canonical_column(_clean_header(col))
        if base in seen_names:
            seen_names[base] += 1
            final_name = f"{base}_{seen_names[base]}"
        else:
            seen_names[base] = 1
            final_name = base
        renamed[col] = final_name

    df = df.rename(columns=renamed)

    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].astype(str).str.strip()
            df[col] = df[col].replace({"nan": np.nan, "None": np.nan, "": np.nan})

        if col in ("revenue", "cost", "profit", "amount") or any(
            tok in col for tok in ("rev", "sale", "cost", "exp", "spend", "profit", "amount", "total", "price")
        ):
            num_try = _coerce_numeric_series(df[col])
            if num_try.notna().sum() >= max(1, int(len(df) * 0.4)):
                df[col] = num_try

        if col == "date" or "date" in col:
            dt_try = pd.to_datetime(df[col], errors="coerce")
            if dt_try.notna().sum() >= max(1, int(len(df) * 0.4)):
                df[col] = dt_try.dt.strftime("%Y-%m-%d")

    df["_source_file"] = source_label
    df["_source_row"] = np.arange(1, len(df) + 1)
    return df


def load_uploaded_files(uploaded_files: List[Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    Reads a list of Streamlit UploadedFile objects (.csv, .xlsx, .xls).
    Returns (list of normalized table descriptors, list of non-fatal file warnings).
    """
    loaded_tables: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for f in uploaded_files:
        fname = getattr(f, "name", "uploaded_file")
        lower_name = fname.lower()
        try:
            f.seek(0)
            if lower_name.endswith(".csv"):
                raw_df = pd.read_csv(f)
                norm_df = _normalize_frame(raw_df, fname)
                if norm_df.empty:
                    warnings.append(f"{fname} is empty and was skipped.")
                else:
                    loaded_tables.append(
                        {
                            "label": fname,
                            "file_name": fname,
                            "sheet_name": None,
                            "file_type": "CSV",
                            "df": norm_df,
                        }
                    )
            elif lower_name.endswith((".xlsx", ".xls")):
                xls = pd.ExcelFile(f)
                for sheet in xls.sheet_names:
                    raw_df = pd.read_excel(xls, sheet_name=sheet)
                    label = f"{fname} [{sheet}]" if len(xls.sheet_names) > 1 else fname
                    norm_df = _normalize_frame(raw_df, label)
                    if norm_df.empty:
                        warnings.append(f"{label} had no data rows and was skipped.")
                    else:
                        loaded_tables.append(
                            {
                                "label": label,
                                "file_name": fname,
                                "sheet_name": sheet,
                                "file_type": "Excel",
                                "df": norm_df,
                            }
                        )
            else:
                warnings.append(f"{fname} has an unsupported format and was skipped.")
        except Exception as exc:
            warnings.append(f"Could not read {fname}: {exc}")

    return loaded_tables, warnings


def _detect_primary_amount_col(df: pd.DataFrame) -> Optional[str]:
    for candidate in ("amount", "revenue", "cost", "profit"):
        if candidate in df.columns and pd.api.types.is_numeric_dtype(df[candidate]):
            return candidate
    num_cols = [
        c for c in df.select_dtypes(include=[np.number]).columns
        if not c.startswith("_")
    ]
    return num_cols[0] if num_cols else None


def _build_match_keys(df: pd.DataFrame, data_cols: List[str]) -> Tuple[pd.Series, List[str]]:
    """
    Constructs a normalized composite key for duplicate and cross-file matching.
    Prefers business key fields (date, reference, description, category, amount/revenue/cost)
    when present; falls back to all shared data columns.
    """
    preferred = [
        c for c in ("date", "reference", "description", "category", "revenue", "cost", "profit", "amount")
        if c in data_cols
    ]
    key_cols = preferred if len(preferred) >= 2 else data_cols

    parts: List[pd.Series] = []
    for col in key_cols:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s):
            parts.append(s.fillna(0.0).round(2).map(lambda v: f"{v:.2f}"))
        else:
            parts.append(
                s.fillna("")
                .astype(str)
                .str.strip()
                .str.lower()
                .str.replace(r"\s+", " ", regex=True)
            )

    if not parts:
        return pd.Series([""] * len(df), index=df.index), []

    composite = parts[0]
    for p in parts[1:]:
        composite = composite + "|" + p
    return composite, key_cols


def reconcile_files(
    uploaded_files: List[Any],
    deduplicate_for_analysis: bool = True,
) -> Dict[str, Any]:
    """
    Loads, normalizes, detects duplicates (both within-file and cross-file),
    and reconciles multiple CSV and/or Excel files.
    """
    tables, warnings = load_uploaded_files(uploaded_files)
    if not tables:
        return {
            "ok": False,
            "warnings": warnings or ["No readable rows were found in the uploaded files."],
            "tables": [],
            "combined_df": pd.DataFrame(),
            "reconciled_df": pd.DataFrame(),
            "duplicates_df": pd.DataFrame(),
            "unmatched_df": pd.DataFrame(),
            "matched_df": pd.DataFrame(),
            "summary": {},
            "source_breakdown": pd.DataFrame(),
        }

    frames = [t["df"] for t in tables]
    combined = pd.concat(frames, ignore_index=True, sort=False)

    meta_cols = {"_source_file", "_source_row"}
    data_cols = [c for c in combined.columns if c not in meta_cols]

    composite_key, key_cols = _build_match_keys(combined, data_cols)
    combined["_match_key"] = composite_key

    # Exact duplicate detection across all normalized data columns
    exact_dup_mask = combined.duplicated(subset=data_cols, keep="first") if data_cols else pd.Series(False, index=combined.index)

    # Key-based duplicate detection (catches same transaction across CSV & Excel even if extra columns differ)
    key_dup_mask = combined.duplicated(subset=["_match_key"], keep="first") if key_cols else exact_dup_mask
    any_dup_mask = exact_dup_mask | key_dup_mask

    # Classify whether a duplicate occurred within the same file or across different files
    first_source_by_key = combined.groupby("_match_key")["_source_file"].transform("first")
    dup_scope = np.where(
        ~any_dup_mask,
        "Unique",
        np.where(combined["_source_file"] == first_source_by_key, "Within-File Duplicate", "Cross-File Duplicate"),
    )
    combined["_duplicate_status"] = dup_scope

    duplicates_df = combined[any_dup_mask].copy()
    reconciled_df = combined[~any_dup_mask].copy() if deduplicate_for_analysis else combined.copy()

    # Cross-file reconciliation: records appearing in >= 2 distinct source files vs only 1 source file
    distinct_sources_per_key = combined.groupby("_match_key")["_source_file"].transform("nunique")
    is_multi_source = len(tables) >= 2
    if is_multi_source:
        matched_df = combined[distinct_sources_per_key >= 2].copy()
        unmatched_df = combined[distinct_sources_per_key == 1].copy()
    else:
        matched_df = pd.DataFrame()
        unmatched_df = pd.DataFrame()

    primary_amt_col = _detect_primary_amount_col(combined)
    dup_amount = float(duplicates_df[primary_amt_col].fillna(0.0).sum()) if (primary_amt_col and not duplicates_df.empty) else 0.0
    unmatched_amount = float(unmatched_df[primary_amt_col].fillna(0.0).sum()) if (primary_amt_col and not unmatched_df.empty) else 0.0

    # Per-file summary table
    breakdown_rows: List[Dict[str, Any]] = []
    for t in tables:
        lbl = t["label"]
        sub = combined[combined["_source_file"] == lbl]
        sub_dups = int((sub["_duplicate_status"] != "Unique").sum())
        sub_rev = float(sub["revenue"].fillna(0.0).sum()) if "revenue" in sub.columns else 0.0
        sub_cost = float(sub["cost"].fillna(0.0).sum()) if "cost" in sub.columns else 0.0
        sub_amt = float(sub[primary_amt_col].fillna(0.0).sum()) if primary_amt_col else 0.0
        breakdown_rows.append(
            {
                "Source File / Sheet": lbl,
                "Format": t["file_type"],
                "Total Rows": int(len(sub)),
                "Duplicate Rows": sub_dups,
                "Clean Unique Rows": int(len(sub) - sub_dups),
                "Primary Amount Sum": sub_amt,
                "Revenue Sum": sub_rev,
                "Cost Sum": sub_cost,
            }
        )
    source_breakdown = pd.DataFrame(breakdown_rows)

    within_dups = int((combined["_duplicate_status"] == "Within-File Duplicate").sum())
    cross_dups = int((combined["_duplicate_status"] == "Cross-File Duplicate").sum())

    summary = {
        "files_loaded": len(tables),
        "is_multi_file": is_multi_source,
        "total_raw_rows": int(len(combined)),
        "clean_unique_rows": int((combined["_duplicate_status"] == "Unique").sum()),
        "total_duplicate_rows": int(any_dup_mask.sum()),
        "within_file_duplicates": within_dups,
        "cross_file_duplicates": cross_dups,
        "duplicate_amount_impact": dup_amount,
        "matched_cross_file_rows": int(len(matched_df)),
        "unmatched_rows": int(len(unmatched_df)),
        "unmatched_amount_impact": unmatched_amount,
        "match_keys_used": key_cols,
        "primary_amount_col": primary_amt_col or "N/A",
    }

    # Drop internal helper columns from the analysis DataFrame passed to downstream KPI/chart modules
    clean_for_analysis = reconciled_df.drop(
        columns=[c for c in ("_match_key", "_duplicate_status", "_source_row") if c in reconciled_df.columns]
    )

    return {
        "ok": True,
        "warnings": warnings,
        "tables": tables,
        "combined_df": combined,
        "reconciled_df": clean_for_analysis,
        "duplicates_df": duplicates_df,
        "unmatched_df": unmatched_df,
        "matched_df": matched_df,
        "summary": summary,
        "source_breakdown": source_breakdown,
    }