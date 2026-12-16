"""
main.py - FINCH FastAPI Backend Service
Accepts verified_stats on /api/ai-advisory and raw records on /api/kpis.
"""

from __future__ import annotations

from collections import defaultdict, deque
import hmac
import json
import logging
import os
import threading
import time
from typing import Dict

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from analysis import make_json_safe
from cfo_engine import (
    AdvisoryRequest,
    AdvisoryResponse,
    MAX_PAYLOAD_CHARS,
    compute_kpis_from_records,
    generate_advisory_from_verified_stats,
)

logger = logging.getLogger("finch.api")
logging.basicConfig(level=logging.INFO)

_IS_PROD = (os.getenv("ENV") or "").strip().lower() == "production"

app = FastAPI(
    title="FINCH CFO Advisory API",
    version="3.0.0",
    docs_url=None if _IS_PROD else "/docs",
    redoc_url=None if _IS_PROD else "/redoc",
    openapi_url=None if _IS_PROD else "/openapi.json",
)

_raw_origins = (os.getenv("ALLOWED_ORIGINS") or "").strip()
_allowed_origins = (
    [o.strip() for o in _raw_origins.split(",") if o.strip()]
    if _raw_origins
    else ["http://localhost:8501", "http://127.0.0.1:8501"]
)
_allow_wildcard = len(_allowed_origins) == 1 and _allowed_origins[0] == "*"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _allow_wildcard else _allowed_origins,
    allow_credentials=not _allow_wildcard,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "X-User-Id"],
)

_RATE_LOCK = threading.Lock()
_USER_HITS: Dict[str, deque] = defaultdict(deque)
_GLOBAL_HITS: deque = deque()
_DAILY_TOKENS: Dict[str, int] = defaultdict(int)


def require_api_key(x_api_key: str = Header(default="", alias="X-API-Key")) -> None:
    expected = (os.getenv("BACKEND_SECRET_KEY") or "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="BACKEND_SECRET_KEY is not configured on the server.")
    if not x_api_key or not hmac.compare_digest(
        x_api_key.strip().encode("utf-8"),
        expected.encode("utf-8"),
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key.")


def _enforce_rate_and_budget(user_key: str, estimated_tokens: int = 2000) -> None:
    per_hour = int(os.getenv("AI_RATE_PER_HOUR", "20"))
    daily_cap = int(os.getenv("AI_DAILY_CAP", "1000"))
    token_budget = int(os.getenv("COHERE_DAILY_TOKEN_BUDGET", "1500000"))
    day_key = time.strftime("%Y-%m-%d", time.gmtime())
    now = time.time()

    with _RATE_LOCK:
        uq = _USER_HITS[user_key]
        while uq and now - uq[0] > 3600:
            uq.popleft()
        while _GLOBAL_HITS and now - _GLOBAL_HITS[0] > 86400:
            _GLOBAL_HITS.popleft()

        if len(uq) >= per_hour:
            raise HTTPException(status_code=429, detail="Hourly AI request limit reached. Please wait a bit and try again.")
        if len(_GLOBAL_HITS) >= daily_cap:
            raise HTTPException(status_code=429, detail="Daily AI service capacity reached. Please try again tomorrow.")
        if _DAILY_TOKENS[day_key] + estimated_tokens > token_budget:
            raise HTTPException(status_code=503, detail="Daily AI token budget reached. Please try again tomorrow.")

        uq.append(now)
        _GLOBAL_HITS.append(now)
        _DAILY_TOKENS[day_key] += estimated_tokens


def _record_actual_tokens(actual_tokens: int, estimated_tokens: int = 2000) -> None:
    day_key = time.strftime("%Y-%m-%d", time.gmtime())
    with _RATE_LOCK:
        delta = int(actual_tokens) - int(estimated_tokens)
        _DAILY_TOKENS[day_key] = max(0, _DAILY_TOKENS[day_key] + delta)


@app.get("/health", dependencies=[Depends(require_api_key)])
async def health_check() -> Dict[str, str]:
    return {"status": "healthy", "service": "FINCH CFO Advisory API", "version": "3.0.0"}


@app.post("/api/kpis", dependencies=[Depends(require_api_key)])
async def kpis_endpoint(payload: Dict[str, object]) -> Dict[str, object]:
    raw_json = json.dumps(payload, default=str)
    if len(raw_json) > MAX_PAYLOAD_CHARS:
        raise HTTPException(status_code=413, detail="Payload exceeds maximum allowed size.")
    records = payload.get("records") if isinstance(payload.get("records"), list) else []
    currency = str(payload.get("currency") or "₦")
    cash_on_hand = payload.get("cash_on_hand")
    cash_val = float(cash_on_hand) if isinstance(cash_on_hand, (int, float)) else None
    return await run_in_threadpool(compute_kpis_from_records, records, currency, cash_val)


@app.post("/api/ai-advisory", response_model=AdvisoryResponse, dependencies=[Depends(require_api_key)])
async def ai_advisory_endpoint(
    payload: AdvisoryRequest,
    x_user_id: str = Header(default="anonymous", alias="X-User-Id"),
) -> AdvisoryResponse:
    safe_payload = make_json_safe(payload.model_dump())
    serialized = json.dumps(safe_payload, default=str)
    if len(serialized) > MAX_PAYLOAD_CHARS:
        raise HTTPException(status_code=413, detail="Request payload too large. Reduce dataset rows or categories.")

    if not safe_payload.get("verified_stats"):
        raise HTTPException(status_code=422, detail="verified_stats must be provided.")

    est_tokens = 6000 if safe_payload.get("deep_committee") else 2500
    _enforce_rate_and_budget((x_user_id or "anonymous").strip()[:64], estimated_tokens=est_tokens)

    try:
        result = await run_in_threadpool(
            generate_advisory_from_verified_stats,
            safe_payload["verified_stats"],
            safe_payload.get("saved_scenarios") or [],
            safe_payload.get("currency") or "₦",
            safe_payload.get("cash_on_hand"),
            bool(safe_payload.get("deep_committee", False)),
            str(safe_payload.get("context_note") or ""),
        )
        _record_actual_tokens(int(result.get("tokens_used") or 0), estimated_tokens=est_tokens)
        return AdvisoryResponse(**result)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Unhandled error in /api/ai-advisory: %s", exc)
        raise HTTPException(status_code=503, detail="AI CFO service is temporarily unavailable.")