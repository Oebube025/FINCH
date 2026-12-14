"""
database.py - FINCH Neon PostgreSQL Data Access, Google OAuth Sync & Password Reset Layer
"""
import hashlib
import hmac
import os
import re
import secrets
import smtplib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Optional, Tuple

import bcrypt
import psycopg2
from psycopg2.extras import RealDictCursor


def _get_database_url() -> str:
    val = os.getenv("DATABASE_URL")
    if val and str(val).strip():
        return str(val).strip()
    try:
        import streamlit as st
        if "DATABASE_URL" in st.secrets and str(st.secrets["DATABASE_URL"]).strip():
            return str(st.secrets["DATABASE_URL"]).strip()
    except Exception:
        pass
    return ""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _hash_password(plain_password: str) -> str:
    pw_bytes = plain_password.encode("utf-8")[:72]
    hashed = bcrypt.hashpw(pw_bytes, bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


def _verify_password(plain_password: str, stored_value: Optional[str]) -> bool:
    if not plain_password or not stored_value:
        return False
    pw_bytes = plain_password.encode("utf-8")[:72]
    try:
        if stored_value.startswith(("$2a$", "$2b$", "$2y$")):
            return bcrypt.checkpw(pw_bytes, stored_value.encode("utf-8"))
        return hmac.compare_digest(plain_password, stored_value)
    except Exception:
        return False


def _hash_reset_code(code: str) -> str:
    pepper = (os.getenv("RESET_TOKEN_PEPPER") or "finch-reset-code-pepper").strip()
    return hashlib.sha256(f"{pepper}:{code.strip()}".encode("utf-8")).hexdigest()


def _send_reset_email(recipient_email: str, code: str, ttl_minutes: int) -> bool:
    """
    Sends the 6-digit verification code via SMTP if SMTP_HOST and SMTP_FROM are configured.
    Returns True if sent, False if SMTP is unconfigured or delivery fails.
    """
    smtp_host = (os.getenv("SMTP_HOST") or "").strip()
    smtp_from = (os.getenv("SMTP_FROM") or "").strip()
    if not smtp_host or not smtp_from:
        return False

    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASSWORD") or "").strip()

    msg = EmailMessage()
    msg["Subject"] = "FINCH Password Reset Verification Code"
    msg["From"] = smtp_from
    msg["To"] = recipient_email
    msg.set_content(
        f"Hello,\n\n"
        f"Your FINCH password reset verification code is: {code}\n\n"
        f"This code expires in {ttl_minutes} minutes and can be used once.\n"
        f"If you did not request a password reset, you can ignore this message.\n"
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.starttls()
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"SMTP reset email error: {e}")
        return False


class DatabaseManager:
    def __init__(self):
        self._conn = None

    def get_connection(self):
        url = _get_database_url()
        if not url:
            return None
        try:
            return psycopg2.connect(url, cursor_factory=RealDictCursor)
        except Exception as e:
            print(f"Neon PostgreSQL connection error: {e}")
            return None


db_manager = DatabaseManager()


def _ensure_oauth_and_reset_columns(cur) -> None:
    cur.execute("ALTER TABLE tenants ALTER COLUMN password_hash DROP NOT NULL;")
    cur.execute(
        """
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS auth_provider TEXT NOT NULL DEFAULT 'local',
            ADD COLUMN IF NOT EXISTS google_sub TEXT;
        """
    )
    cur.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_tenants_google_sub
        ON tenants (google_sub);
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            email TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            used BOOLEAN NOT NULL DEFAULT FALSE,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    cur.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_tenant
        ON password_reset_tokens (tenant_id, used, id DESC);
        """
    )


def init_db() -> bool:
    """Checks that DATABASE_URL is configured, Neon responds, and OAuth/reset columns/tables exist."""
    conn = db_manager.get_connection()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok;")
                row = cur.fetchone()
                if not (row and row.get("ok") == 1):
                    return False
                _ensure_oauth_and_reset_columns(cur)
                return True
    except Exception as e:
        print(f"Neon health check failed: {e}")
        return False
    finally:
        conn.close()


def _make_unique_username(cur, base_name: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", (base_name or "finch_user").strip().lower()).strip("_")
    if not slug:
        slug = "finch_user"
    candidate = slug[:24]
    suffix = 1
    while True:
        cur.execute("SELECT 1 FROM tenants WHERE LOWER(username) = %s LIMIT 1;", (candidate,))
        if not cur.fetchone():
            return candidate
        suffix_str = f"_{suffix}"
        candidate = f"{slug[: max(1, 24 - len(suffix_str))]}{suffix_str}"
        suffix += 1


def find_tenant_account(identifier: str) -> Optional[dict]:
    """Looks up an existing account in `tenants` strictly by username or email (never by tier)."""
    lookup = (identifier or "").strip().lower()
    if not lookup:
        return None
    conn = db_manager.get_connection()
    if not conn:
        return None
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, username, email, tier, auth_provider
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (lookup, lookup),
                )
                row = cur.fetchone()
                return dict(row) if row else None
    except Exception as e:
        print(f"Find tenant error: {e}")
        return None
    finally:
        conn.close()


def create_user(username: str, email: str, password: str, tier: str = "free") -> Tuple[bool, str]:
    clean_user = (username or "").strip().lower()
    clean_email = (email or "").strip().lower()
    clean_tier = (tier or "free").strip().lower()
    if clean_tier not in ("free", "pro", "enterprise"):
        clean_tier = "free"

    if not clean_user or not clean_email or not password:
        return False, "Username, business email, and password are all required."
    if "@" not in clean_email:
        return False, "Please enter a valid email address."
    if len(password) < 6:
        return False, "Password must be at least 6 characters long."

    conn = db_manager.get_connection()
    if not conn:
        return False, "Database connection is unavailable."
    try:
        with conn:
            with conn.cursor() as cur:
                _ensure_oauth_and_reset_columns(cur)
                cur.execute(
                    """
                    SELECT username, email
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (clean_user, clean_email),
                )
                existing = cur.fetchone()
                if existing:
                    if (existing.get("email") or "").lower() == clean_email:
                        return False, "An account with that email address already exists."
                    return False, "That username is already taken."

                hashed_pw = _hash_password(password)
                cur.execute(
                    """
                    INSERT INTO tenants (username, email, password_hash, tier, auth_provider)
                    VALUES (%s, %s, %s, %s, 'local');
                    """,
                    (clean_user, clean_email, hashed_pw, clean_tier),
                )
        return True, "Account created! You can now sign in."
    except Exception as e:
        print(f"Create user error: {e}")
        return False, f"Registration failed: {e}"
    finally:
        conn.close()


def verify_user(username_or_email: str, password: str) -> Optional[str]:
    """Authenticates strictly by username/email + password without requiring a tier selection."""
    conn = db_manager.get_connection()
    if not conn:
        return None
    try:
        lookup = (username_or_email or "").strip().lower()
        if not lookup or not password:
            return None
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, username, password_hash
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (lookup, lookup),
                )
                row = cur.fetchone()
                if not row:
                    return None
                stored_hash = row.get("password_hash") or ""
                if not _verify_password(password, stored_hash):
                    return None

                if not stored_hash.startswith(("$2a$", "$2b$", "$2y$")):
                    cur.execute(
                        "UPDATE tenants SET password_hash = %s WHERE id = %s;",
                        (_hash_password(password), row["id"]),
                    )
                return row.get("username")
    except Exception as e:
        print(f"Verify user error: {e}")
        return None
    finally:
        conn.close()


def get_or_create_google_user(
    email: str,
    full_name: str = "",
    google_sub: str = "",
    admin_email: str = "",
) -> Tuple[bool, str, str]:
    """
    Finds an existing tenant by email or creates a new Google-backed tenant in Neon.
    Returns: (ok, username, canonical_email)
    """
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False, "", ""

    conn = db_manager.get_connection()
    if not conn:
        return False, "", ""

    is_admin = bool(admin_email) and clean_email == admin_email.strip().lower()
    default_tier = "enterprise" if is_admin else "free"

    try:
        with conn:
            with conn.cursor() as cur:
                _ensure_oauth_and_reset_columns(cur)
                cur.execute(
                    """
                    SELECT id, username, email, google_sub
                    FROM tenants
                    WHERE LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (clean_email,),
                )
                existing = cur.fetchone()
                if existing:
                    if google_sub and not existing.get("google_sub"):
                        cur.execute(
                            "UPDATE tenants SET google_sub = %s WHERE id = %s;",
                            (google_sub, existing["id"]),
                        )
                    return True, str(existing["username"]), str(existing["email"]).strip().lower()

                preferred_base = (
                    (full_name or "").strip().split()[0]
                    if (full_name or "").strip()
                    else clean_email.split("@")[0]
                )
                username = _make_unique_username(cur, preferred_base)
                cur.execute(
                    """
                    INSERT INTO tenants (username, email, password_hash, tier, auth_provider, google_sub)
                    VALUES (%s, %s, NULL, %s, 'google', %s);
                    """,
                    (username, clean_email, default_tier, google_sub or None),
                )
        return True, username, clean_email
    except Exception as e:
        print(f"Google tenant sync error: {e}")
        return False, "", ""
    finally:
        conn.close()


def request_password_reset_code(
    username_or_email: str,
    ttl_minutes: int = 15,
) -> Tuple[bool, str, Optional[str]]:
    """
    Step 1 of Forgot Password:
      - Checks if an account exists for `username_or_email` (ignores tier).
      - Reports clearly if no FINCH account exists for that identifier.
      - Creates a 6-digit single-use verification code hashed with SHA-256 + pepper
        and stored with expiry in `password_reset_tokens`.
    Returns: (ok, message, fallback_code_if_smtp_not_configured)
    """
    clean_lookup = (username_or_email or "").strip()
    if not clean_lookup:
        return False, "Please enter your registered username or business email.", None

    conn = db_manager.get_connection()
    if not conn:
        return False, "Database connection unavailable. Please check DATABASE_URL.", None

    try:
        with conn:
            with conn.cursor() as cur:
                _ensure_oauth_and_reset_columns(cur)
                cur.execute(
                    """
                    SELECT id, username, email, tier
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (clean_lookup.lower(), clean_lookup.lower()),
                )
                tenant = cur.fetchone()
                if not tenant:
                    return (
                        False,
                        f"No FINCH account exists for '{clean_lookup}'. Check for typos or create an account.",
                        None,
                    )

                tenant_id = tenant["id"]
                recipient_email = (tenant.get("email") or "").strip()
                code = f"{secrets.randbelow(900000) + 100000}"
                token_hash = _hash_reset_code(code)
                expires_at = _utcnow() + timedelta(minutes=max(1, int(ttl_minutes)))

                cur.execute(
                    "UPDATE password_reset_tokens SET used = TRUE WHERE tenant_id = %s AND used = FALSE;",
                    (tenant_id,),
                )
                cur.execute(
                    """
                    INSERT INTO password_reset_tokens (tenant_id, email, token_hash, expires_at, used, failed_attempts)
                    VALUES (%s, %s, %s, %s, FALSE, 0);
                    """,
                    (tenant_id, recipient_email, token_hash, expires_at),
                )

        sent = _send_reset_email(recipient_email, code, ttl_minutes)
        if sent:
            return (
                True,
                f"Account found ({recipient_email}). A 6-digit verification code was sent and expires in {ttl_minutes} minutes.",
                None,
            )
        return (
            True,
            f"Account found ({recipient_email}). Enter the 6-digit verification code below within {ttl_minutes} minutes.",
            code,
        )
    except Exception as e:
        print(f"Request reset code error: {e}")
        return False, "Could not generate a verification code due to a database error.", None
    finally:
        conn.close()


def reset_user_password(
    username_or_email: str,
    verification_code: str,
    new_password: str,
    max_attempts: int = 5,
) -> Tuple[bool, str]:
    """
    Step 2 of Forgot Password:
      - Verifies account existence by username or email (no tier check).
      - Validates the 6-digit verification code (expiry, single-use, attempt limit).
      - Updates `tenants.password_hash` with a fresh bcrypt hash without changing `tier`.
    """
    clean_lookup = (username_or_email or "").strip()
    clean_code = (verification_code or "").strip()

    if not clean_lookup or not clean_code or not new_password:
        return False, "Please provide your username/email, the 6-digit verification code, and a new password."
    if len(new_password) < 6:
        return False, "Your new password must be at least 6 characters long."

    conn = db_manager.get_connection()
    if not conn:
        return False, "Database connection unavailable. Please check DATABASE_URL."

    try:
        with conn:
            with conn.cursor() as cur:
                _ensure_oauth_and_reset_columns(cur)
                cur.execute(
                    """
                    SELECT id, username, email, tier
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (clean_lookup.lower(), clean_lookup.lower()),
                )
                tenant = cur.fetchone()
                if not tenant:
                    return (
                        False,
                        f"No FINCH account exists for '{clean_lookup}'. Please verify your username or email.",
                    )

                tenant_id = tenant["id"]
                cur.execute(
                    """
                    SELECT id, token_hash, expires_at, used, failed_attempts
                    FROM password_reset_tokens
                    WHERE tenant_id = %s AND used = FALSE
                    ORDER BY id DESC
                    LIMIT 1;
                    """,
                    (tenant_id,),
                )
                token_row = cur.fetchone()
                if not token_row:
                    return (
                        False,
                        "No active verification code found. Click 'Send 6-Digit Verification Code' first.",
                    )

                token_id = token_row["id"]
                attempts = int(token_row.get("failed_attempts") or 0)
                if attempts >= max_attempts:
                    cur.execute("UPDATE password_reset_tokens SET used = TRUE WHERE id = %s;", (token_id,))
                    return False, "Too many incorrect code attempts. Request a new verification code."

                expires_at = token_row["expires_at"]
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)

                if _utcnow() >= expires_at:
                    cur.execute("UPDATE password_reset_tokens SET used = TRUE WHERE id = %s;", (token_id,))
                    return False, "This verification code has expired. Request a new verification code."

                submitted_hash = _hash_reset_code(clean_code)
                if not hmac.compare_digest(token_row["token_hash"], submitted_hash):
                    new_attempts = attempts + 1
                    locked = new_attempts >= max_attempts
                    cur.execute(
                        """
                        UPDATE password_reset_tokens
                        SET failed_attempts = %s, used = %s
                        WHERE id = %s;
                        """,
                        (new_attempts, locked, token_id),
                    )
                    remaining = max(0, max_attempts - new_attempts)
                    if remaining == 0:
                        return False, "Invalid verification code. Maximum attempts reached—request a new code."
                    return False, f"Invalid verification code. {remaining} attempt(s) remaining."

                new_hash = _hash_password(new_password)
                cur.execute(
                    "UPDATE tenants SET password_hash = %s WHERE id = %s;",
                    (new_hash, tenant_id),
                )
                cur.execute(
                    "UPDATE password_reset_tokens SET used = TRUE WHERE id = %s;",
                    (token_id,),
                )
                cur.execute(
                    "INSERT INTO tenant_activity (email, activity) VALUES (%s, %s);",
                    ((tenant.get("email") or clean_lookup).strip().lower(), "Password reset completed"),
                )

        return True, "Password updated in database! Your account tier is unchanged—sign in with your new password."
    except Exception as e:
        print(f"Reset password error: {e}")
        return False, "Could not update password in the database due to an internal error."
    finally:
        conn.close()


def save_scenario_db(user: str, scenario_name: str, data_key: str, res: dict) -> bool:
    conn = db_manager.get_connection()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO scenarios (user_id, scenario_name, data_key, revenue, costs, net_profit, profit_margin)
                    VALUES (%s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        user,
                        scenario_name,
                        data_key,
                        res.get("revenue"),
                        res.get("costs"),
                        res.get("net_profit"),
                        res.get("profit_margin"),
                    ),
                )
        return True
    except Exception as e:
        print(f"Failed to save scenario: {e}")
        return False
    finally:
        conn.close()


def load_scenarios_db(user: str, data_key: str) -> list:
    conn = db_manager.get_connection()
    if not conn:
        return []
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM scenarios WHERE user_id = %s AND data_key = %s ORDER BY id DESC;",
                    (user, data_key),
                )
                return [dict(row) for row in cur.fetchall()]
    except Exception as e:
        print(f"Failed to load scenarios: {e}")
        return []
    finally:
        conn.close()


def delete_scenarios_db(user: str, data_key: str):
    conn = db_manager.get_connection()
    if not conn:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM scenarios WHERE user_id = %s AND data_key = %s;",
                    (user, data_key),
                )
    except Exception as e:
        print(f"Failed to delete scenarios: {e}")
    finally:
        conn.close()


def log_tenant_activity(email: str, activity: str, increment_upload: bool = False):
    conn = db_manager.get_connection()
    if not conn:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO tenant_activity (email, activity) VALUES (%s, %s);",
                    (email.strip().lower(), activity),
                )
    except Exception as e:
        print(f"Failed to log activity: {e}")
    finally:
        conn.close()


def get_user_email(username_or_email: str) -> str:
    lookup = (username_or_email or "").strip().lower()
    if not lookup:
        return ""
    conn = db_manager.get_connection()
    if not conn:
        return ""
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT email
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (lookup, lookup),
                )
                row = cur.fetchone()
                if row and row.get("email"):
                    return str(row["email"]).strip()
    except Exception as e:
        print(f"Get user email error: {e}")
    finally:
        conn.close()
    return ""


def get_user_tier(email: str) -> str:
    if not email:
        return "free"
    conn = db_manager.get_connection()
    if not conn:
        return "free"
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT tier FROM tenants WHERE LOWER(email) = %s LIMIT 1;",
                    (email.strip().lower(),),
                )
                row = cur.fetchone()
                if row and row.get("tier"):
                    return str(row["tier"]).strip().lower()
    except Exception:
        pass
    finally:
        conn.close()
    return "free"


def update_user_tier(email: str, new_tier: str):
    if not email:
        return
    conn = db_manager.get_connection()
    if not conn:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE tenants SET tier = %s WHERE LOWER(email) = %s;",
                    (new_tier.strip().lower(), email.strip().lower()),
                )
    except Exception as e:
        print(f"Failed to update tier: {e}")
    finally:
        conn.close()


def check_and_increment_daily_usage(email: str, tier: str) -> bool:
    if not email:
        return False

    if (tier or "").lower() in ["pro", "enterprise", "admin"]:
        return True

    conn = db_manager.get_connection()
    if not conn:
        return True

    clean_email = email.strip().lower()
    today_str = date.today().isoformat()

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT uses_count
                    FROM tenant_usage
                    WHERE LOWER(email) = %s AND usage_date = %s;
                    """,
                    (clean_email, today_str),
                )
                row = cur.fetchone()

                if row:
                    current_count = row.get("uses_count", 0)
                    if current_count >= 5:
                        return False
                    cur.execute(
                        """
                        UPDATE tenant_usage
                        SET uses_count = %s
                        WHERE LOWER(email) = %s AND usage_date = %s;
                        """,
                        (current_count + 1, clean_email, today_str),
                    )
                    return True
                else:
                    cur.execute(
                        """
                        INSERT INTO tenant_usage (email, usage_date, uses_count)
                        VALUES (%s, %s, 1);
                        """,
                        (clean_email, today_str),
                    )
                    return True
    except Exception as e:
        print(f"Usage check error: {e}")
        return True
    finally:
        conn.close()


def save_audit_history_db(email: str, report_type: str, file_name: str, totals: dict, advisory: str):
    conn = db_manager.get_connection()
    if not conn:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tenant_audits (email, file_name, total_revenue, net_profit, profit_margin, advisory)
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (
                        email.strip().lower(),
                        file_name,
                        float(totals.get("total_revenue", 0.0) or 0.0),
                        float(totals.get("net_profit", 0.0) or 0.0),
                        float(totals.get("profit_margin", 0.0) or 0.0),
                        advisory,
                    ),
                )
    except Exception as e:
        print(f"Failed to save audit history: {e}")
    finally:
        conn.close()


def load_user_history_db(email: str) -> list:
    if not email:
        return []
    conn = db_manager.get_connection()
    if not conn:
        return []
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT *
                    FROM tenant_audits
                    WHERE LOWER(email) = %s
                    ORDER BY timestamp DESC
                    LIMIT 20;
                    """,
                    (email.strip().lower(),),
                )
                return [dict(row) for row in cur.fetchall()]
    except Exception as e:
        print(f"Failed to load user history: {e}")
        return []
    finally:
        conn.close()