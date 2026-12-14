"""
App1.py - FINCH Streamlit Frontend
Google OAuth Sign-In & Account Creation + Neon PostgreSQL Persistence +
Tier-Agnostic 6-Digit Password Reset + Tier & Daily Usage Enforcement +
Admin Controls + Multi-File Reconciliation + CFO Audit Brief +
What-If Simulator + Saved Scenarios + Audit History + Feedback + 12-Slide PPTX Deck
"""

import hashlib
import json
import os
import secrets
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd
import streamlit as st

import database as db
from analysis import clean_data, detect_outliers, extract_kpis, generate_health_score
from charts_builder import (
    make_live_category_figure,
    make_live_overview_figure,
    make_live_trend_figure,
    make_live_what_if_figure,
)
from deck_builder import create_executive_deck
from reconciler import reconcile_files
from simulator import run_simulation

try:
    from finch_intro import show_finch_intro as _external_finch_intro
except Exception:
    _external_finch_intro = None

DEFAULT_REDIRECT_URI = "https://finch-ai-data-analyze.streamlit.app"
DEFAULT_ADMIN_EMAIL = "oebube025@gmail.com"
MASTER_ADMIN_EMAILS = {"oebube025@gmail.com", "oebube@finch.local"}
MASTER_ADMIN_USERNAMES = {"oebube"}

FREE_DAILY_LIMIT = 5
PAYMENT_GATEWAY_ENABLED = False

PLAN_CATALOG: Dict[str, Dict[str, Any]] = {
    "free": {
        "label": "Free",
        "price_ngn": "₦0",
        "cadence": "forever",
        "daily_limit": "5 runs/day",
        "summary": "Core multi-file reconciliation, KPIs, live charts, and up to 5 daily audit runs.",
    },
    "pro": {
        "label": "Pro",
        "price_ngn": "₦14,999",
        "cadence": "/mo",
        "daily_limit": "Unlimited runs",
        "summary": "Unlimited CFO audit runs, saved scenarios, and full 12-slide executive deck exports.",
    },
    "enterprise": {
        "label": "Enterprise",
        "price_ngn": "₦99,000",
        "cadence": "/mo",
        "daily_limit": "Unlimited + Deep Committee",
        "summary": "Multi-tenant governance, deep CFO committee mode, priority exports, and admin controls.",
    },
}

FINCH_NAVY = "#0A1B32"
FINCH_CANVAS = "#0B0F19"
FINCH_SURFACE = "#111827"
FINCH_TEAL = "#0CA69F"
FINCH_GOLD = "#ECA953"
FINCH_WHITE = "#EBFFFF"


# ---------------------------------------------------------------------------
# Configuration, Admin & Neon Database Helpers
# ---------------------------------------------------------------------------
def _get_secret_or_env(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            val = st.secrets[key]
            if isinstance(val, str) and val.strip():
                return val.strip()
    except Exception:
        pass
    env_val = os.getenv(key, "")
    return env_val.strip() if env_val else default


def _google_oauth_config() -> Dict[str, str]:
    configured_admin = _get_secret_or_env("ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL).strip().lower()
    return {
        "client_id": _get_secret_or_env("GOOGLE_CLIENT_ID", ""),
        "client_secret": _get_secret_or_env("GOOGLE_CLIENT_SECRET", ""),
        "redirect_uri": _get_secret_or_env("GOOGLE_REDIRECT_URI", DEFAULT_REDIRECT_URI),
        "admin_email": configured_admin or DEFAULT_ADMIN_EMAIL,
    }


def is_admin_account(email: str, username: str = "", admin_email: str = "") -> bool:
    clean_email = (email or "").strip().lower()
    clean_user = (username or "").strip().lower()
    clean_admin = (admin_email or "").strip().lower()
    admin_set = set(MASTER_ADMIN_EMAILS)
    if clean_admin:
        admin_set.add(clean_admin)
    return (clean_email in admin_set) or (clean_user in MASTER_ADMIN_USERNAMES)


def _sync_google_user_to_neon(
    email: str,
    full_name: str = "",
    google_sub: str = "",
    admin_email: str = "",
) -> Tuple[bool, str, str]:
    """
    Calls get_or_create_google_user in database.py and returns (ok, username, canonical_email).
    """
    fn = getattr(db, "get_or_create_google_user", None)
    if not callable(fn):
        return False, "", ""
    try:
        result = fn(email, full_name, google_sub, admin_email)
        if isinstance(result, tuple) and len(result) >= 3:
            return bool(result[0]), str(result[1] or ""), str(result[2] or "").strip().lower()
    except TypeError:
        try:
            result = fn(email, full_name, google_sub)
            if isinstance(result, tuple) and len(result) >= 3:
                return bool(result[0]), str(result[1] or ""), str(result[2] or "").strip().lower()
        except Exception as exc:
            st.error(f"Google account sync failed: {exc}")
            return False, "", ""
    except Exception as exc:
        st.error(f"Google account sync failed: {exc}")
        return False, "", ""
    return False, "", ""


def _resolve_user_tier(email: str, username: str = "", admin_email: str = "") -> str:
    clean_email = (email or "").strip().lower()
    if is_admin_account(clean_email, username, admin_email):
        if clean_email and not clean_email.endswith("@finch.local") and hasattr(db, "update_user_tier"):
            try:
                db_tier = (db.get_user_tier(clean_email) or "").strip().lower() if hasattr(db, "get_user_tier") else ""
                if db_tier != "enterprise":
                    db.update_user_tier(clean_email, "enterprise")
            except Exception:
                pass
        return "enterprise"

    db_tier = "free"
    if clean_email and hasattr(db, "get_user_tier"):
        try:
            fetched = db.get_user_tier(clean_email)
            if isinstance(fetched, str) and fetched.strip():
                db_tier = fetched.strip().lower()
        except Exception:
            db_tier = "free"

    if not PAYMENT_GATEWAY_ENABLED and db_tier != "free":
        if clean_email and hasattr(db, "update_user_tier"):
            try:
                db.update_user_tier(clean_email, "free")
            except Exception:
                pass
        return "free"

    return db_tier if db_tier in PLAN_CATALOG else "free"


def _log_activity(email: str, activity_text: str) -> None:
    if not email or not hasattr(db, "log_tenant_activity"):
        return
    try:
        db.log_tenant_activity(email, activity_text)
    except Exception:
        pass


def _save_feedback(email: str, username: str, rating: int, comment: str) -> Tuple[bool, str]:
    fn = getattr(db, "save_feedback_db", None)
    if callable(fn):
        try:
            res = fn(email=email, username=username, rating=rating, comment=comment)
            if isinstance(res, tuple) and len(res) >= 2:
                return bool(res[0]), str(res[1])
            return True, "Feedback saved to Neon."
        except TypeError:
            try:
                res = fn(email, comment, rating)
                if isinstance(res, tuple) and len(res) >= 2:
                    return bool(res[0]), str(res[1])
                return True, "Feedback saved to Neon."
            except Exception as exc:
                return False, f"Could not save feedback: {exc}"
        except Exception as exc:
            return False, f"Could not save feedback: {exc}"
    _log_activity(email, f"Feedback ({rating}/5): {comment}")
    return True, "Feedback recorded to your tenant activity log."


def _build_sample_dataframe() -> pd.DataFrame:
    rows = [
        {"Date": "2026-01-10", "Category": "Advisory Retainers", "Revenue": 185000.0, "Costs": 62000.0, "Channel": "Direct"},
        {"Date": "2026-01-22", "Category": "Audit & Assurance", "Revenue": 140000.0, "Costs": 54000.0, "Channel": "Referral"},
        {"Date": "2026-02-08", "Category": "Advisory Retainers", "Revenue": 210000.0, "Costs": 68000.0, "Channel": "Direct"},
        {"Date": "2026-02-19", "Category": "Workshops & Training", "Revenue": 95000.0, "Costs": 31000.0, "Channel": "Partner"},
        {"Date": "2026-03-05", "Category": "Audit & Assurance", "Revenue": 165000.0, "Costs": 59000.0, "Channel": "Direct"},
        {"Date": "2026-03-24", "Category": "Workshops & Training", "Revenue": 120000.0, "Costs": 39000.0, "Channel": "Referral"},
    ]
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# FINCH Theme, Intro & Google OAuth Banners
# ---------------------------------------------------------------------------
def apply_finch_theme() -> None:
    st.markdown(
        f"""
        <style>
        .stApp {{
            background-color: {FINCH_NAVY};
            color: {FINCH_WHITE};
        }}
        [data-testid="stSidebar"] {{
            background-color: {FINCH_SURFACE};
            border-right: 1px solid rgba(12, 166, 159, 0.25);
        }}
        .finch-hero {{
            background: linear-gradient(135deg, #0F2544 0%, {FINCH_SURFACE} 100%);
            border: 1px solid rgba(12, 166, 159, 0.38);
            border-radius: 16px;
            padding: 18px 22px;
            margin-bottom: 16px;
            box-shadow: 0 10px 24px rgba(0, 0, 0, 0.28);
        }}
        .finch-badge {{
            display: inline-block;
            background: rgba(236, 169, 83, 0.16);
            color: {FINCH_GOLD};
            border: 1px solid rgba(236, 169, 83, 0.45);
            border-radius: 999px;
            padding: 3px 10px;
            font-size: 0.78rem;
            font-weight: 700;
            margin-bottom: 8px;
        }}
        .finch-title {{
            color: {FINCH_WHITE};
            font-size: 1.75rem;
            font-weight: 800;
            margin: 0 0 4px 0;
        }}
        .finch-subtitle {{
            color: #CBD5E1;
            font-size: 0.94rem;
            margin: 0;
        }}
        .finch-oauth-banner {{
            background: {FINCH_SURFACE};
            border: 1px solid rgba(12, 166, 159, 0.5);
            border-left: 4px solid {FINCH_TEAL};
            border-radius: 14px;
            padding: 15px 18px;
            margin: 8px 0 14px 0;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.24);
        }}
        .finch-oauth-banner.signup {{
            border-left-color: {FINCH_GOLD};
            border-color: rgba(236, 169, 83, 0.48);
        }}
        .finch-oauth-title {{
            color: {FINCH_WHITE};
            font-weight: 700;
            font-size: 1.02rem;
            margin-bottom: 4px;
        }}
        .finch-oauth-sub {{
            color: #CBD5E1;
            font-size: 0.88rem;
            margin-bottom: 11px;
        }}
        .finch-oauth-btn {{
            display: inline-block;
            background: {FINCH_TEAL};
            color: {FINCH_NAVY} !important;
            font-weight: 700;
            font-size: 0.9rem;
            padding: 8px 16px;
            border-radius: 9px;
            text-decoration: none !important;
        }}
        .finch-oauth-btn.signup-btn {{
            background: {FINCH_GOLD};
            color: {FINCH_NAVY} !important;
        }}
        .finch-kpi-card {{
            background: {FINCH_SURFACE};
            border: 1px solid rgba(12, 166, 159, 0.3);
            border-radius: 14px;
            padding: 14px 16px;
            margin-bottom: 10px;
        }}
        .finch-kpi-label {{
            color: #9FB3C8;
            font-size: 0.8rem;
            font-weight: 600;
            text-transform: uppercase;
        }}
        .finch-kpi-val {{
            color: {FINCH_WHITE};
            font-size: 1.35rem;
            font-weight: 800;
            margin-top: 2px;
        }}
        .finch-section-card {{
            background: {FINCH_SURFACE};
            border: 1px solid rgba(235, 255, 255, 0.08);
            border-radius: 14px;
            padding: 16px 18px;
            margin-bottom: 12px;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_finch_intro_safe(mode: str = "splash") -> None:
    if callable(_external_finch_intro):
        try:
            _external_finch_intro(mode=mode, height=180 if mode == "banner" else 240, bg=FINCH_NAVY)
        except Exception:
            pass


def _ensure_oauth_state() -> str:
    if "google_oauth_state" not in st.session_state or not st.session_state["google_oauth_state"]:
        st.session_state["google_oauth_state"] = secrets.token_urlsafe(24)
    return st.session_state["google_oauth_state"]


def build_google_auth_url(state: str, mode: str = "signin") -> str:
    cfg = _google_oauth_config()
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
    }
    if mode == "signup":
        params["prompt"] = "select_account"
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"


def render_google_auth_banner(mode: str = "signin") -> None:
    """
    Renders either the 'Sign in with Google account' banner (mode='signin')
    or the 'Create account with Google' banner (mode='signup').
    """
    cfg = _google_oauth_config()
    is_signup = mode == "signup"

    if is_signup:
        title = "Create account with Google"
        subtitle = (
            "Create your FINCH account in one click and sync your profile, tier, and audit history to Neon."
        )
        button_label = "Create account with Google"
        banner_class = "finch-oauth-banner signup"
        btn_class = "finch-oauth-btn signup-btn"
    else:
        title = "Sign in with Google account"
        subtitle = (
            "Sign in with your Google account to pick up right where you left off in Neon."
        )
        button_label = "Sign in with Google"
        banner_class = "finch-oauth-banner"
        btn_class = "finch-oauth-btn"

    if not cfg["client_id"]:
        st.markdown(
            f"""
            <div class="{banner_class}">
                <div class="finch-oauth-title">{title}</div>
                <div class="finch-oauth-sub">{subtitle}</div>
                <span style="color:{FINCH_GOLD};font-size:0.84rem;font-weight:600;">
                    Set GOOGLE_CLIENT_ID in Streamlit secrets to enable Google OAuth.
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    state = _ensure_oauth_state()
    auth_url = build_google_auth_url(state=state, mode=mode)

    st.markdown(
        f"""
        <div class="{banner_class}">
            <div class="finch-oauth-title">{title}</div>
            <div class="finch-oauth-sub">{subtitle}</div>
            <a href="{auth_url}" target="_self" class="{btn_class}">{button_label}</a>
        </div>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Google OAuth Callback & Session Management
# ---------------------------------------------------------------------------
def _post_form_json(url: str, payload: Dict[str, str]) -> Optional[Dict[str, Any]]:
    encoded = urlencode(payload).encode("utf-8")
    req = Request(
        url,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_bearer_json(url: str, access_token: str) -> Optional[Dict[str, Any]]:
    req = Request(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    with urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _clear_oauth_query_params() -> None:
    for param_key in ("code", "state", "scope", "authuser", "prompt", "error", "error_description"):
        if param_key in st.query_params:
            try:
                del st.query_params[param_key]
            except Exception:
                pass


def _establish_authenticated_session(
    username: str,
    email: str,
    auth_provider: str,
    admin_email: str,
) -> None:
    clean_email = (email or "").strip().lower()
    clean_user = (username or "").strip() or (clean_email.split("@")[0] if clean_email else "finch_user")
    tier = _resolve_user_tier(clean_email, clean_user, admin_email)
    st.session_state["auth_user"] = {
        "username": clean_user,
        "email": clean_email,
        "tier": tier,
        "auth_provider": auth_provider,
    }
    st.session_state["user"] = clean_user
    st.session_state["user_email"] = clean_email
    st.session_state["user_tier"] = tier
    st.session_state["auth_provider"] = auth_provider
    st.session_state["google_oauth_state"] = secrets.token_urlsafe(24)
    _log_activity(clean_email, f"Signed in via {auth_provider}")


def handle_google_oauth_callback() -> None:
    if st.session_state.get("auth_user"):
        return

    qp = st.query_params
    oauth_error = qp.get("error")
    if oauth_error:
        _clear_oauth_query_params()
        st.error(f"Google sign-in was cancelled or denied ({oauth_error}).")
        return

    code = qp.get("code")
    returned_state = qp.get("state")
    if not code:
        return

    expected_state = st.session_state.get("google_oauth_state", "")
    if expected_state and returned_state and returned_state != expected_state:
        _clear_oauth_query_params()
        st.error("OAuth state validation failed. Please try signing in with Google again.")
        return

    cfg = _google_oauth_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        _clear_oauth_query_params()
        st.error("Google OAuth client credentials are missing in secrets/environment.")
        return

    try:
        token_data = _post_form_json(
            "https://oauth2.googleapis.com/token",
            {
                "code": str(code),
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "redirect_uri": cfg["redirect_uri"],
                "grant_type": "authorization_code",
            },
        )
        access_token = (token_data or {}).get("access_token", "")
        if not access_token:
            _clear_oauth_query_params()
            st.error("Could not retrieve access token from Google.")
            return

        userinfo = _get_bearer_json(
            "https://openidconnect.googleapis.com/v1/userinfo",
            access_token,
        ) or {}

        email = (userinfo.get("email") or "").strip().lower()
        email_verified = userinfo.get("email_verified", True)
        full_name = (userinfo.get("name") or "").strip()
        google_sub = (userinfo.get("sub") or "").strip()

        if not email or not email_verified:
            _clear_oauth_query_params()
            st.error("Google did not return a verified email address.")
            return

        ok, username, canonical_email = _sync_google_user_to_neon(
            email=email,
            full_name=full_name,
            google_sub=google_sub,
            admin_email=cfg["admin_email"],
        )
        _clear_oauth_query_params()

        if not ok:
            st.error("Could not sync your Google account with Neon.")
            return

        _establish_authenticated_session(
            username=username,
            email=canonical_email or email,
            auth_provider="google",
            admin_email=cfg["admin_email"],
        )
        st.rerun()
    except Exception as exc:
        _clear_oauth_query_params()
        st.error(f"Google OAuth callback error: {exc}")


# ---------------------------------------------------------------------------
# Sign In, Create Account & 6-Digit Forgot Password Views
# ---------------------------------------------------------------------------
def _render_forgot_password_form() -> None:
    st.markdown("#### Reset Password (6-Digit Verification Code)")
    st.caption(
        "Enter your registered username or email to request a 6-digit verification code and set a new password."
    )

    with st.form("finch_forgot_password_form", clear_on_submit=False):
        reset_lookup = st.text_input("Account Email or Username", key="fp_lookup").strip()
        send_code_clicked = st.form_submit_button("Send 6-Digit Verification Code")

        if send_code_clicked:
            ok, msg, fallback_code = db.request_password_reset_code(reset_lookup)
            if not ok:
                st.error(msg)
            else:
                st.session_state["fp_active_lookup"] = reset_lookup
                st.success(msg)
                if fallback_code:
                    st.info(f"Verification code: **{fallback_code}**")

    active_lookup = st.session_state.get("fp_active_lookup", "")
    with st.form("finch_confirm_password_reset_form", clear_on_submit=True):
        confirm_lookup = st.text_input(
            "Confirm Account Email or Username",
            value=active_lookup,
            key="fp_confirm_lookup",
        ).strip()
        code_input = st.text_input(
            "6-Digit Verification Code",
            max_chars=6,
            key="fp_code_input",
        ).strip()
        new_password = st.text_input("New Password", type="password", key="fp_new_pass")
        confirm_password = st.text_input(
            "Confirm New Password", type="password", key="fp_confirm_pass"
        )
        reset_submit = st.form_submit_button("Update Password")

        if reset_submit:
            if new_password != confirm_password:
                st.error("Passwords do not match.")
            else:
                ok, msg = db.reset_user_password(confirm_lookup, code_input, new_password)
                if not ok:
                    st.error(msg)
                else:
                    st.session_state.pop("fp_active_lookup", None)
                    st.success(msg)


def render_auth_screen() -> None:
    cfg = _google_oauth_config()
    sign_in_tab, create_acc_tab, reset_pass_tab = st.tabs(
        ["Sign In", "Create Account", "Forgot Password"]
    )

    with sign_in_tab:
        render_google_auth_banner(mode="signin")
        st.markdown("##### Or sign in with email / username")
        with st.form("finch_local_signin_form", clear_on_submit=False):
            identifier = st.text_input("Email or Username", key="login_id").strip()
            password = st.text_input("Password", type="password", key="login_pw")
            submitted = st.form_submit_button("Sign In")

            if submitted:
                if not identifier or not password:
                    st.error("Enter both your email/username and password.")
                else:
                    matched_username = db.verify_user(identifier, password)
                    if not matched_username:
                        st.error("Invalid username/email or password.")
                    else:
                        resolved_email = db.get_user_email(matched_username) or (
                            identifier.lower() if "@" in identifier else ""
                        )
                        _establish_authenticated_session(
                            username=matched_username,
                            email=resolved_email,
                            auth_provider="local",
                            admin_email=cfg["admin_email"],
                        )
                        st.rerun()

    with create_acc_tab:
        render_google_auth_banner(mode="signup")
        st.markdown("##### Or create a local FINCH account")
        with st.form("finch_local_signup_form", clear_on_submit=True):
            new_username = st.text_input("Username", key="reg_username").strip()
            new_email = st.text_input("Email Address", key="reg_email").strip().lower()
            selected_plan = st.selectbox(
                "Starting Tier",
                options=["free", "pro", "enterprise"],
                format_func=lambda p: f"{PLAN_CATALOG[p]['label']} ({PLAN_CATALOG[p]['price_ngn']}{PLAN_CATALOG[p]['cadence']})",
                key="reg_plan",
            )
            new_password = st.text_input("Password", type="password", key="reg_pw")
            confirm_pw = st.text_input("Confirm Password", type="password", key="reg_pw2")
            create_submitted = st.form_submit_button("Create Account")

            if create_submitted:
                if new_password != confirm_pw:
                    st.error("Passwords do not match.")
                else:
                    if is_admin_account(new_email, new_username, cfg["admin_email"]):
                        default_tier = "enterprise"
                    elif not PAYMENT_GATEWAY_ENABLED:
                        default_tier = "free"
                    else:
                        default_tier = selected_plan

                    ok, msg = db.create_user(new_username, new_email, new_password, tier=default_tier)
                    if not ok:
                        st.error(msg)
                    else:
                        if not PAYMENT_GATEWAY_ENABLED and selected_plan != "free" and default_tier == "free":
                            st.info(
                                "Account created on **Free** tier because live payment gateway checkout is not enabled yet for non-admin accounts."
                            )
                        _establish_authenticated_session(
                            username=new_username,
                            email=new_email,
                            auth_provider="local",
                            admin_email=cfg["admin_email"],
                        )
                        st.success(msg)
                        st.rerun()

    with reset_pass_tab:
        _render_forgot_password_form()


# ---------------------------------------------------------------------------
# Audit, Trend & Backend CFO Helpers
# ---------------------------------------------------------------------------
def _extract_category_and_trend(df: pd.DataFrame) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    rev_by_cat: Dict[str, float] = {}
    trend_points: List[Dict[str, Any]] = []
    if df is None or df.empty:
        return rev_by_cat, trend_points

    num_cols = [c for c in df.select_dtypes(include=["number"]).columns if not c.startswith("_")]
    value_col = next(
        (c for c in num_cols if any(k in c.lower() for k in ("revenue", "sales", "amount", "income", "total"))),
        num_cols[0] if num_cols else None,
    )

    cat_col = next(
        (c for c in df.columns if any(k in c.lower() for k in ("category", "segment", "department", "item", "product"))),
        None,
    )
    if cat_col and value_col:
        grouped = (
            df.groupby(cat_col, dropna=False)[value_col]
            .sum()
            .sort_values(ascending=False)
            .head(8)
        )
        for k, v in grouped.items():
            label = str(k).strip() if pd.notna(k) else "Uncategorized"
            rev_by_cat[label] = float(v or 0.0)

    date_col = next(
        (c for c in df.columns if any(k in c.lower() for k in ("date", "month", "period"))),
        None,
    )
    if date_col and value_col:
        temp = df[[date_col, value_col]].copy()
        temp["_dt"] = pd.to_datetime(temp[date_col], errors="coerce")
        temp = temp.dropna(subset=["_dt"]).sort_values("_dt")
        if not temp.empty:
            temp["_period"] = temp["_dt"].dt.strftime("%Y-%m")
            grouped_t = temp.groupby("_period")[value_col].sum()
            trend_points = [{"period": str(p), "value": float(v or 0.0)} for p, v in grouped_t.items()]

    return rev_by_cat, trend_points


def _call_optional_cfo_backend(
    facts_payload: Dict[str, Any],
    saved_scenarios: List[Dict[str, Any]],
    currency: str,
    cash_on_hand: float,
    deep_committee: bool,
) -> Optional[Dict[str, Any]]:
    backend_url = _get_secret_or_env("BACKEND_API_URL", "").rstrip("/")
    backend_secret = _get_secret_or_env("BACKEND_SECRET_KEY", "")
    if not backend_url:
        return None
    endpoint = backend_url if backend_url.endswith("/api/ai-advisory") else f"{backend_url}/api/ai-advisory"
    headers = {"Content-Type": "application/json"}
    if backend_secret:
        headers["X-Api-Key"] = backend_secret
        headers["Authorization"] = f"Bearer {backend_secret}"
    body = {
        "verified_stats": facts_payload,
        "saved_scenarios": saved_scenarios,
        "currency": currency,
        "cash_on_hand": cash_on_hand,
        "deep_committee": deep_committee,
    }
    try:
        req = Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen(req, timeout=30) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
            if isinstance(parsed, dict):
                return parsed
    except Exception as exc:
        st.warning(f"Backend CFO service unavailable ({exc}). Using local grounded summary.")
    return None


def _render_plan_upgrade_box(
    email: str,
    username: str,
    current_tier: str,
    is_admin: bool,
    admin_email: str,
) -> None:
    st.markdown("#### Plans & Tier Upgrade")
    p_cols = st.columns(3)
    for idx, plan_key in enumerate(("free", "pro", "enterprise")):
        spec = PLAN_CATALOG[plan_key]
        active_mark = " (Current)" if current_tier == plan_key else ""
        with p_cols[idx]:
            st.markdown(
                f"""
                <div class="finch-kpi-card">
                    <div class="finch-kpi-label">{spec['label']}{active_mark}</div>
                    <div class="finch-kpi-val">{spec['price_ngn']}<span style="font-size:0.85rem;font-weight:500;">{spec['cadence']}</span></div>
                    <div style="color:#CBD5E1;font-size:0.84rem;margin-top:6px;">{spec['summary']}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if is_admin:
        st.caption("Master Admin tier override active for your account.")
        admin_target = st.selectbox(
            "Admin Tier Override",
            options=["enterprise", "pro", "free"],
            index=["enterprise", "pro", "free"].index(current_tier if current_tier in ("enterprise", "pro", "free") else "enterprise"),
            key="admin_self_tier_select",
        )
        if st.button("Apply Admin Tier Override", key="apply_admin_self_tier_btn"):
            if email and hasattr(db, "update_user_tier"):
                db.update_user_tier(email, admin_target)
            st.session_state["auth_user"]["tier"] = admin_target
            st.session_state["user_tier"] = admin_target
            st.success(f"Updated tier to **{admin_target.upper()}**.")
            st.rerun()
        return

    requested_plan = st.selectbox(
        "Select Plan to Upgrade",
        options=["pro", "enterprise"],
        format_func=lambda k: f"{PLAN_CATALOG[k]['label']} ({PLAN_CATALOG[k]['price_ngn']}{PLAN_CATALOG[k]['cadence']})",
        key="non_admin_upgrade_plan",
    )
    if st.button("Request Plan Upgrade", key="non_admin_upgrade_btn"):
        spec = PLAN_CATALOG[requested_plan]
        st.warning(
            f"**Payment Required for {spec['label']} ({spec['price_ngn']}{spec['cadence']}):** "
            f"Automated payment checkout is not active yet for non-admin accounts. "
            f"Please contact your administrator ({admin_email}) or check back once payment checkout is enabled."
        )
        _log_activity(email, f"Requested upgrade prompt for {requested_plan} ({username})")


# ---------------------------------------------------------------------------
# Authenticated FINCH Workspace
# ---------------------------------------------------------------------------
def render_workspace() -> None:
    cfg = _google_oauth_config()
    session_user: Dict[str, str] = st.session_state["auth_user"]
    email = (session_user.get("email") or "").strip().lower()
    username = (session_user.get("username") or "").strip()
    provider = session_user.get("auth_provider", "local")
    is_admin = is_admin_account(email, username, cfg["admin_email"])
    tier = _resolve_user_tier(email, username, cfg["admin_email"])
    session_user["tier"] = tier
    st.session_state["user_tier"] = tier

    with st.sidebar:
        st.markdown("### FINCH Workspace")
        st.write(f"**User:** `{username}`")
        st.write(f"**Email:** `{email or 'N/A'}`")
        st.write(f"**Tier:** `{tier.upper()}`")
        st.write(f"**Auth:** `{provider}`")
        if is_admin:
            st.caption("Admin privileges active")
        st.divider()

        currency = st.selectbox("Currency Symbol", options=["₦", "$", "€", "£"], index=0, key="finch_currency")
        uploaded_files = st.file_uploader(
            "Upload CSV or Excel Files",
            type=["csv", "xlsx", "xls"],
            accept_multiple_files=True,
            key="finch_multi_uploader",
        )
        use_sample_btn = st.button("Load Sample Financial Dataset", use_container_width=True, key="load_sample_data_btn")
        if use_sample_btn:
            st.session_state["finch_sample_active"] = True
        if uploaded_files:
            st.session_state["finch_sample_active"] = False

        cash_on_hand = st.number_input(
            f"Cash on Hand ({currency})",
            min_value=0.0,
            value=float(st.session_state.get("cash_on_hand", 250000.0)),
            step=5000.0,
            key="cash_on_hand",
        )
        deep_committee = st.checkbox(
            "Deep CFO Committee Mode",
            value=bool(tier == "enterprise"),
            key="deep_committee",
        )

        st.divider()
        if st.button("Sign Out", use_container_width=True):
            for k in (
                "auth_user",
                "user",
                "user_email",
                "user_tier",
                "auth_provider",
                "cfo_advisory_cache",
                "finch_sample_active",
            ):
                st.session_state.pop(k, None)
            st.rerun()

    sample_active = bool(st.session_state.get("finch_sample_active")) and not uploaded_files

    if not uploaded_files and not sample_active:
        st.info(
            "Upload one or more `.csv`, `.xlsx`, or `.xls` files in the sidebar—or click **Load Sample Financial Dataset**—"
            "to run multi-file reconciliation, KPI analysis, what-if modeling, and 12-slide PowerPoint export."
        )
        if email and hasattr(db, "load_user_history_db"):
            past_audits = db.load_user_history_db(email)
            if past_audits:
                st.markdown("#### Recent Neon Audit History")
                st.dataframe(pd.DataFrame(past_audits), use_container_width=True)
        return

    if uploaded_files:
        rec = reconcile_files(uploaded_files, deduplicate_for_analysis=True)
        if not rec.get("ok"):
            for w in rec.get("warnings") or ["Could not reconcile uploaded files."]:
                st.error(w)
            return
        for w in rec.get("warnings") or []:
            st.warning(w)
        cleaned_df = clean_data(rec["reconciled_df"])
        duplicates_df: pd.DataFrame = rec.get("duplicates_df", pd.DataFrame())
        rec_summary: Dict[str, Any] = rec.get("summary", {})
        breakdown_df = rec.get("source_breakdown")
        joined_names = ", ".join(getattr(f, "name", "dataset") for f in uploaded_files)
    else:
        sample_raw = _build_sample_dataframe()
        cleaned_df = clean_data(sample_raw)
        duplicates_df = pd.DataFrame()
        rec_summary = {
            "total_raw_rows": int(len(sample_raw)),
            "clean_unique_rows": int(len(cleaned_df)),
            "within_file_duplicates": 0,
            "cross_file_duplicates": 0,
            "total_duplicate_rows": 0,
        }
        breakdown_df = pd.DataFrame(
            [{"source": "finch_sample_financials.csv", "rows": int(len(sample_raw)), "status": "Sample Loaded"}]
        )
        joined_names = "finch_sample_financials.csv"

    kpis = extract_kpis(cleaned_df)
    health_score = generate_health_score(cleaned_df)
    outliers = detect_outliers(cleaned_df)
    rev_by_cat, trend_points = _extract_category_and_trend(cleaned_df)

    rev_val = float(kpis.get("total_revenue", 0.0))
    cost_val = float(kpis.get("total_costs", 0.0))
    profit_val = float(kpis.get("net_profit", rev_val - cost_val))
    margin_val = float(kpis.get("profit_margin", 0.0))
    missing_cells_count = int(cleaned_df.isna().sum().sum()) if not cleaned_df.empty else 0

    data_key = hashlib.sha256(joined_names.encode("utf-8")).hexdigest()[:16]
    saved_scenarios = db.load_scenarios_db(username, data_key) if hasattr(db, "load_scenarios_db") else []

    m1, m2, m3, m4 = st.columns(4)
    for col, lbl, disp in (
        (m1, "Money Coming In (Revenue)", f"{currency}{rev_val:,.2f}"),
        (m2, "Total Spending (Costs)", f"{currency}{cost_val:,.2f}"),
        (m3, "Money Left Over (Net Profit)", f"{currency}{profit_val:,.2f}"),
        (m4, "Share Kept (Profit Margin)", f"{margin_val:.1f}%"),
    ):
        col.markdown(
            f"""
            <div class="finch-kpi-card">
                <div class="finch-kpi-label">{lbl}</div>
                <div class="finch-kpi-val">{disp}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    tab_names = [
        "CFO Audit Brief",
        "Multi-File Reconciliation",
        "What-If & 12-Slide Deck",
        "Audit History & Plans",
    ]
    if is_admin:
        tab_names.append("Admin Console")

    tabs = st.tabs(tab_names)
    tab_brief, tab_reconcile, tab_scenarios, tab_history = tabs[0], tabs[1], tabs[2], tabs[3]
    tab_admin = tabs[4] if is_admin and len(tabs) > 4 else None

    with tab_brief:
        st.markdown("### Executive CFO Audit Brief")
        h1, h2, h3, h4 = st.columns(4)
        h1.metric("Data Health Score", f"{health_score:.0f}/100")
        h2.metric("Deduplicated Rows", f"{len(cleaned_df):,}")
        h3.metric("Missing Cells", f"{missing_cells_count:,}")
        h4.metric("Outliers Flagged", f"{len(outliers):,}")

        facts_payload: Dict[str, Any] = {
            "totals": {
                "total_revenue": rev_val,
                "total_costs": cost_val,
                "cost_known": cost_val > 0.0,
                "net_profit": profit_val,
                "profit_margin": margin_val,
            },
            "metadata": {
                "total_rows": int(len(cleaned_df)),
                "data_health_index": float(health_score),
                "missing_cells": missing_cells_count,
                "duplicate_rows": int(rec_summary.get("total_duplicate_rows", 0)),
                "anomaly_count": int(len(outliers)),
            },
            "revenue_by_category": rev_by_cat,
            "trend": {"points": trend_points},
            "anomalies": outliers,
            "cash_on_hand": float(cash_on_hand),
            "warnings": [],
        }

        if st.button("Generate CFO Audit Brief", type="primary"):
            allowed = True
            if not is_admin and tier == "free" and email and hasattr(db, "check_and_increment_daily_usage"):
                allowed = bool(db.check_and_increment_daily_usage(email, tier))

            if not allowed:
                st.error("Daily Free Limit Reached")
                st.warning(
                    f"You have used your **{FREE_DAILY_LIMIT} free analyses** for today. "
                    f"Upgrade to **Pro (₦14,999/mo)** or **Enterprise (₦99,000/mo)**, or come back tomorrow for {FREE_DAILY_LIMIT} fresh free runs."
                )
                _render_plan_upgrade_box(
                    email=email,
                    username=username,
                    current_tier=tier,
                    is_admin=is_admin,
                    admin_email=cfg["admin_email"],
                )
            else:
                api_resp = _call_optional_cfo_backend(
                    facts_payload=facts_payload,
                    saved_scenarios=saved_scenarios,
                    currency=currency,
                    cash_on_hand=float(cash_on_hand),
                    deep_committee=bool(deep_committee),
                )
                if api_resp:
                    st.session_state["cfo_advisory_cache"] = api_resp
                else:
                    top_cat_text = (
                        f"Top category is **{list(rev_by_cat.keys())[0]}** ({currency}{list(rev_by_cat.values())[0]:,.2f})."
                        if rev_by_cat
                        else "No explicit category column was detected in the dataset."
                    )
                    st.session_state["cfo_advisory_cache"] = {
                        "advisory": (
                            f"Money coming in is **{currency}{rev_val:,.2f}**, spending is **{currency}{cost_val:,.2f}**, "
                            f"and money left over is **{currency}{profit_val:,.2f}** (**{margin_val:.1f}%** margin). {top_cat_text}"
                        ),
                        "structured_advisory": {
                            "executive_verdict": (
                                f"Net position is {currency}{profit_val:,.2f} on {currency}{rev_val:,.2f} revenue ({margin_val:.1f}% margin)."
                            ),
                            "margin_and_cash_diagnosis": (
                                f"Cash on hand is {currency}{cash_on_hand:,.2f}; {len(outliers)} statistical outliers and {missing_cells_count} missing cells detected."
                            ),
                            "anomalies_and_red_flags": outliers[:5],
                            "action_plan_30_60_90": {
                                "days_30": ["Verify duplicate rows and flag high-value outliers."],
                                "days_60": ["Tighten top spending categories and improve collection cadence."],
                                "days_90": ["Re-evaluate scenario assumptions against actual cash inflows."],
                            },
                            "slide_talking_points": [],
                            "missing_data_flags": [],
                        },
                    }
                if email and hasattr(db, "save_audit_history_db"):
                    _log_activity(email, "Generated CFO Audit Brief")
                    db.save_audit_history_db(
                        email=email,
                        report_type="cfo_audit_brief",
                        file_name=joined_names,
                        totals=kpis,
                        advisory=st.session_state["cfo_advisory_cache"].get("advisory", ""),
                    )

        cached = st.session_state.get("cfo_advisory_cache") or {}
        if cached.get("advisory"):
            st.markdown(
                f"""
                <div class="finch-section-card">
                    <div class="finch-kpi-label">Plain-English CFO Summary</div>
                    <div style="margin-top:6px;">{cached['advisory']}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        structured = cached.get("structured_advisory") if isinstance(cached.get("structured_advisory"), dict) else None
        if structured:
            facts_payload["structured_advisory"] = structured
            with st.expander("Structured CFO Breakdown & 30/60/90-Day Plan", expanded=False):
                st.write(f"**Executive Verdict:** {structured.get('executive_verdict', '')}")
                st.write(f"**Margin & Cash Diagnosis:** {structured.get('margin_and_cash_diagnosis', '')}")
                plan = structured.get("action_plan_30_60_90") or {}
                for window_key, window_label in (("days_30", "30-Day Actions"), ("days_60", "60-Day Actions"), ("days_90", "90-Day Actions")):
                    steps = plan.get(window_key) or []
                    if steps:
                        st.markdown(f"**{window_label}:**")
                        for s in steps:
                            st.markdown(f"- {s}")

        if outliers:
            with st.expander(f"Flagged Outliers ({len(outliers)})"):
                for item in outliers:
                    st.markdown(f"- {item}")

        fig_cat = make_live_category_figure(rev_by_cat, currency=currency)
        if fig_cat is not None:
            st.plotly_chart(fig_cat, use_container_width=True)
        else:
            fig_ov = make_live_overview_figure(rev_val, cost_val, profit_val, currency=currency)
            if fig_ov is not None:
                st.plotly_chart(fig_ov, use_container_width=True)

        fig_tr = make_live_trend_figure(trend_points, currency=currency)
        if fig_tr is not None:
            st.plotly_chart(fig_tr, use_container_width=True)

    with tab_reconcile:
        st.markdown("### Multi-File Reconciliation & Duplicate Row Detection")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Raw Rows Loaded", rec_summary.get("total_raw_rows", 0))
        c2.metric("Clean Unique Rows", rec_summary.get("clean_unique_rows", 0))
        c3.metric("Within-File Duplicates", rec_summary.get("within_file_duplicates", 0))
        c4.metric("Cross-File Duplicates", rec_summary.get("cross_file_duplicates", 0))

        if isinstance(breakdown_df, pd.DataFrame) and not breakdown_df.empty:
            st.markdown("#### Per-File / Sheet Breakdown")
            st.dataframe(breakdown_df, use_container_width=True)

        st.markdown("#### Deduplicated Master Dataset")
        st.dataframe(cleaned_df, use_container_width=True)

        st.markdown("#### Detected Duplicate Rows")
        if isinstance(duplicates_df, pd.DataFrame) and not duplicates_df.empty:
            st.dataframe(duplicates_df, use_container_width=True)
        else:
            st.caption("No duplicate rows detected across the uploaded files.")

    with tab_scenarios:
        st.markdown("### What-If Scenario Simulator")
        rev_adj = st.slider("Revenue Adjustment (%)", min_value=-50.0, max_value=100.0, value=0.0, step=5.0)
        cost_adj = st.slider("Cost / Spending Adjustment (%)", min_value=-50.0, max_value=100.0, value=0.0, step=5.0)

        sim = run_simulation(kpis, revenue_adj_pct=rev_adj, cost_adj_pct=cost_adj)
        sim_rev = float(sim.get("revenue", rev_val))
        sim_cost = float(sim.get("costs", cost_val))
        sim_profit = float(sim.get("net_profit", sim_rev - sim_cost))
        sim_margin = float(sim.get("profit_margin", 0.0))

        s1, s2, s3 = st.columns(3)
        s1.metric("Simulated Revenue", f"{currency}{sim_rev:,.2f}", delta=f"{sim_rev - rev_val:+,.2f}")
        s2.metric("Simulated Costs", f"{currency}{sim_cost:,.2f}", delta=f"{sim_cost - cost_val:+,.2f}")
        s3.metric("Simulated Net Profit", f"{currency}{sim_profit:,.2f}", delta=f"{sim_margin - margin_val:+.1f}% margin")

        fig_wi = make_live_what_if_figure(
            base_rev=rev_val,
            base_cost=cost_val,
            base_profit=profit_val,
            sim_rev=sim_rev,
            sim_cost=sim_cost,
            sim_profit=sim_profit,
            currency=currency,
        )
        if fig_wi is not None:
            st.plotly_chart(fig_wi, use_container_width=True)

        sc_name = st.text_input("Scenario Name", value="Base Adjustment", key="save_sc_name")
        sc_col1, sc_col2 = st.columns(2)
        if sc_col1.button("Save Scenario to Neon", use_container_width=True):
            if hasattr(db, "save_scenario_db"):
                db.save_scenario_db(
                    username,
                    sc_name.strip() or "Scenario",
                    data_key,
                    {
                        "revenue": sim_rev,
                        "costs": sim_cost,
                        "net_profit": sim_profit,
                        "profit_margin": sim_margin,
                    },
                )
                st.success("Scenario saved to Neon.")
                st.rerun()
        if sc_col2.button("Clear Saved Scenarios for Dataset", use_container_width=True):
            if hasattr(db, "delete_scenarios_db"):
                db.delete_scenarios_db(username, data_key)
                st.rerun()

        if saved_scenarios:
            st.markdown("#### Saved Scenarios")
            st.dataframe(pd.DataFrame(saved_scenarios), use_container_width=True)

        st.divider()
        deck_facts = dict(facts_payload)
        deck_facts["active_what_if"] = {
            "rev": sim_rev,
            "cost": sim_cost,
            "profit": sim_profit,
            "rev_adj_pct": rev_adj,
            "cost_adj_pct": cost_adj,
        }

        pptx_bytes = create_executive_deck(
            facts=deck_facts,
            currency=currency,
            filename=joined_names,
            scenarios=saved_scenarios,
        )
        st.download_button(
            label="Download 12-Slide Executive Deck (.pptx)",
            data=pptx_bytes,
            file_name="FINCH_12_Slide_Executive_Deck.pptx",
            mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            use_container_width=True,
        )

    with tab_history:
        st.markdown("### Saved Audit History (Neon)")
        history_rows = db.load_user_history_db(email) if (email and hasattr(db, "load_user_history_db")) else []
        if history_rows:
            st.dataframe(pd.DataFrame(history_rows), use_container_width=True)
        else:
            st.caption("No saved audits found for this account yet.")

        st.divider()
        _render_plan_upgrade_box(
            email=email,
            username=username,
            current_tier=tier,
            is_admin=is_admin,
            admin_email=cfg["admin_email"],
        )

        st.divider()
        st.markdown("#### Workspace Feedback")
        with st.form("finch_feedback_form", clear_on_submit=True):
            fb_rating = st.slider("Rating (1 = Needs Work, 5 = Excellent)", min_value=1, max_value=5, value=5)
            fb_comment = st.text_area("Share feedback or feature requests")
            fb_submit = st.form_submit_button("Submit Feedback")
            if fb_submit:
                if not fb_comment.strip():
                    st.error("Please enter a comment before submitting.")
                else:
                    ok, msg = _save_feedback(email, username, fb_rating, fb_comment.strip())
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)

    if tab_admin is not None:
        with tab_admin:
            st.markdown("### Master Admin Console")
            st.write(f"**Configured Master Admin:** `{cfg['admin_email']}`")
            st.write(f"**Payment Gateway Active for Non-Admins:** `{PAYMENT_GATEWAY_ENABLED}`")

            if hasattr(db, "list_users_admin"):
                try:
                    users_data = db.list_users_admin()
                    if users_data:
                        st.markdown("#### Registered Accounts")
                        st.dataframe(pd.DataFrame(users_data), use_container_width=True)
                except Exception as exc:
                    st.caption(f"User listing unavailable: {exc}")

            if hasattr(db, "update_user_tier"):
                with st.form("finch_admin_update_tier_form"):
                    target_acct = st.text_input("Target User Email").strip().lower()
                    target_tier = st.selectbox("Assign Tier", options=["free", "pro", "enterprise"])
                    if st.form_submit_button("Update Account Tier"):
                        if target_acct:
                            db.update_user_tier(target_acct, target_tier)
                            st.success(f"Set {target_acct} to {target_tier.upper()}.")
                            st.rerun()
                        else:
                            st.error("Enter a target user email.")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(
        page_title="FINCH | Executive Financial Intelligence",
        page_icon="🦅",
        layout="wide",
    )
    apply_finch_theme()
    render_finch_intro_safe(mode="splash")
    db.init_db()

    st.markdown(
        """
        <div class="finch-hero">
            <div class="finch-badge">NEON PERSISTENT WORKSPACE</div>
            <h1 class="finch-title">FINCH</h1>
            <p class="finch-subtitle">
                Multi-file reconciliation, plain-English CFO intelligence, what-if modeling, and 12-slide decks.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    handle_google_oauth_callback()

    if not st.session_state.get("auth_user"):
        render_auth_screen()
    else:
        render_workspace()


if __name__ == "__main__":
    main()