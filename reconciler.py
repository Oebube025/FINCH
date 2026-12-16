"""
reconciler.py - FINCH Multi-File Ingestion, Header Detection & Duplicate Reconciliation
"""

from __future__ import annotations

import hashlib
import io
import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from analysis import parse_currency_value, tokenize_header

logger = logging.getLogger("finch.reconciler")

_SYNONYM_MAP: Dict[str, str] = {
    "revenue": "revenue",
    "sales": "revenue",
    "income": "revenue",
    "turnover": "revenue",
    "cost": "cost",
    "costs": "cost",
    "expense": "cost",
    "expenses": "cost",
    "cogs": "cost",
    "cost_of_sales": "cost",
    "profit": "profit",
    "net_profit": "profit",
    "category": "category",
    "department": "category",
    "product": "category",
    "item": "category",
    "date": "date",
    "txn_date": "date",
    "id": "id",
    "reference": "id",
    "ref": "id",
    "invoice_id": "id",
    "order_id": "id",
}

_AMOUNT_TOKENS = {"amount", "total", "subtotal", "value", "revenue", "sales", "cost", "costs", "expense", "expenses", "profit"}
_NON_AMOUNT_EXCLUDE = {"zip", "postal", "phone", "mobile", "fax", "ssn", "nin", "bvn", "year", "month", "day"}


def _is_likely_amount_col(col_name: str) -> bool:
    tokens = set(tokenize_header(col_name))
    if tokens & _NON_AMOUNT_EXCLUDE:
        return False
    return bool(tokens & _AMOUNT_TOKENS)


def _detect_header_row(rows: List[List[Any]]) -> int:
    for idx, row in enumerate(rows[:15]):
        non_empty = [c for c in row if c is not None and str(c).strip() != ""]
        if len(non_empty) < 2:
            continue
        text_like = sum(
            1 for c in non_empty
            if isinstance(c, str) and not c.strip().replace(".", "", 1).replace("-", "", 1).isdigit()
        )
        if (text_like / len(non_empty)) >= 0.60:
            return idx
    return 0


def _read_csv_bytes(raw_bytes: bytes, filename: str) -> pd.DataFrame:
    last_err: Optional[Exception] = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            sample_lines = [line.split(",") for line in text.splitlines()[:15] if line.strip()]
            hdr_idx = _detect_header_row(sample_lines) if sample_lines else 0
            return pd.read_csv(io.StringIO(text), skiprows=hdr_idx, sep=None, engine="python")
        except Exception as exc:
            last_err = exc
    raise ValueError(f"Unable to parse CSV '{filename}': {last_err}")


def _read_excel_bytes(raw_bytes: bytes, filename: str) -> pd.DataFrame:
    lower = filename.lower()
    if b"EncryptedPackage" in raw_bytes[:4096]:
        raise ValueError(f"'{filename}' appears to be password-protected. Please export an unlocked file.")
    try:
        engine = "openpyxl" if lower.endswith(".xlsx") else "xlrd"
        preview = pd.read_excel(io.BytesIO(raw_bytes), header=None, nrows=15, engine=engine)
        hdr_idx = _detect_header_row(preview.values.tolist())
        return pd.read_excel(io.BytesIO(raw_bytes), header=hdr_idx, engine=engine)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Unable to read Excel workbook '{filename}' (file may be corrupt or unsupported): {exc}")


def load_uploaded_files(
    uploaded_files: List[Any],
    max_file_mb: int = 25,
    max_rows: int = 50000,
) -> List[Tuple[str, pd.DataFrame]]:
    loaded: List[Tuple[str, pd.DataFrame]] = []
    max_bytes = max_file_mb * 1024 * 1024

    for f in uploaded_files or []:
        name = str(getattr(f, "name", "dataset.csv"))
        raw_bytes = f.getvalue() if hasattr(f, "getvalue") else f.read()
        if len(raw_bytes) == 0:
            raise ValueError(f"File '{name}' is empty.")
        if len(raw_bytes) > max_bytes:
            raise ValueError(f"File '{name}' exceeds the {max_file_mb} MB limit.")

        lower = name.lower()
        if lower.endswith(".csv"):
            df = _read_csv_bytes(raw_bytes, name)
        elif lower.endswith(".xlsx") or lower.endswith(".xls"):
            df = _read_excel_bytes(raw_bytes, name)
        else:
            raise ValueError(f"Unsupported file format for '{name}'. Upload .csv, .xlsx, or .xls.")

        if len(df) > max_rows:
            raise ValueError(f"File '{name}' has {len(df)} rows, exceeding the {max_rows}-row limit.")

        df = df.dropna(how="all").copy()
        df.columns = [
            "_".join(tokenize_header(str(c))) or f"col_{i}"
            for i, c in enumerate(df.columns)
        ]
        seen: Dict[str, int] = {}
        unique_cols: List[str] = []
        for c in df.columns:
            cnt = seen.get(c, 0) + 1
            seen[c] = cnt
            unique_cols.append(c if cnt == 1 else f"{c}_{cnt}")
        df.columns = unique_cols

        df["_source_file"] = name
        df["_source_row"] = np.arange(1, len(df) + 1, dtype=int)
        loaded.append((name, df))

    return loaded


def _row_signature(row: pd.Series, exclude_cols: set) -> str:
    parts: List[str] = []
    for col, val in row.items():
        if col in exclude_cols:
            continue
        num = parse_currency_value(val)
        if num is not None:
            parts.append(f"{col}={num:.4f}")
        elif val is None or (isinstance(val, float) and np.isnan(val)):
            parts.append(f"{col}=<NULL>")
        else:
            parts.append(f"{col}={str(val).strip().lower()}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def reconcile_files(
    file_entries: List[Tuple[str, pd.DataFrame]],
    remove_within_file_dups: bool = False,
    id_column: Optional[str] = None,
) -> Dict[str, Any]:
    if not file_entries:
        empty_df = pd.DataFrame()
        return {
            "reconciled_df": empty_df,
            "duplicates_df": empty_df,
            "summary": {
                "total_input_rows": 0,
                "total_duplicate_rows": 0,
                "within_file_duplicates": 0,
                "cross_file_duplicates": 0,
                "removed_count": 0,
                "flagged_only_count": 0,
                "kept_rows": 0,
                "removed_monetary_impact": 0.0,
                "flagged_monetary_impact": 0.0,
            },
            "source_breakdown": [],
        }

    frames: List[pd.DataFrame] = []
    for fname, df in file_entries:
        part = df.copy()
        if "_source_file" not in part.columns:
            part["_source_file"] = fname
        if "_source_row" not in part.columns:
            part["_source_row"] = np.arange(1, len(part) + 1, dtype=int)
        frames.append(part)

    combined = pd.concat(frames, ignore_index=True)
    meta_cols = {"_source_file", "_source_row", "_dup_status", "_dup_action", "_dup_key"}

    detected_id = id_column
    if not detected_id:
        for c in combined.columns:
            if c not in meta_cols and ("id" in set(tokenize_header(c)) or "ref" in set(tokenize_header(c))):
                detected_id = c
                break

    amount_cols = [c for c in combined.columns if c not in meta_cols and _is_likely_amount_col(c)]
    primary_amt_col = amount_cols[0] if amount_cols else None

    seen_signatures: Dict[str, Tuple[str, int]] = {}
    seen_ids: Dict[str, Tuple[str, int]] = {}

    n_rows = len(combined)
    is_dup = [False] * n_rows
    dup_scope = ["none"] * n_rows
    dup_action = ["kept"] * n_rows

    for idx in range(n_rows):
        row = combined.iloc[idx]
        src_file = str(row["_source_file"])
        sig = _row_signature(row, meta_cols)

        id_val = ""
        if detected_id and detected_id in combined.columns and pd.notna(row[detected_id]):
            id_val = str(row[detected_id]).strip().lower()

        matched_prior_file: Optional[str] = None
        has_shared_id = False

        if id_val and id_val not in {"", "nan", "none", "null"}:
            if id_val in seen_ids:
                matched_prior_file = seen_ids[id_val][0]
                has_shared_id = True
            else:
                seen_ids[id_val] = (src_file, idx)

        if matched_prior_file is None and sig in seen_signatures:
            matched_prior_file = seen_signatures[sig][0]
        elif sig not in seen_signatures:
            seen_signatures[sig] = (src_file, idx)

        if matched_prior_file is not None:
            is_dup[idx] = True
            scope = "cross_file" if matched_prior_file != src_file else "within_file"
            dup_scope[idx] = scope
            if scope == "cross_file" or has_shared_id or remove_within_file_dups:
                dup_action[idx] = "removed"
            else:
                dup_action[idx] = "flagged"

    combined["_is_duplicate"] = is_dup
    combined["_dup_scope"] = dup_scope
    combined["_dup_action"] = dup_action

    dup_mask = combined["_is_duplicate"]
    within_mask = dup_mask & (combined["_dup_scope"] == "within_file")
    cross_mask = dup_mask & (combined["_dup_scope"] == "cross_file")
    removed_mask = dup_mask & (combined["_dup_action"] == "removed")
    flagged_mask = dup_mask & (combined["_dup_action"] == "flagged")

    def _sum_col(mask: pd.Series) -> float:
        if not primary_amt_col or not mask.any():
            return 0.0
        vals = combined.loc[mask, primary_amt_col].map(parse_currency_value).dropna()
        return round(float(vals.sum()), 2)

    duplicates_df = combined.loc[dup_mask].copy()
    reconciled_df = combined.loc[~removed_mask].drop(columns=["_is_duplicate"]).copy().reset_index(drop=True)

    within_cnt = int(within_mask.sum())
    cross_cnt = int(cross_mask.sum())
    total_dup_cnt = int(dup_mask.sum())
    removed_cnt = int(removed_mask.sum())
    flagged_cnt = int(flagged_mask.sum())

    source_breakdown: List[Dict[str, Any]] = []
    for fname, grp in combined.groupby("_source_file", sort=False):
        g_dup = grp["_is_duplicate"]
        g_rem = g_dup & (grp["_dup_action"] == "removed")
        g_flg = g_dup & (grp["_dup_action"] == "flagged")
        source_breakdown.append({
            "file_name": str(fname),
            "input_rows": int(len(grp)),
            "duplicate_rows": int(g_dup.sum()),
            "removed_rows": int(g_rem.sum()),
            "flagged_rows": int(g_flg.sum()),
            "retained_rows": int((~g_rem).sum()),
        })

    return {
        "reconciled_df": reconciled_df,
        "duplicates_df": duplicates_df,
        "summary": {
            "total_input_rows": int(n_rows),
            "total_duplicate_rows": total_dup_cnt,
            "within_file_duplicates": within_cnt,
            "cross_file_duplicates": cross_cnt,
            "removed_count": removed_cnt,
            "flagged_only_count": flagged_cnt,
            "kept_rows": int(len(reconciled_df)),
            "removed_monetary_impact": _sum_col(removed_mask),
            "flagged_monetary_impact": _sum_col(flagged_mask),
            "id_column_used": detected_id,
            "remove_within_file_dups": bool(remove_within_file_dups),
        },
        "source_breakdown": source_breakdown,
    }