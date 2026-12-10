"""
database.py - FINCH Neon PostgreSQL Data Access Layer
"""
import os
from datetime import date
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
        return plain_password == stored_value
    except Exception:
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


def init_db() -> bool:
    """Checks that DATABASE_URL is configured and Neon responds to a simple query."""
    conn = db_manager.get_connection()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok;")
                row = cur.fetchone()
                return bool(row and row.get("ok") == 1)
    except Exception as e:
        print(f"Neon health check failed: {e}")
        return False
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


def create_user(username: str, email: str, password: str, tier: str = "free") -> bool:
    conn = db_manager.get_connection()
    if not conn:
        return False
    try:
        hashed_pw = _hash_password(password)
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tenants (username, email, password_hash, tier)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (
                        username.strip().lower(),
                        email.strip().lower(),
                        hashed_pw,
                        tier.strip().lower(),
                    ),
                )
        return True
    except Exception as e:
        print(f"Create user error: {e}")
        return False
    finally:
        conn.close()


def verify_user(username_or_email: str, password: str) -> Optional[str]:
    conn = db_manager.get_connection()
    if not conn:
        return None
    try:
        lookup = username_or_email.strip().lower()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT username, password_hash
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (lookup, lookup),
                )
                row = cur.fetchone()
                if row and _verify_password(password, row.get("password_hash")):
                    return row.get("username")
        return None
    except Exception as e:
        print(f"Verify user error: {e}")
        return None
    finally:
        conn.close()


def reset_user_password(
    username_or_email: str,
    new_password: str,
    expected_tier: Optional[str] = None,
) -> Tuple[bool, str]:
    """
    Finds an existing tenant by username or email, verifies the selected tier
    when provided, hashes the new password with bcrypt, and updates password_hash in Neon.
    """
    lookup = (username_or_email or "").strip().lower()
    if not lookup or not new_password:
        return False, "Please provide both your username/email and a new password."

    conn = db_manager.get_connection()
    if not conn:
        return False, "Database connection unavailable. Please check DATABASE_URL."

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, username, email, tier
                    FROM tenants
                    WHERE LOWER(username) = %s OR LOWER(email) = %s
                    LIMIT 1;
                    """,
                    (lookup, lookup),
                )
                row = cur.fetchone()
                if not row:
                    return False, "No account found with that username or email."

                current_tier = (row.get("tier") or "free").strip().lower()
                if expected_tier and expected_tier.strip().lower() != current_tier:
                    return False, "Account details did not match an existing record."

                new_hash = _hash_password(new_password)
                cur.execute(
                    """
                    UPDATE tenants
                    SET password_hash = %s
                    WHERE id = %s;
                    """,
                    (new_hash, row["id"]),
                )

        user_email = row.get("email") or lookup
        log_tenant_activity(user_email, "Password reset completed")
        return True, "Password updated in database! You can now sign in with your new password."
    except Exception as e:
        print(f"Reset password error: {e}")
        return False, "Could not update password in the database due to an internal error."
    finally:
        conn.close()


def get_user_email(username_or_email: str) -> str:
    """Returns the actual email stored in the database for the account, or '' if not found."""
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
    """
    Checks if a free user has remaining daily uses (max 5/day).
    Pro, Enterprise, and Master Admins bypass this limit.
    """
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