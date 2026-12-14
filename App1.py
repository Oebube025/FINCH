"""
App1.py - FINCH Spreadsheet Analyzer, Multi-File Reconciler & Executive CFO Suite
"""
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import requests
import streamlit as st

from analysis import clean_data, detect_outliers, extract_kpis, generate_health_score
from charts_builder import (
    make_live_category_figure,
    make_live_overview_figure,
    make_live_trend_figure,
    make_live_what_if_figure,
)
from database import (
    check_and_increment_daily_usage,
    create_user,
    get_user_email,
    get_user_tier,
    init_db,
    load_scenarios_db,
    load_user_history_db,
    request_password_reset_code,
    reset_user_password,
    save_audit_history_db,
    update_user_tier,
    verify_user,
)
from deck_builder import create_executive_deck
from finch_intro import show_finch_intro
from reconciler import reconcile_files
from simulator import run_simulation

try:
    from finch_intro import show_finch_intro as _external_finch_intro
except Exception:
    _external_finch_intro = None

DEFAULT_REDIRECT_URI = "https://finch-ai-data-analyze.streamlit.app"
DEFAULT_ADMIN_EMAIL = "oebube025@gmail.com"

# Strict FINCH Palette (#0B0F19, #111827, #0CA69F, #ECA953, #EBFFFF)
FINCH_BG = "#0B0F19"
FINCH_SURFACE = "#111827"
FINCH_TEAL = "#0CA69F"
FINCH_GOLD = "#ECA953"
FINCH_WHITE = "#EBFFFF"



# ---------------------------------------------------------------------------
# Configuration & Neon Database Helpers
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
    return {
        "client_id": _get_secret_or_env("GOOGLE_CLIENT_ID", ""),
        "client_secret": _get_secret_or_env("GOOGLE_CLIENT_SECRET", ""),
        "redirect_uri": _get_secret_or_env("GOOGLE_REDIRECT_URI", DEFAULT_REDIRECT_URI),
        "admin_email": _get_secret_or_env("ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL).strip().lower(),
    }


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


def _resolve_user_tier(email: str, admin_email: str) -> str:
    clean_email = (email or "").strip().lower()
    if admin_email and clean_email == admin_email:
        if hasattr(db, "update_user_tier"):
            try:
                db.update_user_tier(clean_email, "enterprise")
            except Exception:
                pass
        return "enterprise"
    if clean_email and hasattr(db, "get_user_tier"):
        try:
            tier = db.get_user_tier(clean_email)
            if isinstance(tier, str) and tier.strip():
                return tier.strip().lower()
        except Exception:
            pass
    return "free"


def _log_activity(email: str, activity_text: str) -> None:
    if not email or not hasattr(db, "log_tenant_activity"):
        return
    try:
        db.log_tenant_activity(email, activity_text)
    except Exception:
        pass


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
    tier = _resolve_user_tier(clean_email, admin_email)
    st.session_state["auth_user"] = {
        "username": username or clean_email.split("@")[0],
        "email": clean_email,
        "tier": tier,
        "auth_provider": auth_provider,
    }
    st.session_state["user"] = st.session_state["auth_user"]["username"]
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



st.set_page_config(
    page_title="FINCH | Executive Financial Intelligence",
    page_icon="🦅",
    layout="wide",
    initial_sidebar_state="expanded",
)


def get_config_value(key: str, default: str = "") -> str:
    """Reads configuration from environment variables first, then Streamlit secrets."""
    val = os.getenv(key)
    if val and str(val).strip():
        return str(val).strip()
    try:
        if key in st.secrets and str(st.secrets[key]).strip():
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return default


def apply_finch_theme() -> None:
    """Applies #0B0F19 canvas and claymorphic card styling within FINCH's palette."""
    st.markdown(
        f"""
        <style>
            html, body, .stApp,
            [data-testid="stAppViewContainer"],
            [data-testid="stAppViewContainer"] > .main,
            [data-testid="stMain"],
            .main .block-container {{
                background-color: {FINCH_BG} !important;
                color: {FINCH_WHITE} !important;
            }}
            [data-testid="stHeader"],
            [data-testid="stDecoration"],
            [data-testid="stToolbar"] {{
                background-color: {FINCH_BG} !important;
                color: {FINCH_WHITE} !important;
            }}
            [data-testid="stSidebar"] {{
                background-color: {FINCH_BG} !important;
                border-right: 1px solid rgba(12, 166, 159, 0.35);
            }}
            [data-testid="stSidebar"] * {{
                color: {FINCH_WHITE};
            }}
            .finch-intro-seamless,
            .finch-intro-seamless > div {{
                background-color: {FINCH_BG} !important;
            }}
            [data-testid="stImage"] img {{
                background-color: {FINCH_BG} !important;
                border-radius: 16px;
            }}
            h1, h2, h3, .finch-heading {{
                color: {FINCH_WHITE} !important;
                letter-spacing: -0.01em;
            }}
            .finch-gold-text {{
                color: {FINCH_GOLD} !important;
                font-weight: 700;
            }}
            .finch-muted {{
                color: rgba(235, 255, 255, 0.82);
                font-size: 0.96rem;
                line-height: 1.55;
            }}
            .finch-card {{
                background-color: {FINCH_SURFACE};
                border: 1px solid rgba(12, 166, 159, 0.35);
                border-top: 2px solid rgba(235, 255, 255, 0.16);
                border-radius: 18px;
                padding: 1.2rem 1.35rem;
                margin-bottom: 1rem;
                box-shadow: 0 10px 22px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(235, 255, 255, 0.10);
            }}
            .finch-card-gold {{
                background-color: {FINCH_SURFACE};
                border: 1px solid rgba(236, 169, 83, 0.55);
                border-top: 2px solid rgba(236, 169, 83, 0.75);
                border-radius: 18px;
                padding: 1.15rem 1.35rem;
                margin-bottom: 1rem;
                box-shadow: 0 10px 22px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(236, 169, 83, 0.20);
            }}
            .finch-badge-teal {{
                display: inline-block;
                background-color: rgba(12, 166, 159, 0.18);
                color: {FINCH_TEAL};
                border: 1px solid {FINCH_TEAL};
                border-radius: 999px;
                padding: 0.22rem 0.75rem;
                font-size: 0.78rem;
                font-weight: 700;
                margin-bottom: 0.55rem;
            }}
            .finch-badge-gold {{
                display: inline-block;
                background-color: rgba(236, 169, 83, 0.18);
                color: {FINCH_GOLD};
                border: 1px solid {FINCH_GOLD};
                border-radius: 999px;
                padding: 0.22rem 0.75rem;
                font-size: 0.78rem;
                font-weight: 700;
                margin-bottom: 0.55rem;
            }}
            [data-testid="stMetric"] {{
                background-color: {FINCH_SURFACE};
                border: 1px solid rgba(12, 166, 159, 0.35);
                border-top: 2px solid rgba(235, 255, 255, 0.14);
                border-radius: 16px;
                padding: 0.9rem 1.05rem;
                box-shadow: 0 8px 18px rgba(0, 0, 0, 0.38);
            }}
            [data-testid="stMetricLabel"] {{
                color: rgba(235, 255, 255, 0.80) !important;
            }}
            [data-testid="stMetricValue"] {{
                color: {FINCH_WHITE} !important;
            }}
            .stTextInput input, .stSelectbox div[data-baseweb="select"] > div {{
                background-color: {FINCH_SURFACE} !important;
                color: {FINCH_WHITE} !important;
                border-color: rgba(12, 166, 159, 0.45) !important;
                border-radius: 10px !important;
            }}
            .stButton > button[kind="primary"] {{
                background-color: {FINCH_TEAL} !important;
                color: {FINCH_BG} !important;
                border: 1px solid {FINCH_TEAL} !important;
                font-weight: 700 !important;
                border-radius: 12px !important;
                box-shadow: 0 6px 14px rgba(0, 0, 0, 0.35);
            }}
            .stButton > button[kind="primary"]:hover {{
                background-color: {FINCH_GOLD} !important;
                border-color: {FINCH_GOLD} !important;
                color: {FINCH_BG} !important;
            }}
            .stButton > button:not([kind="primary"]) {{
                background-color: {FINCH_SURFACE} !important;
                color: {FINCH_WHITE} !important;
                border: 1px solid rgba(235, 255, 255, 0.30) !important;
                border-radius: 12px !important;
            }}
            .stButton > button:not([kind="primary"]):hover {{
                border-color: {FINCH_GOLD} !important;
                color: {FINCH_GOLD} !important;
            }}
            .stTabs [data-baseweb="tab"] {{
                color: rgba(235, 255, 255, 0.72) !important;
                font-weight: 600;
            }}
            .stTabs [aria-selected="true"] {{
                color: {FINCH_GOLD} !important;
                border-bottom-color: {FINCH_GOLD} !important;
            }}
            hr {{
                border-color: rgba(235, 255, 255, 0.16) !important;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_intro_block(mode: str) -> None:
    st.markdown('<div class="finch-intro-seamless">', unsafe_allow_html=True)
    show_finch_intro(mode=mode, bg=FINCH_BG)
    st.markdown("</div>", unsafe_allow_html=True)


def render_friendly_error(badge_label: str, headline: str, description: str) -> None:
    st.markdown(
        f"""
        <div class="finch-card-gold">
            <span class="finch-badge-gold">{badge_label}</span>
            <div style="color:{FINCH_WHITE}; font-weight:700; font-size:1rem; margin-bottom:0.3rem;">
                {headline}
            </div>
            <div class="finch-muted">{description}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def extract_live_chart_series(cleaned_df: pd.DataFrame) -> Dict[str, Any]:
    """Extracts live category and time-period series directly from the cleaned DataFrame."""
    num_cols = cleaned_df.select_dtypes(include=[np.number]).columns.tolist()
    rev_col = next((c for c in num_cols if "rev" in c.lower() or "sale" in c.lower() or "inflow" in c.lower()), None)
    cost_col = next((c for c in num_cols if "cost" in c.lower() or "exp" in c.lower() or "spend" in c.lower()), None)
    profit_col = next((c for c in num_cols if "profit" in c.lower() or "net" in c.lower()), None)

    primary_val_col = rev_col or (num_cols[0] if num_cols else None)

    cat_df = pd.DataFrame()
    cat_col_name: Optional[str] = None
    for col in cleaned_df.columns:
        if col.startswith("_"):
            continue
        if cleaned_df[col].dtype == object:
            nunique = cleaned_df[col].nunique(dropna=True)
            if 1 < nunique <= 20 and primary_val_col:
                cat_col_name = col
                agg_cols = [c for c in [rev_col, cost_col, profit_col] if c and c != cat_col_name]
                if not agg_cols:
                    agg_cols = [primary_val_col]
                grouped = cleaned_df.groupby(col, dropna=True)[agg_cols].sum()
                sort_col = rev_col if rev_col in grouped.columns else grouped.columns[0]
                cat_df = grouped.sort_values(by=sort_col, ascending=False).head(10)
                break

    trend_df = pd.DataFrame()
    trend_points: List[Dict[str, Any]] = []
    date_cols = [
        c for c in cleaned_df.columns
        if not c.startswith("_") and any(tok in c.lower() for tok in ("date", "month", "period", "week", "year"))
    ]
    if date_cols and primary_val_col:
        parsed_dates = pd.to_datetime(cleaned_df[date_cols[0]], errors="coerce")
        if parsed_dates.notna().sum() >= 2:
            t_df = cleaned_df.assign(_period=parsed_dates.dt.to_period("M").astype(str)).dropna(subset=["_period"])
            agg_cols = [c for c in [rev_col, cost_col, profit_col] if c]
            if not agg_cols:
                agg_cols = [primary_val_col]
            t_grouped = t_df.groupby("_period")[agg_cols].sum().sort_index().tail(12)
            trend_df = t_grouped
            metric_for_trend = rev_col if rev_col in t_grouped.columns else t_grouped.columns[0]
            trend_points = [
                {"period": str(idx), "value": float(val)}
                for idx, val in t_grouped[metric_for_trend].items()
            ]

    rev_by_cat: Dict[str, float] = {}
    if not cat_df.empty:
        target_col = rev_col if rev_col in cat_df.columns else cat_df.columns[0]
        rev_by_cat = {str(k): float(v) for k, v in cat_df[target_col].items()}

    return {
        "cat_col": cat_col_name,
        "cat_df": cat_df,
        "trend_df": trend_df,
        "trend_points": trend_points,
        "rev_by_cat": rev_by_cat,
    }


def render_live_audit_charts(cleaned_df: pd.DataFrame, totals: dict) -> None:
    """Renders live claymorphic charts for the CFO audit brief using charts_builder."""
    series = extract_live_chart_series(cleaned_df)
    cat_df: pd.DataFrame = series["cat_df"]
    trend_df: pd.DataFrame = series["trend_df"]

    rev = float(totals.get("total_revenue", 0.0) or 0.0)
    costs = float(totals.get("total_costs", 0.0) or 0.0)
    profit = float(totals.get("net_profit", 0.0) or 0.0)

    st.markdown("### 📉 Live Audit Charts (Plain-English View)")
    st.caption(
        "These live charts update automatically as your dataset changes. "
        "Money Coming In = revenue/sales • Money Kept = net profit • Total Spending = costs/expenses."
    )

    c_left, c_right = st.columns(2)
    with c_left:
        st.markdown("**Money Coming In by Category**")
        fig_cat = make_live_category_figure(series["rev_by_cat"], currency="₦")
        if fig_cat is not None:
            st.plotly_chart(fig_cat, use_container_width=True)
        elif not cat_df.empty:
            st.bar_chart(cat_df, height=300)
        else:
            st.info(
                "No category column was detected in this file. "
                "Showing overall Money Coming In, Money Kept, and Total Spending instead."
            )
            fig_ov = make_live_overview_figure(rev, costs, profit, currency="₦")
            if fig_ov is not None:
                st.plotly_chart(fig_ov, use_container_width=True)
            else:
                overview_df = pd.DataFrame(
                    {"Amount (₦)": [rev, profit, costs]},
                    index=["Money Coming In", "Money Kept", "Total Spending"],
                )
                st.bar_chart(overview_df, height=260)

    with c_right:
        st.markdown("**How Money Moves Month by Month**")
        fig_trend = make_live_trend_figure(series["trend_points"], currency="₦")
        if fig_trend is not None:
            st.plotly_chart(fig_trend, use_container_width=True)
        elif not trend_df.empty and len(trend_df) >= 2:
            st.line_chart(trend_df, height=300)
        else:
            st.info(
                "Add a date or month column with at least two periods to see how money coming in changes over time."
            )


def render_live_what_if_chart(totals: dict, sim_res: dict, rev_adj: int, cost_adj: int) -> None:
    base_rev = float(totals.get("total_revenue", 0.0) or 0.0)
    base_cost = float(totals.get("total_costs", 0.0) or 0.0)
    base_profit = float(totals.get("net_profit", 0.0) or 0.0)

    sim_rev = float(sim_res.get("revenue", 0.0) or 0.0)
    sim_cost = float(sim_res.get("costs", 0.0) or 0.0)
    sim_profit = float(sim_res.get("net_profit", 0.0) or 0.0)

    label = f"What-If (Money In {rev_adj:+d}%, Spending {cost_adj:+d}%)"
    st.markdown("**Live What-If Comparison Chart (Updates Immediately When You Move Sliders)**")

    fig_wi = make_live_what_if_figure(
        base_rev=base_rev,
        base_cost=base_cost,
        base_profit=base_profit,
        sim_rev=sim_rev,
        sim_cost=sim_cost,
        sim_profit=sim_profit,
        scenario_label=label,
        currency="₦",
    )
    if fig_wi is not None:
        st.plotly_chart(fig_wi, use_container_width=True)
    else:
        comp_df = pd.DataFrame(
            {
                "Current File": [base_rev, base_cost, base_profit],
                label: [sim_rev, sim_cost, sim_profit],
            },
            index=["Money Coming In", "Total Spending", "Money Kept (Profit)"],
        )
        st.bar_chart(comp_df, height=320)


def build_verified_stats(
    cleaned_df: pd.DataFrame,
    totals: dict,
    health_score: float,
    outliers: list,
    recon_summary: Optional[Dict[str, Any]] = None,
) -> dict:
    series = extract_live_chart_series(cleaned_df)
    dup_count = (
        int(recon_summary.get("total_duplicate_rows", 0))
        if recon_summary
        else (int(cleaned_df.duplicated().sum()) if not cleaned_df.empty else 0)
    )
    return {
        "metadata": {
            "total_rows": int(len(cleaned_df)),
            "data_health_index": int(round(health_score)),
            "missing_cells": int(cleaned_df.isna().sum().sum()) if not cleaned_df.empty else 0,
            "duplicate_rows": dup_count,
            "anomaly_count": int(len(outliers)),
            "reconciliation": recon_summary or {},
        },
        "totals": {
            "total_revenue": float(totals.get("total_revenue", 0.0) or 0.0),
            "total_costs": float(totals.get("total_costs", 0.0) or 0.0),
            "net_profit": float(totals.get("net_profit", 0.0) or 0.0),
            "profit_margin": float(totals.get("profit_margin", 0.0) or 0.0),
            "cost_known": bool(float(totals.get("total_costs", 0.0) or 0.0) > 0),
        },
        "revenue_by_category": series["rev_by_cat"],
        "trend": {"points": series["trend_points"]},
        "anomalies": outliers[:5],
        "warnings": [],
    }


def request_ai_cfo_advisory(
    user_id: str,
    verified_stats: dict,
    saved_scenarios: list,
    currency: str = "₦",
    cash_on_hand: Optional[float] = None,
    deep_committee: bool = False,
) -> tuple[bool, str, Optional[Dict[str, Any]]]:
    backend_url = (
        get_config_value("BACKEND_URL")
        or get_config_value("BACKEND_API_URL")
        or get_config_value("FASTAPI_BACKEND_URL")
    ).rstrip("/")
    api_key = get_config_value("BACKEND_SECRET_KEY")

    if not backend_url or not api_key:
        return (
            False,
            "The AI CFO backend service is not connected yet. Please configure BACKEND_URL and BACKEND_SECRET_KEY in your environment settings and try again.",
            None,
        )

    endpoint = f"{backend_url}/api/ai-advisory"
    headers = {
        "Content-Type": "application/json",
        "X-API-Key": api_key,
        "X-User-Id": (user_id or "anonymous")[:64],
    }
    payload = {
        "verified_stats": verified_stats,
        "saved_scenarios": saved_scenarios or [],
        "currency": currency,
        "cash_on_hand": cash_on_hand,
        "deep_committee": bool(deep_committee),
    }

    try:
        resp = requests.post(endpoint, json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            data = resp.json() if resp.content else {}
            structured = data.get("structured_advisory") if isinstance(data.get("structured_advisory"), dict) else None
            advisory = (data.get("advisory") or "").strip()
            if structured or advisory:
                return True, advisory, structured
            return False, "The AI CFO backend returned an empty report. Please try running the audit again.", None
        if resp.status_code == 429:
            return (
                False,
                "You have reached the current AI advisory request limit for this period. Please wait a little while before requesting another report.",
                None,
            )
        if resp.status_code == 413:
            return (
                False,
                "Your dataset summary is too large for a single AI advisory request. Try uploading a smaller file or fewer rows.",
                None,
            )
        return (
            False,
            "We could not generate the AI CFO advisory right now due to a temporary backend service issue. Please try again shortly.",
            None,
        )
    except requests.Timeout:
        return (
            False,
            "The AI CFO backend took too long to respond. Please try again in a moment.",
            None,
        )
    except requests.RequestException:
        return (
            False,
            "Unable to reach the AI CFO backend service right now. Please confirm your backend URL is running and try again.",
            None,
        )
    except Exception:
        return (
            False,
            "Something went wrong while generating your AI CFO advisory. Please try again.",
            None,
        )


def render_structured_advisory(structured: Optional[Dict[str, Any]], fallback_text: str) -> None:
    if not structured:
        st.markdown(
            f"""
            <div class="finch-card">
                <span class="finch-badge-teal">CFO AUDIT BRIEF (PLAIN ENGLISH)</span>
                <div class="finch-muted">{fallback_text}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    verdict = structured.get("executive_verdict") or ""
    diagnosis = structured.get("margin_and_cash_diagnosis") or ""
    anomalies = structured.get("anomalies_and_red_flags") or []
    plan = structured.get("action_plan_30_60_90") or {}
    slides = structured.get("slide_talking_points") or []
    missing_flags = structured.get("missing_data_flags") or []

    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-teal">THE BIG PICTURE (PLAIN ENGLISH)</span>
            <div class="finch-muted">{verdict}</div>
        </div>
        <div class="finch-card">
            <span class="finch-badge-gold">MONEY KEPT & CASH HEALTH (WHAT THE NUMBERS MEAN)</span>
            <div class="finch-muted">{diagnosis}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if anomalies:
        bullets = "".join(f"<li>{item}</li>" for item in anomalies)
        st.markdown(
            f"""
            <div class="finch-card-gold">
                <span class="finch-badge-gold">UNUSUAL ENTRIES & WARNING SIGNS</span>
                <ul class="finch-muted" style="margin:0.25rem 0 0 1.1rem;">{bullets}</ul>
            </div>
            """,
            unsafe_allow_html=True,
        )

    c30, c60, c90 = st.columns(3)
    for col, title, key in [
        (c30, "NEXT 30 DAYS", "days_30"),
        (c60, "DAYS 31 TO 60", "days_60"),
        (c90, "DAYS 61 TO 90", "days_90"),
    ]:
        items = plan.get(key) or []
        lis = "".join(f"<li>{x}</li>" for x in items) if items else "<li>No specific items listed.</li>"
        with col:
            st.markdown(
                f"""
                <div class="finch-card">
                    <span class="finch-badge-teal">{title}</span>
                    <ul class="finch-muted" style="margin:0.25rem 0 0 1.1rem;">{lis}</ul>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if slides:
        slide_rows = "".join(
            f"<li><strong>{s.get('slide_title', 'Slide')}:</strong> {s.get('key_takeaway', '')}</li>"
            for s in slides if isinstance(s, dict)
        )
        if slide_rows:
            st.markdown(
                f"""
                <div class="finch-card">
                    <span class="finch-badge-teal">KEY POINTS FOR YOUR PRESENTATION</span>
                    <ul class="finch-muted" style="margin:0.25rem 0 0 1.1rem;">{slide_rows}</ul>
                </div>
                """,
                unsafe_allow_html=True,
            )

    if missing_flags:
        mf_bullets = "".join(f"<li>{m}</li>" for m in missing_flags)
        st.markdown(
            f"""
            <div class="finch-card-gold">
                <span class="finch-badge-gold">WHAT IS MISSING FROM YOUR SPREADSHEET</span>
                <ul class="finch-muted" style="margin:0.25rem 0 0 1.1rem;">{mf_bullets}</ul>
            </div>
            """,
            unsafe_allow_html=True,
        )


apply_finch_theme()
db_connected = init_db()

MASTER_ADMIN_EMAIL = "oebube025@gmail.com"
PAYMENT_GATEWAY_ENABLED = False
PLAN_PRICING = {"pro": "₦14,999 / mo", "enterprise": "₦99,000 / mo"}


def is_admin_account(db_email: str) -> bool:
    clean_email = (db_email or "").strip().lower()
    return bool(clean_email) and clean_email == MASTER_ADMIN_EMAIL.lower()


def resolve_user_tier_from_db(db_email: str, payment_verified: bool = False) -> str:
    clean_email = (db_email or "").strip().lower()
    if not clean_email:
        return "free"
    if is_admin_account(clean_email):
        if (get_user_tier(clean_email) or "").strip().lower() != "enterprise":
            update_user_tier(clean_email, "enterprise")
        return "enterprise"
    stored_tier = (get_user_tier(clean_email) or "free").strip().lower()
    if stored_tier in ("pro", "enterprise") and not (PAYMENT_GATEWAY_ENABLED and payment_verified):
        if stored_tier != "free":
            update_user_tier(clean_email, "free")
        return "free"
    return stored_tier if stored_tier in ("free", "pro", "enterprise") else "free"


def render_payment_required_prompt(target_tier: str, user_email: str, is_master_admin: bool) -> None:
    clean_tier = (target_tier or "pro").strip().lower()
    price_label = PLAN_PRICING.get(clean_tier, "Custom")
    if is_master_admin:
        st.markdown(
            f"""
            <div class="finch-card-gold">
                <span class="finch-badge-gold">MASTER ADMIN • ENTERPRISE ACTIVE</span>
                <div class="finch-muted">
                    Your database admin account is set to <strong style="color:{FINCH_GOLD};">ENTERPRISE</strong> with full access.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return
    st.markdown(
        f"""
        <div class="finch-card-gold">
            <span class="finch-badge-gold">PAYMENT REQUIRED • {price_label}</span>
            <div style="color:{FINCH_WHITE}; font-weight:700; font-size:1rem; margin-bottom:0.35rem;">
                Payment Required to Upgrade to {clean_tier.upper()}
            </div>
            <div class="finch-muted">
                All non-admin accounts must complete payment for <strong style="color:{FINCH_WHITE};">{clean_tier.upper()} ({price_label})</strong>
                before tier upgrades are unlocked.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


if "nav_state" not in st.session_state:
    st.session_state.nav_state = "splash"
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False
if "username" not in st.session_state:
    st.session_state.username = ""
if "user_email" not in st.session_state:
    st.session_state.user_email = ""
if "upgrade_prompt_tier" not in st.session_state:
    st.session_state.upgrade_prompt_tier = None
if "last_advisory_bundle" not in st.session_state:
    st.session_state.last_advisory_bundle = None
if "fp_preview_code" not in st.session_state:
    st.session_state.fp_preview_code = None

# --- 1. Splash ---
if st.session_state.nav_state == "splash":
    render_intro_block(mode="splash")
    st.markdown("<br>", unsafe_allow_html=True)
    col1, col2, col3 = st.columns([1, 1.3, 1])
    with col2:
        if st.button("🚀 Get Started / Enter Workspace", type="primary", use_container_width=True):
            st.session_state.nav_state = "auth"
            st.rerun()
    st.stop()

# --- 2A. Forgot Password (Tier-Agnostic + Account Existence Check + 6-Digit Code) ---
if not st.session_state.authenticated and st.session_state.nav_state == "forgot_password":
    render_intro_block(mode="banner")
    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-gold">ACCOUNT RECOVERY</span>
            <h2 style="margin:0.2rem 0 0.35rem 0;">Reset Your FINCH Password</h2>
            <div class="finch-muted">
                Enter your registered username or business email—no tier selection required.
                First request a 6-digit verification code, then enter the code and your new password.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if not db_connected:
        render_friendly_error(
            "DATABASE OFFLINE",
            "Database Connection Unavailable",
            "Password reset requires a live database connection.",
        )

    reset_lookup = st.text_input("Registered Username or Business Email", key="fp_lookup")

    if st.button("📩 Send 6-Digit Verification Code", key="fp_send_code"):
        if not db_connected:
            st.error("Database connection is unavailable.")
        else:
            ok_code, msg_code, preview_code = request_password_reset_code(reset_lookup, ttl_minutes=15)
            st.session_state.fp_preview_code = preview_code
            if ok_code:
                st.success(msg_code)
            else:
                st.error(msg_code)

    if st.session_state.fp_preview_code:
        st.info(
            f"Verification Code Preview (SMTP not configured): `{st.session_state.fp_preview_code}` "
            f"(valid for 15 minutes, single-use)"
        )

    verification_code = st.text_input("6-Digit Verification Code", max_chars=6, key="fp_code")
    new_pw = st.text_input("Create New Password", type="password", key="fp_new_pass")
    confirm_pw = st.text_input("Confirm New Password", type="password", key="fp_confirm_pass")

    col_save, col_back = st.columns([1.4, 1])
    with col_save:
        if st.button("💾 Verify Code & Save New Password", type="primary", use_container_width=True):
            if not reset_lookup.strip() or not verification_code.strip() or not new_pw or not confirm_pw:
                st.error("Please fill in your username/email, verification code, and both password fields.")
            elif len(new_pw) < 6:
                st.error("Choose a new password with at least 6 characters.")
            elif new_pw != confirm_pw:
                st.error("New password and confirmation do not match.")
            else:
                ok, msg = reset_user_password(reset_lookup, verification_code, new_pw)
                if ok:
                    st.session_state.fp_preview_code = None
                    st.success(msg)
                else:
                    st.error(msg)
    with col_back:
        if st.button("⬅️ Back to Sign In", use_container_width=True):
            st.session_state.fp_preview_code = None
            st.session_state.nav_state = "auth"
            st.rerun()
    st.stop()

# --- 2B. Auth Portal ---
if not st.session_state.authenticated:
    render_intro_block(mode="banner")
    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-teal">EXECUTIVE FINANCIAL SUITE</span>
            <h2 style="margin:0.2rem 0 0.3rem 0;">Welcome to <span class="finch-gold-text">FINCH</span></h2>
            <div class="finch-muted">
                Plain-English CFO audit briefs, multi-file reconciliation (CSV + Excel), duplicate detection,
                live claymorphic charts, what-if scenario modeling, and presentation slide decks.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if not db_connected:
        render_friendly_error("DATABASE OFFLINE", "Database Connection Unavailable", "Sign-in and registration require a live database connection.")

    tab_login, tab_signup = st.tabs(["🔑 Sign In", "📝 Create Account & Choose Tier"])
    with tab_login:
        st.subheader("Sign In to Your Workspace")
        login_input = st.text_input("Username or Email", key="login_user")
        login_pass = st.text_input("Password", type="password", key="login_pass")
        col_login_btn, col_forgot_btn = st.columns([1.2, 1])
        with col_login_btn:
            if st.button("Sign In", type="primary", use_container_width=True):
                if not login_input or not login_pass:
                    st.error("Please provide both username/email and password.")
                elif not db_connected:
                    st.error("Database connection is unavailable.")
                else:
                    verified_user = verify_user(login_input, login_pass)
                    if verified_user:
                        db_email = get_user_email(verified_user)
                        if not db_email:
                            st.error("Could not load your account email from the database.")
                        else:
                            resolve_user_tier_from_db(db_email)
                            st.session_state.authenticated = True
                            st.session_state.username = verified_user
                            st.session_state.user_email = db_email
                            st.session_state.nav_state = "app"
                            st.session_state.upgrade_prompt_tier = None
                            st.rerun()
                    else:
                        st.error("Invalid credentials.")
        with col_forgot_btn:
            if st.button("Forgot Password", use_container_width=True):
                st.session_state.fp_preview_code = None
                st.session_state.nav_state = "forgot_password"
                st.rerun()

    with tab_signup:
        st.subheader("Create a New Account & Select Your Tier")
        new_user = st.text_input("Choose Username", key="signup_user")
        new_email = st.text_input("Business Email", key="signup_email")
        new_pass = st.text_input("Choose Password", type="password", key="signup_pass")
        selected_tier = st.selectbox(
            "Select Subscription Tier",
            options=["free", "pro", "enterprise"],
            format_func=lambda x: {
                "free": "Free Tier (₦0 / mo) - 5 analyses/day",
                "pro": "Pro Tier (₦14,999 / mo) - Payment required to activate",
                "enterprise": "Enterprise Tier (₦99,000 / mo) - Payment required to activate",
            }[x],
        )
        if st.button("Register Account", type="primary"):
            if not new_user or not new_email or not new_pass:
                st.error("All fields are required.")
            elif "@" not in new_email:
                st.error("Please enter a valid email address.")
            elif not db_connected:
                st.error("Database connection is unavailable.")
            else:
                assigned_tier = "enterprise" if is_admin_account(new_email) else "free"
                created_ok, created_msg = create_user(new_user, new_email, new_pass, tier=assigned_tier)
                if created_ok:
                    st.success(created_msg)
                else:
                    st.error(created_msg)

    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("⬅️ Back to Welcome Splash"):
        st.session_state.nav_state = "splash"
        st.rerun()
    st.stop()

# --- 3. Authenticated Workspace ---
user_email = st.session_state.user_email
is_master_admin = is_admin_account(user_email)
user_tier = resolve_user_tier_from_db(user_email)

with st.sidebar:
    st.markdown("### <span class='finch-gold-text'>FINCH</span> Workspace", unsafe_allow_html=True)
    st.markdown(
        f"""
        <div class="finch-card">
            <div style="color:{FINCH_WHITE}; font-weight:700;">{st.session_state.username}</div>
            <div class="finch-muted" style="font-size:0.85rem; margin-bottom:0.5rem;">{user_email}</div>
            <span class="finch-badge-gold">{"MASTER ADMIN • ENTERPRISE" if is_master_admin else user_tier.upper() + " TIER"}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not is_master_admin and user_tier == "free":
        st.markdown(
            f"""
            <div class="finch-card">
                <div style="color:{FINCH_TEAL}; font-weight:700; margin-bottom:0.25rem;">Free Tier Allowance</div>
                <div class="finch-muted" style="font-size:0.85rem;">Includes <strong>5 analyses per day</strong>.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        col_p, col_e = st.columns(2)
        with col_p:
            if st.button("Upgrade to Pro", use_container_width=True):
                st.session_state.upgrade_prompt_tier = "pro"
        with col_e:
            if st.button("Upgrade to Enterprise", use_container_width=True):
                st.session_state.upgrade_prompt_tier = "enterprise"
        if st.session_state.upgrade_prompt_tier in ["pro", "enterprise"]:
            render_payment_required_prompt(st.session_state.upgrade_prompt_tier, user_email, is_master_admin)

    if st.button("🔒 Sign Out", use_container_width=True):
        st.session_state.authenticated = False
        st.session_state.username = ""
        st.session_state.user_email = ""
        st.session_state.upgrade_prompt_tier = None
        st.session_state.last_advisory_bundle = None
        st.session_state.fp_preview_code = None
        st.session_state.nav_state = "splash"
        st.rerun()

    st.markdown("---")
    st.markdown("### 📂 Upload Spreadsheets")
    uploaded_files = st.file_uploader(
        "Upload one or more CSV / Excel files",
        type=["csv", "xlsx", "xls"],
        accept_multiple_files=True,
        help="Upload a single file or mix multiple .csv and .xlsx/.xls files to compare and detect duplicates.",
    )
    auto_deduplicate = st.checkbox(
        "Remove detected duplicates from CFO KPIs & Charts",
        value=True,
        help="Prevents duplicate rows across CSV/Excel files from inflating revenue or expenses.",
    )

st.markdown(
    f"""
    <div class="finch-card">
        <span class="finch-badge-teal">PLAIN-ENGLISH CFO WORKSPACE</span>
        <h1 style="margin:0.15rem 0 0.3rem 0; font-size:1.85rem;">
            <span class="finch-gold-text">FINCH</span> Executive Financial Intelligence
        </h1>
        <div class="finch-muted">
            Upload one or multiple <strong>CSV and Excel</strong> files to automatically detect duplicate rows,
            reconcile numbers across files, and generate plain-English CFO briefs & claymorphic presentations.
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if not uploaded_files:
    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-gold">READY FOR UPLOAD</span>
            <div style="color:{FINCH_WHITE}; font-weight:700; font-size:1.05rem; margin-bottom:0.25rem;">
                Upload Financial Spreadsheets to Begin
            </div>
            <div class="finch-muted">
                Select one or multiple <code>.csv</code>, <code>.xlsx</code>, or <code>.xls</code> files in the sidebar
                to run duplicate detection, cross-file reconciliation, and CFO analysis.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.stop()

recon_result = reconcile_files(uploaded_files, deduplicate_for_analysis=auto_deduplicate)
for warn_msg in recon_result.get("warnings", []):
    st.warning(warn_msg)

if not recon_result.get("ok"):
    render_friendly_error(
        "FILE READ ISSUE",
        "Could Not Read Uploaded Files",
        "Please verify that your CSV or Excel files contain valid tabular rows.",
    )
    st.stop()

recon_summary = recon_result["summary"]
cleaned_df = clean_data(recon_result["reconciled_df"])
totals = extract_kpis(cleaned_df)
health_score = generate_health_score(cleaned_df)
outliers = detect_outliers(cleaned_df)

bundle_label = ", ".join(f.name for f in uploaded_files)
if len(bundle_label) > 80:
    bundle_label = f"{len(uploaded_files)} files ({uploaded_files[0].name} + {len(uploaded_files) - 1} more)"

tab_audit, tab_recon, tab_deck_whatif, tab_history = st.tabs([
    "📊 1. CFO Audit Brief & Live Charts",
    "🔍 2. Multi-File Reconciliation & Duplicates",
    "📈 3. What-If Scenarios & PowerPoint Deck",
    "📜 4. Past Audits",
])

with tab_audit:
    st.header("Plain-English Financial Audit Brief")
    st.caption(
        "Money Coming In = revenue/sales • Money Left Over = net profit after expenses • "
        "Share Kept = profit margin • Health Score = data completeness & cleanliness."
    )

    if recon_summary.get("total_duplicate_rows", 0) > 0:
        dup_total = recon_summary["total_duplicate_rows"]
        cross_dups = recon_summary["cross_file_duplicates"]
        within_dups = recon_summary["within_file_duplicates"]
        action_note = (
            "excluded from the KPI totals below so your numbers are not double-counted."
            if auto_deduplicate
            else "currently included in the KPI totals below (toggle in sidebar to remove)."
        )
        st.info(
            f"Duplicate Alert: Detected {dup_total} duplicate row(s) "
            f"({cross_dups} across files, {within_dups} within the same file). "
            f"Duplicates are {action_note} Inspect them in Tab 2."
        )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Money Coming In (Revenue)", f"₦{totals.get('total_revenue', 0):,.2f}")
    col2.metric("Money Left Over (Net Profit)", f"₦{totals.get('net_profit', 0):,.2f}")
    col3.metric("Share Kept (Profit Margin)", f"{totals.get('profit_margin', 0):.2f}%")
    col4.metric("Data Health Score", f"{health_score}/100")

    render_live_audit_charts(cleaned_df, totals)

    st.markdown("---")
    opt_c1, opt_c2 = st.columns([1.4, 1.6])
    with opt_c1:
        cash_input = st.number_input(
            "Cash in Bank Right Now (₦) — Optional",
            min_value=0.0,
            value=0.0,
            step=10000.0,
            help="Optional: enter cash on hand to check how long your cash lasts.",
        )
    with opt_c2:
        deep_committee = st.checkbox("3-Pass CFO Committee Review (uses 3x AI calls)", value=False)

    cash_to_send: Optional[float] = float(cash_input) if cash_input > 0 else None

    if st.button("🚀 Generate Detailed Plain-English CFO Brief", type="primary"):
        if not is_master_admin and user_tier == "free":
            if not check_and_increment_daily_usage(user_email, user_tier):
                render_friendly_error(
                    "DAILY LIMIT REACHED",
                    "Daily Free Limit Reached",
                    "You have used all 5 free analyses for today. Upgrade to Pro (₦14,999/mo) or Enterprise (₦99,000/mo) for unlimited uploads.",
                )
                st.stop()

        with st.spinner("Crunching your reconciled numbers and writing your plain-English CFO audit brief..."):
            verified_stats = build_verified_stats(
                cleaned_df,
                totals,
                health_score,
                outliers,
                recon_summary=recon_summary,
            )
            saved_scenarios = load_scenarios_db(st.session_state.username, bundle_label)
            ok, result_text, structured_data = request_ai_cfo_advisory(
                user_id=user_email or st.session_state.username,
                verified_stats=verified_stats,
                saved_scenarios=saved_scenarios,
                currency="₦",
                cash_on_hand=cash_to_send,
                deep_committee=deep_committee,
            )
            if ok:
                st.session_state.last_advisory_bundle = {
                    "file_name": bundle_label,
                    "fallback_text": result_text,
                    "structured": structured_data,
                    "cash_on_hand": cash_to_send,
                }
                st.success("CFO Audit Brief ready!")
                save_audit_history_db(user_email, "Executive Audit", bundle_label, totals, result_text)
            else:
                st.session_state.last_advisory_bundle = None
                render_friendly_error("ADVISORY NOTICE", "AI CFO Advisory Could Not Be Completed", result_text)

    bundle = st.session_state.get("last_advisory_bundle")
    if isinstance(bundle, dict) and bundle.get("file_name") == bundle_label:
        render_structured_advisory(bundle.get("structured"), bundle.get("fallback_text") or "")

with tab_recon:
    st.header("Multi-File Reconciliation & Duplicate Row Detection")
    st.caption(
        "Compares all uploaded CSV and Excel sheets simultaneously, normalizes headers and numbers, "
        "and separates unique transactions from duplicate or unmatched records."
    )

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Files / Sheets Loaded", f"{recon_summary['files_loaded']}")
    r2.metric("Total Raw Rows", f"{recon_summary['total_raw_rows']:,}")
    r3.metric(
        "Duplicate Rows Found",
        f"{recon_summary['total_duplicate_rows']:,}",
        f"{recon_summary['cross_file_duplicates']} cross-file",
    )
    r4.metric("Clean Unique Rows", f"{recon_summary['clean_unique_rows']:,}")

    if recon_summary.get("match_keys_used"):
        st.caption(f"Matching key fields used: `{', '.join(recon_summary['match_keys_used'])}`")

    st.subheader("Per-File Breakdown (CSV & Excel Comparison)")
    st.dataframe(recon_result["source_breakdown"], use_container_width=True, hide_index=True)

    duplicates_df: pd.DataFrame = recon_result["duplicates_df"]
    st.subheader(f"Detected Duplicate Rows ({len(duplicates_df)})")
    if not duplicates_df.empty:
        st.warning(
            f"Estimated monetary impact of duplicate rows ({recon_summary['primary_amount_col']}): "
            f"₦{recon_summary['duplicate_amount_impact']:,.2f}"
        )
        display_dup = duplicates_df.drop(columns=["_match_key"], errors="ignore")
        st.dataframe(display_dup, use_container_width=True, hide_index=True)
        st.download_button(
            label="📥 Download Duplicate Rows Report (.csv)",
            data=display_dup.to_csv(index=False).encode("utf-8"),
            file_name=f"FINCH_Duplicates_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )
    else:
        st.success("No duplicate rows were detected across your uploaded files.")

    if recon_summary.get("is_multi_file"):
        st.markdown("---")
        unmatched_df: pd.DataFrame = recon_result["unmatched_df"]
        matched_df: pd.DataFrame = recon_result["matched_df"]

        m_col1, m_col2 = st.columns(2)
        m_col1.metric("Cross-File Matched Rows", f"{len(matched_df):,}")
        m_col2.metric(
            "Single-File Unmatched Rows",
            f"{len(unmatched_df):,}",
            f"₦{recon_summary['unmatched_amount_impact']:,.2f}",
        )

        if not unmatched_df.empty:
            st.subheader("Records Appearing in Only One File (Unmatched Across Sources)")
            display_unmatched = unmatched_df.drop(columns=["_match_key"], errors="ignore")
            st.dataframe(display_unmatched, use_container_width=True, hide_index=True)
            st.download_button(
                label="📥 Download Unmatched Entries (.csv)",
                data=display_unmatched.to_csv(index=False).encode("utf-8"),
                file_name=f"FINCH_Unmatched_Entries_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
            )
    else:
        st.info("Upload two or more files (e.g., an Excel ledger and a CSV bank/POS export) in the sidebar to run cross-file matching.")

with tab_deck_whatif:
    st.header("What-If Scenarios & Presentation Deck Builder")
    st.write("Adjust 'what if' changes to money coming in and spending—with a live chart—before generating your PowerPoint deck.")

    s_col1, s_col2 = st.columns(2)
    with s_col1:
        rev_adj = st.slider("What if Money Coming In changes by (%)", -50, 100, 15)
    with s_col2:
        cost_adj = st.slider("What if Total Spending changes by (%)", -50, 100, -10)

    sim_res = run_simulation(totals, rev_adj, cost_adj)

    m_col1, m_col2, m_col3 = st.columns(3)
    m_col1.metric("What-If Money Coming In", f"₦{sim_res['revenue']:,.2f}", f"{rev_adj:+d}%")
    m_col2.metric("What-If Total Spending", f"₦{sim_res['costs']:,.2f}", f"{cost_adj:+d}%")
    m_col3.metric("What-If Money Kept", f"₦{sim_res['net_profit']:,.2f}", f"{sim_res['profit_margin']:.1f}% margin")

    render_live_what_if_chart(totals, sim_res, rev_adj, cost_adj)

    st.markdown("---")
    st.subheader("Export PowerPoint Presentation (.pptx)")

    if is_master_admin or user_tier in ["pro", "enterprise"]:
        if st.button("Generate & Download Executive PPTX", type="primary"):
            with st.spinner("Building PowerPoint presentation with static claymorphic charts..."):
                bundle = st.session_state.get("last_advisory_bundle") or {}
                structured = bundle.get("structured") if bundle.get("file_name") == bundle_label else {}
                series = extract_live_chart_series(cleaned_df)
                facts_payload = {
                    "totals": {
                        "total_revenue": totals.get("total_revenue", 0.0),
                        "total_costs": totals.get("total_costs", 0.0),
                        "net_profit": totals.get("net_profit", 0.0),
                        "profit_margin": totals.get("profit_margin", 0.0),
                        "cost_known": bool(float(totals.get("total_costs", 0.0) or 0.0) > 0),
                    },
                    "metadata": {
                        "data_health_index": int(round(health_score)),
                        "total_rows": int(len(cleaned_df)),
                        "missing_cells": int(cleaned_df.isna().sum().sum()) if not cleaned_df.empty else 0,
                        "duplicate_rows": int(recon_summary.get("total_duplicate_rows", 0)),
                        "anomaly_count": int(len(outliers)),
                    },
                    "revenue_by_category": series["rev_by_cat"],
                    "trend": {"points": series["trend_points"]},
                    "anomalies": outliers[:5],
                    "cash_on_hand": bundle.get("cash_on_hand") if bundle.get("file_name") == bundle_label else None,
                    "structured_advisory": structured or {},
                    "slide_talking_points": (structured or {}).get("slide_talking_points") or [],
                    "active_what_if": {
                        "label": f"What-If (Money In {rev_adj:+d}%, Spending {cost_adj:+d}%)",
                        "rev": sim_res.get("revenue", 0.0),
                        "cost": sim_res.get("costs", 0.0),
                        "profit": sim_res.get("net_profit", 0.0),
                        "margin": sim_res.get("profit_margin", 0.0),
                    },
                }
                deck_bytes = create_executive_deck(facts_payload, currency="₦", filename=bundle_label)
                st.download_button(
                    label="📥 Download .pptx Deck",
                    data=deck_bytes,
                    file_name=f"FINCH_Executive_Deck_{datetime.now().strftime('%Y%m%d')}.pptx",
                    mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )
    else:
        render_payment_required_prompt("pro", user_email, is_master_admin)

with tab_history:
    st.header("Past Audit History")
    history_records = load_user_history_db(user_email)
    if history_records:
        for rec in history_records:
            with st.expander(f"📁 {rec.get('file_name', 'Audit')} - {rec.get('timestamp', 'Recent')}"):
                st.write(f"**Money Coming In (Revenue):** ₦{rec.get('total_revenue', 0):,.2f}")
                st.write(f"**Money Left Over (Net Profit):** ₦{rec.get('net_profit', 0):,.2f}")
                st.write(f"**Share Kept (Profit Margin):** {rec.get('profit_margin', 0):,.2f}%")
                st.markdown(f"**Advisory:** {rec.get('advisory', 'N/A')}")
    else:
        st.info("No past audit history found for this account.")