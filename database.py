"""
database.py - FINCH PostgreSQL Connection Pool, Auth, Verification, Quota & Persistence
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

import bcrypt
import psycopg2
from psycopg2 import IntegrityError
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

logger = logging.getLogger("finch.database")

_POOL_LOCK = threading.Lock()
_POOL: Optional[ThreadedConnectionPool] = None
_MIGRATED = False

_LOGIN_FAILURES: Dict[str, List[float]] = {}
_RESET_REQUESTS: Dict[str, List[float]] = {}
_RESET_FAILED_ATTEMPTS: Dict[str, int] = {}

USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,24}$")


def get_config_value(key: str, default: Optional[str] = None) -> Optional[str]:
    """Reads configuration from environment variables first, then Streamlit secrets."""
    env_val = os.getenv(key)
    if env_val is not None and str(env_val).strip() != "":
        return str(env_val).strip()
    try:
        import streamlit as st
        if hasattr(st, "secrets") and key in st.secrets:
            sec_val = st.secrets[key]
            if sec_val is not None and str(sec_val).strip() != "":
                return str(sec_val).strip()
    except Exception:
        pass
    return default


def is_production_env() -> bool:
    return (get_config_value("ENV", "") or "").lower() == "production"


def _get_reset_pepper() -> str:
    pepper = get_config_value("RESET_TOKEN_PEPPER")
    if not pepper:
        raise RuntimeError("RESET_TOKEN_PEPPER must be configured in environment or secrets.")
    return pepper


def get_configured_admin_email() -> Optional[str]:
    admin = get_config_value("ADMIN_EMAIL") or get_config_value("FINCH_ADMIN_EMAIL")
    return admin.lower() if admin else None


def is_verified_admin(
    email: Optional[str],
    email_verified: bool = False,
    auth_provider: str = "local",
) -> bool:
    admin_email = get_configured_admin_email()
    if not admin_email or not email:
        return False
    if email.strip().lower() != admin_email:
        return False
    return bool(email_verified or auth_provider == "google")


def _build_dsn() -> str:
    dsn = get_config_value("DATABASE_URL") or get_config_value("NEON_DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is not configured.")
    if "sslmode=" not in dsn:
        sep = "&" if "?" in dsn else "?"
        dsn = f"{dsn}{sep}sslmode=require"
    return dsn


def get_pool() -> ThreadedConnectionPool:
    global _POOL
    if _POOL is not None:
        return _POOL
    with _POOL_LOCK:
        if _POOL is None:
            dsn = _build_dsn()
            _POOL = ThreadedConnectionPool(
                minconn=1,
                maxconn=10,
                dsn=dsn,
                connect_timeout=10,
            )
    return _POOL


@contextmanager
def db_connection() -> Iterator[Any]:
    pool = get_pool()
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        pool.putconn(conn)


def run_migrations(force: bool = False) -> None:
    global _MIGRATED
    if _MIGRATED and not force:
        return
    schema_path = Path(__file__).with_name("schema.sql")
    sql_text = schema_path.read_text(encoding="utf-8") if schema_path.exists() else ""
    with _POOL_LOCK:
        if _MIGRATED and not force:
            return
        with db_connection() as conn:
            with conn.cursor() as cur:
                if sql_text.strip():
                    cur.execute(sql_text)
        _MIGRATED = True


def init_db() -> None:
    run_migrations(force=False)


def _prehash_password(password: str) -> bytes:
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)


def hash_password(password: str) -> str:
    if len(password or "") < 10:
        raise ValueError("Password must be at least 10 characters long.")
    hashed = bcrypt.hashpw(_prehash_password(password), bcrypt.gensalt())
    return hashed.decode("utf-8")


def _verify_password_and_migrate(email: str, password: str, stored_hash: str) -> bool:
    if not stored_hash or not password:
        return False
    if stored_hash.startswith("$2"):
        try:
            return bcrypt.checkpw(_prehash_password(password), stored_hash.encode("utf-8"))
        except Exception:
            return False
    if hmac.compare_digest(password, stored_hash):
        new_hash = hash_password(password)
        with db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE tenants SET password_hash = %s WHERE LOWER(email) = LOWER(%s)",
                    (new_hash, email),
                )
        return True
    return False


def _is_locked_out(buckets: Dict[str, List[float]], key: str, max_attempts: int = 5, window_sec: float = 900.0) -> bool:
    now = time.time()
    recent = [t for t in buckets.get(key, []) if now - t <= window_sec]
    buckets[key] = recent
    return len(recent) >= max_attempts


def _record_failure(buckets: Dict[str, List[float]], key: str, window_sec: float = 900.0) -> None:
    now = time.time()
    recent = [t for t in buckets.get(key, []) if now - t <= window_sec]
    recent.append(now)
    buckets[key] = recent


def validate_username(username: str) -> Tuple[bool, str]:
    u = (username or "").strip().lower()
    if "@" in u or not USERNAME_PATTERN.match(u):
        return False, "Username must be 3-24 characters (lowercase letters, numbers, underscore; no '@')."
    return True, u


def create_user(
    email: str,
    username: str,
    password: str,
) -> Tuple[bool, str, Optional[str]]:
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False, "Please enter a valid email address.", None

    ok_u, norm_u = validate_username(username)
    if not ok_u:
        return False, norm_u, None

    if len(password or "") < 10:
        return False, "Password must be at least 10 characters long.", None

    pw_hash = hash_password(password)
    verify_code = f"{secrets.randbelow(900000) + 100000:06d}"
    pepper = _get_reset_pepper()
    code_hash = hmac.new(pepper.encode("utf-8"), f"verify:{clean_email}:{verify_code}".encode("utf-8"), hashlib.sha256).hexdigest()
    expires_at = datetime.fromtimestamp(time.time() + 1800, tz=timezone.utc)

    try:
        with db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tenants (email, username, password_hash, tier, email_verified, auth_provider)
                    VALUES (%s, %s, %s, 'free', FALSE, 'local')
                    """,
                    (clean_email, norm_u, pw_hash),
                )
                cur.execute(
                    """
                    INSERT INTO password_reset_tokens (email, code_hash, expires_at, used, attempts)
                    VALUES (%s, %s, %s, FALSE, 0)
                    """,
                    (clean_email, code_hash, expires_at),
                )
        dev_code = verify_code if not is_production_env() else None
        return True, "Account created. Enter the 6-digit verification code to verify your email.", dev_code
    except IntegrityError:
        return False, "An account with that email or username already exists.", None


def verify_signup_email_code(email: str, code: str) -> Tuple[bool, str]:
    clean_email = (email or "").strip().lower()
    clean_code = (code or "").strip()
    if _is_locked_out(_LOGIN_FAILURES, f"verify:{clean_email}"):
        return False, "Too many attempts. Please wait 15 minutes and try again."

    pepper = _get_reset_pepper()
    expected_hash = hmac.new(pepper.encode("utf-8"), f"verify:{clean_email}:{clean_code}".encode("utf-8"), hashlib.sha256).hexdigest()
    now_dt = datetime.now(timezone.utc)

    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, code_hash, expires_at, used
                FROM password_reset_tokens
                WHERE LOWER(email) = LOWER(%s) AND used = FALSE
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (clean_email,),
            )
            tok = cur.fetchone()
            if not tok or tok["expires_at"] < now_dt or not hmac.compare_digest(str(tok["code_hash"]), expected_hash):
                _record_failure(_LOGIN_FAILURES, f"verify:{clean_email}")
                return False, "Invalid or expired verification code."

            cur.execute("UPDATE password_reset_tokens SET used = TRUE WHERE id = %s", (tok["id"],))
            cur.execute("UPDATE tenants SET email_verified = TRUE WHERE LOWER(email) = LOWER(%s)", (clean_email,))
    return True, "Email verified successfully."


def verify_user(identifier: str, password: str, session_key: str = "default") -> Tuple[bool, Optional[Dict[str, Any]]]:
    ident = (identifier or "").strip().lower()
    acct_key = f"login:{ident}"
    sess_key = f"login_sess:{session_key}"
    if _is_locked_out(_LOGIN_FAILURES, acct_key) or _is_locked_out(_LOGIN_FAILURES, sess_key):
        return False, None

    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if "@" in ident:
                cur.execute("SELECT * FROM tenants WHERE LOWER(email) = %s LIMIT 1", (ident,))
            else:
                cur.execute("SELECT * FROM tenants WHERE LOWER(username) = %s LIMIT 1", (ident,))
            row = cur.fetchone()

    if not row or not _verify_password_and_migrate(row["email"], password or "", row.get("password_hash") or ""):
        _record_failure(_LOGIN_FAILURES, acct_key)
        _record_failure(_LOGIN_FAILURES, sess_key)
        return False, None

    _LOGIN_FAILURES.pop(acct_key, None)
    return True, dict(row)


def get_or_create_google_user(email: str, google_sub: str, name: str = "") -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    clean_email = (email or "").strip().lower()
    sub = (google_sub or "").strip()
    if not clean_email or not sub:
        return False, "Missing Google account identity.", None

    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM tenants WHERE google_sub = %s LIMIT 1", (sub,))
            by_sub = cur.fetchone()
            if by_sub:
                cur.execute(
                    "UPDATE tenants SET email_verified = TRUE, auth_provider = 'google' WHERE id = %s RETURNING *",
                    (by_sub["id"],),
                )
                return True, "Signed in with Google.", dict(cur.fetchone())

            cur.execute("SELECT * FROM tenants WHERE LOWER(email) = %s LIMIT 1", (clean_email,))
            by_email = cur.fetchone()
            if by_email:
                existing_sub = (by_email.get("google_sub") or "").strip()
                if existing_sub and existing_sub != sub:
                    return False, "Google account mismatch for this email address.", None
                cur.execute(
                    "UPDATE tenants SET google_sub = %s, email_verified = TRUE, auth_provider = 'google' WHERE id = %s RETURNING *",
                    (sub, by_email["id"]),
                )
                return True, "Linked Google sign-in.", dict(cur.fetchone())

            base_user = re.sub(r"[^a-z0-9_]", "_", clean_email.split("@")[0].lower())[:18] or "user"
            if len(base_user) < 3:
                base_user = f"{base_user}_g"
            candidate_user = f"{base_user}_{secrets.token_hex(2)}"[:24]
            try:
                cur.execute(
                    """
                    INSERT INTO tenants (email, username, password_hash, tier, email_verified, auth_provider, google_sub)
                    VALUES (%s, %s, NULL, 'free', TRUE, 'google', %s)
                    RETURNING *
                    """,
                    (clean_email, candidate_user, sub),
                )
                return True, "Created account with Google.", dict(cur.fetchone())
            except IntegrityError:
                cur.execute("SELECT * FROM tenants WHERE LOWER(email) = %s LIMIT 1", (clean_email,))
                existing = cur.fetchone()
                if existing and (not existing.get("google_sub") or existing.get("google_sub") == sub):
                    return True, "Signed in with Google.", dict(existing)
                return False, "Unable to complete Google sign-in due to account conflict.", None


def resolve_user_tier_from_db(email: str) -> str:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return "free"
    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT tier, email_verified, auth_provider FROM tenants WHERE LOWER(email) = %s LIMIT 1",
                (clean_email,),
            )
            row = cur.fetchone()
    if not row:
        return "free"
    if is_verified_admin(
        clean_email,
        email_verified=bool(row.get("email_verified")),
        auth_provider=str(row.get("auth_provider") or "local"),
    ):
        return "enterprise"
    t = str(row.get("tier") or "free").strip().lower()
    return t if t in {"free", "pro", "enterprise"} else "free"


def update_user_tier(email: str, new_tier: str) -> Tuple[bool, str]:
    clean_email = (email or "").strip().lower()
    tier = (new_tier or "").strip().lower()
    if tier not in {"free", "pro", "enterprise"}:
        return False, "Invalid tier."
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE tenants SET tier = %s WHERE LOWER(email) = %s", (tier, clean_email))
    return True, f"Tier updated to {tier}."


def request_password_reset_code(email: str, client_key: str = "default") -> Tuple[bool, str, Optional[str]]:
    clean_email = (email or "").strip().lower()
    generic_msg = "If an account exists for that email, a reset code has been sent."

    if _is_locked_out(_RESET_REQUESTS, f"acct:{clean_email}") or _is_locked_out(_RESET_REQUESTS, f"cli:{client_key}"):
        return True, "Too many reset requests. Please try again later.", None

    _record_failure(_RESET_REQUESTS, f"acct:{clean_email}")
    _record_failure(_RESET_REQUESTS, f"cli:{client_key}")

    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id FROM tenants WHERE LOWER(email) = %s LIMIT 1", (clean_email,))
            user = cur.fetchone()
            if not user:
                return True, generic_msg, None

            code = f"{secrets.randbelow(900000) + 100000:06d}"
            pepper = _get_reset_pepper()
            code_hash = hmac.new(
                pepper.encode("utf-8"),
                f"reset:{clean_email}:{code}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            expires_at = datetime.fromtimestamp(time.time() + 1800, tz=timezone.utc)
            prior_attempts = _RESET_FAILED_ATTEMPTS.get(clean_email, 0)

            cur.execute(
                """
                INSERT INTO password_reset_tokens (email, code_hash, expires_at, used, attempts)
                VALUES (%s, %s, %s, FALSE, %s)
                """,
                (clean_email, code_hash, expires_at, prior_attempts),
            )

    allow_preview = (get_config_value("ALLOW_RESET_CODE_PREVIEW", "false") or "false").lower() == "true"
    preview_code = code if (allow_preview and not is_production_env()) else None
    return True, generic_msg, preview_code


def reset_user_password(email: str, code: str, new_password: str) -> Tuple[bool, str]:
    clean_email = (email or "").strip().lower()
    clean_code = (code or "").strip()

    if _RESET_FAILED_ATTEMPTS.get(clean_email, 0) >= 5:
        return False, "Too many invalid reset attempts. Account reset is locked."

    if len(new_password or "") < 10:
        return False, "New password must be at least 10 characters long."

    pepper = _get_reset_pepper()
    expected_hash = hmac.new(
        pepper.encode("utf-8"),
        f"reset:{clean_email}:{clean_code}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    now_dt = datetime.now(timezone.utc)
    new_hash = hash_password(new_password)

    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, code_hash, expires_at, used, attempts
                FROM password_reset_tokens
                WHERE LOWER(email) = LOWER(%s) AND used = FALSE
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (clean_email,),
            )
            tok = cur.fetchone()
            if not tok or tok["expires_at"] < now_dt or not hmac.compare_digest(str(tok["code_hash"]), expected_hash):
                attempts = _RESET_FAILED_ATTEMPTS.get(clean_email, 0) + 1
                _RESET_FAILED_ATTEMPTS[clean_email] = attempts
                if tok:
                    cur.execute("UPDATE password_reset_tokens SET attempts = %s WHERE id = %s", (attempts, tok["id"]))
                return False, "Invalid or expired reset code."

            cur.execute("UPDATE password_reset_tokens SET used = TRUE WHERE id = %s", (tok["id"],))
            cur.execute("UPDATE tenants SET password_hash = %s WHERE LOWER(email) = LOWER(%s)", (new_hash, clean_email))
            _RESET_FAILED_ATTEMPTS.pop(clean_email, None)

    return True, "Password updated successfully."


def reserve_daily_quota(email: str, tier: str, free_limit: int = 5) -> Tuple[bool, str]:
    clean_email = (email or "").strip().lower()
    if (tier or "").lower() != "free":
        return True, "Unlimited tier."
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO tenant_usage (email, usage_date, count)
                VALUES (%s, %s, 1)
                ON CONFLICT (email, usage_date)
                DO UPDATE SET count = tenant_usage.count + 1
                WHERE tenant_usage.count < %s
                RETURNING count
                """,
                (clean_email, today_str, free_limit),
            )
            row = cur.fetchone()
    if not row:
        return False, f"Daily free limit ({free_limit}/day) reached."
    return True, f"Reserved usage ({row['count']}/{free_limit})."


def commit_daily_quota(email: str) -> None:
    return None


def refund_daily_quota(email: str, tier: str) -> None:
    clean_email = (email or "").strip().lower()
    if (tier or "").lower() != "free":
        return
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE tenant_usage
                SET count = GREATEST(0, count - 1)
                WHERE email = %s AND usage_date = %s
                """,
                (clean_email, today_str),
            )


def get_daily_usage_count(email: str) -> int:
    clean_email = (email or "").strip().lower()
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT count FROM tenant_usage WHERE LOWER(email) = LOWER(%s) AND usage_date = %s LIMIT 1",
                (clean_email, today_str),
            )
            row = cur.fetchone()
    return int(row["count"]) if row else 0


def log_tenant_activity(email: str, action: str, details: Optional[Dict[str, Any]] = None) -> None:
    clean_email = (email or "").strip().lower()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO tenant_activity (email, action, details) VALUES (%s, %s, %s)",
                (clean_email, action, json.dumps(details or {}, default=str)),
            )


def save_audit_history_db(email: str, file_name: str, summary_text: str, kpis: Dict[str, Any]) -> None:
    clean_email = (email or "").strip().lower()
    safe_summary = summary_text if (summary_text and summary_text.strip()) else "Summary not available."
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO tenant_audits (email, file_name, summary_text, kpis_json) VALUES (%s, %s, %s, %s)",
                (clean_email, file_name, safe_summary, json.dumps(kpis or {}, default=str)),
            )


def load_user_history_db(email: str, limit: int = 20) -> List[Dict[str, Any]]:
    clean_email = (email or "").strip().lower()
    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, file_name, summary_text, kpis_json, created_at
                FROM tenant_audits
                WHERE LOWER(email) = LOWER(%s)
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (clean_email, int(limit)),
            )
            rows = cur.fetchall()
    return [dict(r) for r in rows]


def save_scenario_db(email: str, scenario_name: str, scenario_data: Dict[str, Any]) -> None:
    clean_email = (email or "").strip().lower()
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO scenarios (email, scenario_name, scenario_json) VALUES (%s, %s, %s)",
                (clean_email, scenario_name, json.dumps(scenario_data or {}, default=str)),
            )


def load_scenarios_db(email: str, limit: int = 25) -> List[Dict[str, Any]]:
    clean_email = (email or "").strip().lower()
    with db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, scenario_name, scenario_json, created_at
                FROM scenarios
                WHERE LOWER(email) = LOWER(%s)
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (clean_email, int(limit)),
            )
            rows = cur.fetchall()
    return [dict(r) for r in rows]