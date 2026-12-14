"""
main.py - FINCH FastAPI Backend Service
Thin API transport layer delegating financial KPI math and Cohere advisory to cfo_engine.py.
"""
import hmac
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

_APP_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _APP_DIR.parent.parent
for _candidate in (str(_APP_DIR), str(_PROJECT_ROOT)):
    if _candidate not in sys.path:
        sys.path.insert(0, _candidate)

try:
    from backend.app.cfo_engine import (
        compute_python_financial_kpis,
        generate_cfo_advisory_payload,
    )
except ModuleNotFoundError:
    from cfo_engine import (
        compute_python_financial_kpis,
        generate_cfo_advisory_payload,
    )

app = FastAPI(title="FINCH CFO Advisory API", version="1.1.0")

_raw_origins = (os.getenv("ALLOWED_ORIGINS") or "").strip()
_allowed_origins = (
    [o.strip() for o in _raw_origins.split(",") if o.strip()]
    if _raw_origins
    else [
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ]
)
_allow_wildcard = len(_allowed_origins) == 1 and _allowed_origins[0] == "*"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _allow_wildcard else _allowed_origins,
    allow_credentials=not _allow_wildcard,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
)


class AdvisoryRequest(BaseModel):
    records: List[Dict[str, Any]] = Field(default_factory=list)
    currency: str = Field(default="₦", max_length=8)
    cash_on_hand: Optional[float] = Field(default=None)
    context_note: str = Field(default="", max_length=2000)


def _require_backend_key(x_api_key: Optional[str]) -> None:
    expected_key = (os.getenv("BACKEND_SECRET_KEY") or "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="BACKEND_SECRET_KEY is not configured on the server.",
        )
    if not x_api_key or not hmac.compare_digest(x_api_key.strip(), expected_key):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key.")


@app.get("/health")
def health_check() -> Dict[str, Any]:
    return {"status": "ok", "service": "finch-cfo-api"}


@app.post("/api/kpis")
def kpis_endpoint(
    payload: AdvisoryRequest,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> Dict[str, Any]:
    _require_backend_key(x_api_key)
    return compute_python_financial_kpis(
        records=payload.records,
        currency=payload.currency,
        cash_on_hand=payload.cash_on_hand,
    )


@app.post("/api/ai-advisory")
def ai_advisory_endpoint(
    payload: AdvisoryRequest,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> Dict[str, Any]:
    _require_backend_key(x_api_key)
    return generate_cfo_advisory_payload(
        records=payload.records,
        currency=payload.currency,
        cash_on_hand=payload.cash_on_hand,
        context_note=payload.context_note,
    )