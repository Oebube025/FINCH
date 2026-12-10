"""
App1.py - FINCH Spreadsheet Analyzer & Executive CFO Suite (Full Cinematic Splash & Phase 4 Backend)
"""
import os
from datetime import datetime
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
import requests
import streamlit as st

# Import modular backend functions
from analysis import clean_data, detect_outliers, extract_kpis, generate_health_score
from database import (
    check_and_increment_daily_usage,
    create_user,
    get_user_email,
    get_user_tier,
    init_db,
    load_scenarios_db,
    load_user_history_db,
    reset_user_password,
    save_audit_history_db,
    update_user_tier,
    verify_user,
)
from deck_builder import create_executive_deck
from finch_intro import show_finch_intro
from simulator import run_simulation

# FINCH Palette with #0B0F19 background
FINCH_BG = "#0B0F19"
FINCH_TEAL = "#0CA69F"
FINCH_GOLD = "#ECA953"
FINCH_WHITE = "#EBFFFF"

# Page Configuration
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


def apply_finch_theme():
    """Applies #0B0F19 background across the app and styles FINCH UI components."""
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
            [data-testid="stVerticalBlock"] > div:has(> div > [data-testid="stImage"]),
            .finch-intro-seamless,
            .finch-intro-seamless > div {{
                background-color: {FINCH_BG} !important;
            }}
            [data-testid="stImage"] img {{
                background-color: {FINCH_BG} !important;
                border-radius: 12px;
            }}
            h1, h2, h3, .finch-heading {{
                color: {FINCH_WHITE} !important;
                letter-spacing: -0.01em;
            }}
            .finch-gold-text {{
                color: {FINCH_GOLD} !important;
                font-weight: 700;
            }}
            .finch-teal-text {{
                color: {FINCH_TEAL} !important;
                font-weight: 600;
            }}
            .finch-muted {{
                color: rgba(235, 255, 255, 0.78);
                font-size: 0.95rem;
                line-height: 1.5;
            }}
            .finch-card {{
                background-color: {FINCH_BG};
                border: 1px solid rgba(12, 166, 159, 0.35);
                border-radius: 12px;
                padding: 1.15rem 1.25rem;
                margin-bottom: 1rem;
            }}
            .finch-card-gold {{
                background-color: {FINCH_BG};
                border: 1px solid rgba(236, 169, 83, 0.55);
                border-radius: 12px;
                padding: 1.1rem 1.25rem;
                margin-bottom: 1rem;
            }}
            .finch-badge-teal {{
                display: inline-block;
                background-color: rgba(12, 166, 159, 0.18);
                color: {FINCH_TEAL};
                border: 1px solid {FINCH_TEAL};
                border-radius: 999px;
                padding: 0.2rem 0.7rem;
                font-size: 0.78rem;
                font-weight: 600;
                margin-bottom: 0.5rem;
            }}
            .finch-badge-gold {{
                display: inline-block;
                background-color: rgba(236, 169, 83, 0.18);
                color: {FINCH_GOLD};
                border: 1px solid {FINCH_GOLD};
                border-radius: 999px;
                padding: 0.2rem 0.7rem;
                font-size: 0.78rem;
                font-weight: 600;
                margin-bottom: 0.5rem;
            }}
            [data-testid="stMetric"] {{
                background-color: {FINCH_BG};
                border: 1px solid rgba(12, 166, 159, 0.35);
                border-radius: 12px;
                padding: 0.85rem 1rem;
            }}
            [data-testid="stMetricLabel"] {{
                color: rgba(235, 255, 255, 0.80) !important;
            }}
            [data-testid="stMetricValue"] {{
                color: {FINCH_WHITE} !important;
            }}
            .stTextInput input, .stSelectbox div[data-baseweb="select"] > div {{
                background-color: {FINCH_BG} !important;
                color: {FINCH_WHITE} !important;
                border-color: rgba(12, 166, 159, 0.45) !important;
                border-radius: 8px !important;
            }}
            .stButton > button[kind="primary"] {{
                background-color: {FINCH_TEAL} !important;
                color: {FINCH_BG} !important;
                border: 1px solid {FINCH_TEAL} !important;
                font-weight: 700 !important;
                border-radius: 8px !important;
            }}
            .stButton > button[kind="primary"]:hover {{
                background-color: {FINCH_GOLD} !important;
                border-color: {FINCH_GOLD} !important;
                color: {FINCH_BG} !important;
            }}
            .stButton > button:not([kind="primary"]) {{
                background-color: {FINCH_BG} !important;
                color: {FINCH_WHITE} !important;
                border: 1px solid rgba(235, 255, 255, 0.35) !important;
                border-radius: 8px !important;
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


def render_intro_block(mode: str):
    """Renders show_finch_intro inside a container locked to #0B0F19."""
    st.markdown('<div class="finch-intro-seamless">', unsafe_allow_html=True)
    show_finch_intro(mode=mode, bg=FINCH_BG)
    st.markdown("</div>", unsafe_allow_html=True)


def render_friendly_error(badge_label: str, headline: str, description: str):
    """Displays a clean, non-technical error card without raw HTTP status codes."""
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


def build_verified_stats(cleaned_df: pd.DataFrame, totals: dict, health_score: float, outliers: list) -> dict:
    """Builds a clean summary payload (including trend & concentration when available) for the AI CFO backend."""
    cat_breakdown = {}
    num_cols = cleaned_df.select_dtypes(include=[np.number]).columns.tolist()
    for col in cleaned_df.columns:
        if cleaned_df[col].dtype == object:
            nunique = cleaned_df[col].nunique(dropna=True)
            if 1 < nunique <= 15 and num_cols:
                grouped = cleaned_df.groupby(col, dropna=True)[num_cols[0]].sum().sort_values(ascending=False)
                cat_breakdown = {str(k): float(v) for k, v in grouped.head(15).items()}
                break

    trend_points = []
    date_cols = [
        c for c in cleaned_df.columns
        if any(tok in c.lower() for tok in ("date", "month", "period", "week", "year"))
    ]
    if date_cols and num_cols:
        parsed_dates = pd.to_datetime(cleaned_df[date_cols[0]], errors="coerce")
        if parsed_dates.notna().sum() >= 2:
            t_df = cleaned_df.assign(_period=parsed_dates.dt.to_period("M").astype(str)).dropna(subset=["_period"])
            t_grouped = t_df.groupby("_period")[num_cols[0]].sum().sort_index()
            trend_points = [
                {"period": str(idx), "value": float(val)}
                for idx, val in t_grouped.tail(12).items()
            ]

    return {
        "metadata": {
            "total_rows": int(len(cleaned_df)),
            "data_health_index": int(round(health_score)),
            "missing_cells": int(cleaned_df.isna().sum().sum()) if not cleaned_df.empty else 0,
            "duplicate_rows": int(cleaned_df.duplicated().sum()) if not cleaned_df.empty else 0,
            "anomaly_count": int(len(outliers)),
        },
        "totals": {
            "total_revenue": float(totals.get("total_revenue", 0.0) or 0.0),
            "total_costs": float(totals.get("total_costs", 0.0) or 0.0),
            "net_profit": float(totals.get("net_profit", 0.0) or 0.0),
            "profit_margin": float(totals.get("profit_margin", 0.0) or 0.0),
            "cost_known": bool(float(totals.get("total_costs", 0.0) or 0.0) > 0),
        },
        "revenue_by_category": cat_breakdown,
        "trend": {"points": trend_points},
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
    """
    Calls the backend /api/ai-advisory endpoint and returns (success, fallback_markdown, structured_dict).
    Never exposes raw HTTP error codes like 429 to the end user.
    """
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


def render_structured_advisory(structured: Optional[Dict[str, Any]], fallback_text: str):
    """Renders structured CFO advisory cards cleanly, with fallback to plain advisory text."""
    if not structured:
        st.markdown(
            f"""
            <div class="finch-card">
                <span class="finch-badge-teal">CFO ADVISORY BRIEF</span>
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
            <span class="finch-badge-teal">EXECUTIVE VERDICT</span>
            <div class="finch-muted">{verdict}</div>
        </div>
        <div class="finch-card">
            <span class="finch-badge-gold">MARGIN & CASH DIAGNOSIS</span>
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
                <span class="finch-badge-gold">ANOMALIES & RED FLAGS</span>
                <ul class="finch-muted" style="margin:0.25rem 0 0 1.1rem;">{bullets}</ul>
            </div>
            """,
            unsafe_allow_html=True,
        )

    c30, c60, c90 = st.columns(3)
    for col, title, key in [
        (c30, "30-DAY PLAN", "days_30"),
        (c60, "60-DAY PLAN", "days_60"),
        (c90, "90-DAY PLAN", "days_90"),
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
                    <span class="finch-badge-teal">BOARD & DECK TALKING POINTS</span>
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
                <span class="finch-badge-gold">MISSING DATA FLAGS</span>
                <ul class="finch-muted" style="margin:0.25rem 0 0 1.1rem;">{mf_bullets}</ul>
            </div>
            """,
            unsafe_allow_html=True,
        )


apply_finch_theme()

# Initialize database connection
db_connected = init_db()

# Master Admin & Payment Gating Configuration
MASTER_ADMIN_EMAIL = "oebube025@gmail.com"
PAYMENT_GATEWAY_ENABLED = False  # Keep False until payment verification is active

PLAN_PRICING = {
    "pro": "₦14,999 / mo",
    "enterprise": "₦99,000 / mo",
}


def is_admin_account(db_email: str) -> bool:
    """Checks only the database-backed account email against the master admin account."""
    clean_email = (db_email or "").strip().lower()
    return bool(clean_email) and clean_email == MASTER_ADMIN_EMAIL.lower()


def resolve_user_tier_from_db(db_email: str, payment_verified: bool = False) -> str:
    """
    Syncs and resolves tier from the database account:
    - Master admin account is automatically enterprise.
    - Non-admin accounts remain on free unless payment is verified.
    """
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


def render_payment_required_prompt(target_tier: str, user_email: str, is_master_admin: bool):
    """
    Requires payment for every non-admin account before upgrading tiers.
    """
    clean_tier = (target_tier or "pro").strip().lower()
    price_label = PLAN_PRICING.get(clean_tier, "Custom")

    if is_master_admin:
        st.markdown(
            f"""
            <div class="finch-card-gold">
                <span class="finch-badge-gold">MASTER ADMIN • ENTERPRISE ACTIVE</span>
                <div class="finch-muted">
                    Your database admin account is set to <strong style="color:{FINCH_GOLD};">ENTERPRISE</strong>
                    with full access.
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


# Initialize Session State Machine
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

# --- 1. Cinematic Splash Screen State ---
if st.session_state.nav_state == "splash":
    render_intro_block(mode="splash")
    st.markdown("<br>", unsafe_allow_html=True)
    col1, col2, col3 = st.columns([1, 1.3, 1])
    with col2:
        if st.button("🚀 Get Started / Enter Workspace", type="primary", use_container_width=True):
            st.session_state.nav_state = "auth"
            st.rerun()
    st.stop()

# --- 2A. Dedicated Forgot Password Page State ---
if not st.session_state.authenticated and st.session_state.nav_state == "forgot_password":
    render_intro_block(mode="banner")

    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-gold">ACCOUNT RECOVERY</span>
            <h2 style="margin:0.2rem 0 0.35rem 0;">Reset Your FINCH Password</h2>
            <div class="finch-muted">
                Verify your account details, create a new password, and confirm it. Your updated
                password hash is saved to the database immediately.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not db_connected:
        render_friendly_error(
            "DATABASE OFFLINE",
            "Database Connection Unavailable",
            "Password reset requires a live database connection. Please check your database configuration and try again."
        )

    reset_lookup = st.text_input("Registered Username or Business Email", key="fp_lookup")
    reset_tier = st.selectbox(
        "Confirm Account Tier",
        options=["free", "pro", "enterprise"],
        format_func=lambda x: {
            "free": "Free Tier",
            "pro": "Pro Tier",
            "enterprise": "Enterprise Tier"
        }[x],
        key="fp_tier",
    )
    new_pw = st.text_input("Create New Password", type="password", key="fp_new_pass")
    confirm_pw = st.text_input("Confirm New Password", type="password", key="fp_confirm_pass")

    col_save, col_back = st.columns([1.4, 1])
    with col_save:
        if st.button("💾 Save New Password", type="primary", use_container_width=True):
            if not reset_lookup.strip() or not new_pw or not confirm_pw:
                st.error("Please fill in your username/email and both password fields.")
            elif len(new_pw) < 6:
                st.error("Choose a new password with at least 6 characters.")
            elif new_pw != confirm_pw:
                st.error("New password and confirmation do not match.")
            else:
                ok, msg = reset_user_password(reset_lookup, new_pw, expected_tier=reset_tier)
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)

    with col_back:
        if st.button("⬅️ Back to Sign In", use_container_width=True):
            st.session_state.nav_state = "auth"
            st.rerun()

    st.stop()

# --- 2B. Authentication & Tier Selection Portal State ---
if not st.session_state.authenticated:
    render_intro_block(mode="banner")

    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-teal">EXECUTIVE FINANCIAL SUITE</span>
            <h2 style="margin:0.2rem 0 0.3rem 0;">Welcome to <span class="finch-gold-text">FINCH</span></h2>
            <div class="finch-muted">
                Spreadsheet diagnostics, fractional CFO advisory, scenario modeling, and executive
                slide decks in one focused workspace.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not db_connected:
        render_friendly_error(
            "DATABASE OFFLINE",
            "Database Connection Unavailable",
            "Sign-in, registration, and password reset require a live database connection."
        )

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
                    st.error("Database connection is unavailable. Please try again once connected.")
                else:
                    verified_user = verify_user(login_input, login_pass)
                    if verified_user:
                        db_email = get_user_email(verified_user)
                        if not db_email:
                            st.error("Could not load your account email from the database. Please contact support.")
                        else:
                            resolve_user_tier_from_db(db_email)
                            st.session_state.authenticated = True
                            st.session_state.username = verified_user
                            st.session_state.user_email = db_email
                            st.session_state.nav_state = "app"
                            st.session_state.upgrade_prompt_tier = None
                            st.success(f"Welcome back, {verified_user}!")
                            st.rerun()
                    else:
                        st.error("Invalid credentials. Please check your username/email or password.")

        with col_forgot_btn:
            if st.button("Forgot Password", use_container_width=True):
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
                "enterprise": "Enterprise Tier (₦99,000 / mo) - Payment required to activate"
            }[x],
        )

        st.caption("All new non-admin accounts start on the Free Tier until subscription payment is completed.")

        if st.button("Register Account", type="primary"):
            if not new_user or not new_email or not new_pass:
                st.error("All fields are required to register.")
            elif "@" not in new_email:
                st.error("Please enter a valid email address.")
            elif not db_connected:
                st.error("Database connection is unavailable. Please try again once connected.")
            else:
                assigned_tier = "enterprise" if is_admin_account(new_email) else "free"
                success = create_user(new_user, new_email, new_pass, tier=assigned_tier)
                if success:
                    if selected_tier in ["pro", "enterprise"] and not is_admin_account(new_email):
                        st.success(
                            "Account created on the **Free Tier**! "
                            f"Upgrading to **{selected_tier.upper()}** requires payment before activation."
                        )
                    else:
                        st.success("Account created successfully! You can now sign in using the 'Sign In' tab.")
                else:
                    st.error("Registration failed. Username or email may already be taken, or the database is unreachable.")

    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("⬅️ Back to Welcome Splash"):
        st.session_state.nav_state = "splash"
        st.rerun()

    st.stop()

# --- 3. Authenticated Dashboard Experience ---
user_email = st.session_state.user_email
is_master_admin = is_admin_account(user_email)
user_tier = resolve_user_tier_from_db(user_email)

# Sidebar Workspace Controls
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
            render_payment_required_prompt(
                st.session_state.upgrade_prompt_tier,
                user_email,
                is_master_admin,
            )

    if st.button("🔒 Sign Out", use_container_width=True):
        st.session_state.authenticated = False
        st.session_state.username = ""
        st.session_state.user_email = ""
        st.session_state.upgrade_prompt_tier = None
        st.session_state.last_advisory_bundle = None
        st.session_state.nav_state = "splash"
        st.rerun()

    st.markdown("---")
    st.markdown("### 📂 Upload Spreadsheet")
    uploaded_file = st.file_uploader("Upload CSV or Excel file", type=["csv", "xlsx", "xls"])

# Main Dashboard View
st.markdown(
    f"""
    <div class="finch-card">
        <span class="finch-badge-teal">FRACTIONAL CFO WORKSPACE</span>
        <h1 style="margin:0.15rem 0 0.3rem 0; font-size:1.85rem;">
            <span class="finch-gold-text">FINCH</span> Executive Financial Intelligence
        </h1>
        <div class="finch-muted">
            Clean spreadsheets, review core margins, simulate revenue and cost shifts, export executive
            slides, and track past audits.
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if not uploaded_file:
    st.markdown(
        f"""
        <div class="finch-card">
            <span class="finch-badge-gold">READY FOR UPLOAD</span>
            <div style="color:{FINCH_WHITE}; font-weight:700; font-size:1.05rem; margin-bottom:0.25rem;">
                Upload a Financial Spreadsheet to Begin
            </div>
            <div class="finch-muted">
                Use the file uploader in the sidebar to load a <code>.csv</code> or <code>.xlsx</code> file
                and generate your financial audit, scenario forecast, and presentation deck.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.stop()

# Load and process data
try:
    if uploaded_file.name.endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    else:
        df = pd.read_excel(uploaded_file)
except Exception as e:
    render_friendly_error(
        "FILE READ ISSUE",
        "Could Not Read Your Spreadsheet",
        f"Please check that your file is a valid CSV or Excel spreadsheet. ({e})"
    )
    st.stop()

cleaned_df = clean_data(df)
totals = extract_kpis(cleaned_df)
health_score = generate_health_score(cleaned_df)
outliers = detect_outliers(cleaned_df)

# Navigation Tabs
tab_audit, tab_simulator, tab_deck, tab_history = st.tabs([
    "📊 Financial Audit & AI Advisor",
    "🧮 What-If Simulator",
    "📈 Executive PPTX Deck",
    "📜 Audit History",
])

with tab_audit:
    st.header("Executive Financial Health & Advisory")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Revenue", f"₦{totals.get('total_revenue', 0):,.2f}")
    col2.metric("Net Profit", f"₦{totals.get('net_profit', 0):,.2f}")
    col3.metric("Profit Margin", f"{totals.get('profit_margin', 0):.2f}%")
    col4.metric("Health Score", f"{health_score}/100")

    opt_c1, opt_c2 = st.columns([1.4, 1.6])
    with opt_c1:
        cash_input = st.number_input(
            "Optional Cash on Hand (₦) for Runway",
            min_value=0.0,
            value=0.0,
            step=10000.0,
            help="Leave at 0 if cash balance is not tracked; missing cash is explicitly flagged.",
        )
    with opt_c2:
        deep_committee = st.checkbox(
            "Deep 3-Pass CFO Committee Mode (uses 3x API calls)",
            value=False,
            help="Off by default to stay well inside free/trial API call limits.",
        )

    cash_to_send: Optional[float] = float(cash_input) if cash_input > 0 else None

    st.markdown("---")

    if st.button("🚀 Run AI CFO Advisory Audit", type="primary"):
        if not is_master_admin and user_tier == "free":
            allowed = check_and_increment_daily_usage(user_email, user_tier)
            if not allowed:
                render_friendly_error(
                    "DAILY LIMIT REACHED",
                    "Daily Free Limit Reached",
                    "You have used all 5 free analyses for today. Upgrade to Pro (₦14,999/mo) or Enterprise (₦99,000/mo) for unlimited uploads, or come back tomorrow for 5 fresh free uses."
                )

                with st.expander("⭐ Upgrade Your Account", expanded=True):
                    st.write("Unlock unlimited executive insights, scenario modeling, and full PowerPoint deck generators.")
                    c1, c2 = st.columns(2)
                    with c1:
                        if st.button("Select Pro (₦14,999/mo)", use_container_width=True):
                            st.session_state.upgrade_prompt_tier = "pro"
                    with c2:
                        if st.button("Select Enterprise (₦99,000/mo)", use_container_width=True):
                            st.session_state.upgrade_prompt_tier = "enterprise"

                    if st.session_state.upgrade_prompt_tier in ["pro", "enterprise"]:
                        render_payment_required_prompt(
                            st.session_state.upgrade_prompt_tier,
                            user_email,
                            is_master_admin,
                        )
                st.stop()

        with st.spinner("Computing deterministic KPIs and generating fractional CFO brief..."):
            verified_stats = build_verified_stats(cleaned_df, totals, health_score, outliers)
            saved_scenarios = load_scenarios_db(st.session_state.username, uploaded_file.name)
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
                    "file_name": uploaded_file.name,
                    "fallback_text": result_text,
                    "structured": structured_data,
                    "cash_on_hand": cash_to_send,
                }
                st.success("Audit complete!")
                save_audit_history_db(user_email, "Executive Audit", uploaded_file.name, totals, result_text)
            else:
                st.session_state.last_advisory_bundle = None
                render_friendly_error(
                    "ADVISORY NOTICE",
                    "AI CFO Advisory Could Not Be Completed",
                    result_text,
                )

    bundle = st.session_state.get("last_advisory_bundle")
    if isinstance(bundle, dict) and bundle.get("file_name") == uploaded_file.name:
        render_structured_advisory(bundle.get("structured"), bundle.get("fallback_text") or "")

with tab_simulator:
    st.header("What-If Scenario Simulator")
    st.write("Test revenue and cost adjustments to forecast future margins.")

    rev_adj = st.slider("Revenue Adjustment (%)", -50, 50, 10)
    cost_adj = st.slider("Cost Adjustment (%)", -50, 50, -5)

    sim_res = run_simulation(totals, rev_adj, cost_adj)

    col_a, col_b, col_c = st.columns(3)
    col_a.metric("Simulated Revenue", f"₦{sim_res['revenue']:,.2f}", f"{rev_adj}%")
    col_b.metric("Simulated Costs", f"₦{sim_res['costs']:,.2f}", f"{cost_adj}%")
    col_c.metric("Simulated Net Profit", f"₦{sim_res['net_profit']:,.2f}", f"{sim_res['profit_margin']:.1f}%")

with tab_deck:
    st.header("12-Slide Executive PowerPoint Deck Generator")

    if is_master_admin or user_tier in ["pro", "enterprise"]:
        st.write("Generate a board-ready executive presentation deck complete with native charts and metrics.")
        if st.button("Generate & Download Executive PPTX"):
            with st.spinner("Building executive presentation..."):
                bundle = st.session_state.get("last_advisory_bundle") or {}
                structured = bundle.get("structured") if bundle.get("file_name") == uploaded_file.name else {}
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
                        "duplicate_rows": int(cleaned_df.duplicated().sum()) if not cleaned_df.empty else 0,
                        "anomaly_count": int(len(outliers)),
                    },
                    "revenue_by_category": {},
                    "trend": {"points": []},
                    "anomalies": outliers[:5],
                    "cash_on_hand": bundle.get("cash_on_hand") if bundle.get("file_name") == uploaded_file.name else None,
                    "structured_advisory": structured or {},
                    "slide_talking_points": (structured or {}).get("slide_talking_points") or [],
                }
                deck_bytes = create_executive_deck(
                    facts_payload,
                    currency="₦",
                    filename=uploaded_file.name,
                )
                st.download_button(
                    label="📥 Download .pptx Deck",
                    data=deck_bytes,
                    file_name=f"FINCH_Executive_Deck_{datetime.now().strftime('%Y%m%d')}.pptx",
                    mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )
    else:
        st.markdown(
            f"""
            <div class="finch-card-gold">
                <span class="finch-badge-gold">PRO & ENTERPRISE FEATURE</span>
                <div style="color:{FINCH_WHITE}; font-weight:700; font-size:1rem; margin-bottom:0.25rem;">
                    Executive PPTX Deck Generator Is Locked on the Free Tier
                </div>
                <div class="finch-muted">
                    Payment is required to upgrade to <strong>Pro (₦14,999/mo)</strong> or <strong>Enterprise (₦99,000/mo)</strong>
                    and unlock 12-slide board presentation exports.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        c_pro, c_ent = st.columns(2)
        with c_pro:
            if st.button("Upgrade to Pro (₦14,999/mo)", use_container_width=True):
                st.session_state.upgrade_prompt_tier = "pro"
        with c_ent:
            if st.button("Upgrade to Enterprise (₦99,000/mo)", use_container_width=True):
                st.session_state.upgrade_prompt_tier = "enterprise"

        if st.session_state.upgrade_prompt_tier in ["pro", "enterprise"]:
            render_payment_required_prompt(
                st.session_state.upgrade_prompt_tier,
                user_email,
                is_master_admin,
            )

with tab_history:
    st.header("Past Audit History")
    history_records = load_user_history_db(user_email)
    if history_records:
        for rec in history_records:
            with st.expander(f"📁 {rec.get('file_name', 'Audit')} - {rec.get('timestamp', 'Recent')}"):
                st.write(f"**Total Revenue:** ₦{rec.get('total_revenue', 0):,.2f}")
                st.write(f"**Net Profit:** ₦{rec.get('net_profit', 0):,.2f}")
                st.write(f"**Profit Margin:** {rec.get('profit_margin', 0):,.2f}%")
                st.markdown(f"**Advisory:** {rec.get('advisory', 'N/A')}")
    else:
        st.info("No past audit history found for this account.")