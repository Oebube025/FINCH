"""
App1.py - FINCH Streamlit Frontend
Palette: #0B0F19 / #111827 / #0CA69F / #ECA953 / #EBFFFF
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import streamlit as st

from analysis import detect_column_roles, extract_kpis, make_json_safe
from charts_builder import build_plotly_category_chart, build_plotly_trend_chart, build_what_if_png
from cfo_engine import payload_digest
from database import (
    commit_daily_quota,
    create_user,
    get_config_value,
    get_daily_usage_count,
    get_or_create_google_user,
    init_db,
    is_verified_admin,
    load_scenarios_db,
    load_user_history_db,
    refund_daily_quota,
    request_password_reset_code,
    reserve_daily_quota,
    reset_user_password,
    resolve_user_tier_from_db,
    save_audit_history_db,
    save_scenario_db,
    verify_signup_email_code,
    verify_user,
)
from deck_builder import create_executive_deck
from finch_intro import show_finch_intro
from reconciler import load_uploaded_files, reconcile_files
from simulator import run_simulation

logger = logging.getLogger("finch.app")
logging.basicConfig(level=logging.INFO)

st.set_page_config(
    page_title="FINCH — Executive Financial Intelligence",
    page_icon="🐦",
    layout="wide",
)

FINCH_STYLES = """
<style>
    .stApp {
        background-color: #0B0F19;
        color: #EBFFFF;
    }
    .finch-card {
        background: #111827;
        border: 1px solid rgba(12, 166, 159, 0.28);
        border-radius: 14px;
        padding: 16px 18px;
        margin-bottom: 12px;
        box-shadow: 0 8px 20px rgba(0, 0, 0, 0.35);
    }
    .finch-kpi-label {
        color: #94A3B8;
        font-size: 0.82rem;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .finch-kpi-value {
        color: #EBFFFF;
        font-size: 1.45rem;
        font-weight: 700;
        margin-top: 4px;
    }
    .finch-badge-gold {
        display: inline-block;
        background: rgba(236, 169, 83, 0.16);
        color: #ECA953;
        border: 1px solid rgba(236, 169, 83, 0.45);
        border-radius: 999px;
        padding: 2px 10px;
        font-size: 0.78rem;
        font-weight: 600;
    }
</style>
"""
st.markdown(FINCH_STYLES, unsafe_allow_html=True)


@st.cache_resource
def _cached_init_db() -> bool:
    init_db()
    return True


_cached_init_db()


def _oauth_secret() -> str:
    sec = get_config_value("OAUTH_STATE_SECRET") or get_config_value("BACKEND_SECRET_KEY")
    if not sec:
        raise RuntimeError("OAUTH_STATE_SECRET or BACKEND_SECRET_KEY must be configured.")
    return sec


def _sign_oauth_state() -> str:
    nonce = secrets.token_urlsafe(16)
    ts = str(int(time.time()))
    msg = f"{nonce}.{ts}".encode("utf-8")
    sig = hmac.new(_oauth_secret().encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{nonce}.{ts}.{sig}"


def _verify_oauth_state(state_token: str, max_age_sec: int = 600) -> bool:
    parts = (state_token or "").split(".")
    if len(parts) != 3:
        return False
    nonce, ts_str, sig = parts
    if not nonce or not ts_str.isdigit():
        return False
    ts = int(ts_str)
    if abs(int(time.time()) - ts) > max_age_sec:
        return False
    msg = f"{nonce}.{ts_str}".encode("utf-8")
    expected_sig = hmac.new(_oauth_secret().encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected_sig)


def build_google_auth_url() -> Optional[str]:
    client_id = get_config_value("GOOGLE_CLIENT_ID")
    redirect_uri = get_config_value("GOOGLE_REDIRECT_URI")
    if not client_id or not redirect_uri:
        return None
    state = _sign_oauth_state()
    scope = "openid%20email%20profile"
    return (
        "https://accounts.google.com/o/oauth2/v2/auth"
        f"?client_id={client_id}&redirect_uri={redirect_uri}"
        f"&response_type=code&scope={scope}&state={state}&access_type=offline&prompt=consent"
    )


def _handle_google_callback() -> None:
    params = st.query_params
    code = params.get("code")
    state = params.get("state")
    if not code:
        return
    if not _verify_oauth_state(str(state or "")):
        st.warning("Google sign-in state expired or could not be verified. Please try again.")
        return

    client_id = get_config_value("GOOGLE_CLIENT_ID")
    client_secret = get_config_value("GOOGLE_CLIENT_SECRET")
    redirect_uri = get_config_value("GOOGLE_REDIRECT_URI")
    if not client_id or not client_secret or not redirect_uri:
        st.error("Google OAuth client settings are incomplete.")
        return

    try:
        tok_resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=15,
        )
        tok_resp.raise_for_status()
        access_token = tok_resp.json().get("access_token")
        userinfo_resp = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        userinfo_resp.raise_for_status()
        info = userinfo_resp.json()
        email_verified_google = bool(info.get("email_verified", False))
        email = str(info.get("email") or "").strip().lower()
        sub = str(info.get("sub") or "").strip()
        if not email_verified_google or not email or not sub:
            st.error("Google account email is not verified.")
            return

        ok, msg, user_row = get_or_create_google_user(email=email, google_sub=sub, name=str(info.get("name") or ""))
        if not ok or not user_row:
            st.error(html.escape(msg))
            return

        tier = resolve_user_tier_from_db(email)
        st.session_state["auth_user"] = {
            "email": email,
            "username": user_row.get("username") or email.split("@")[0],
            "email_verified": True,
            "auth_provider": "google",
        }
        st.session_state["cached_tier"] = tier
        st.query_params.clear()
        st.rerun()
    except Exception as exc:
        logger.error("Google OAuth callback error: %s", exc)
        st.error("Unable to complete Google sign-in.")


@st.cache_data(show_spinner=False)
def _cached_reconcile_and_kpis(
    file_blobs: List[Tuple[str, bytes]],
    remove_within_file_dups: bool,
    currency: str,
    cash_on_hand: Optional[float],
    overrides_json: str,
) -> Dict[str, Any]:
    class _BytesFile:
        def __init__(self, fname: str, content: bytes) -> None:
            self.name = fname
            self._content = content

        def getvalue(self) -> bytes:
            return self._content

    loaded = load_uploaded_files([_BytesFile(n, b) for n, b in file_blobs])
    recon = reconcile_files(loaded, remove_within_file_dups=remove_within_file_dups)
    overrides = json.loads(overrides_json) if overrides_json else {}
    kpis = extract_kpis(
        recon["reconciled_df"],
        column_overrides=overrides,
        cash_on_hand=cash_on_hand,
        duplicate_rows=recon["summary"]["total_duplicate_rows"],
        reconciliation_summary=recon["summary"],
    )
    return {
        "recon": recon,
        "kpis": kpis,
    }


def extract_live_chart_series(
    df: pd.DataFrame,
    kpis: Dict[str, Any],
) -> Dict[str, Any]:
    role_info = kpis.get("role_detection") or detect_column_roles(df)
    rev_col = role_info.get("revenue_column")
    cost_col = role_info.get("cost_column")
    profit_col = role_info.get("profit_column")
    cat_col = role_info.get("category_column")
    date_col = role_info.get("date_column")

    agg_cols: List[str] = []
    for c in (rev_col, cost_col, profit_col):
        if c and c in df.columns and c not in agg_cols:
            agg_cols.append(c)

    return {
        "category_series": kpis.get("revenue_by_category") or {},
        "trend_points": (kpis.get("trend") or {}).get("points") or [],
        "agg_columns": agg_cols,
        "date_column": date_col,
        "category_column": cat_col,
    }


def _render_auth_screen() -> None:
    show_finch_intro(mode="splash")
    google_url = build_google_auth_url()
    if google_url:
        st.link_button("Continue with Google", google_url, width="stretch")

    tab_login, tab_signup, tab_verify, tab_reset = st.tabs(["Sign In", "Create Account", "Verify Email", "Reset Password"])

    with tab_login:
        ident = st.text_input("Email or Username", key="login_ident")
        pw = st.text_input("Password", type="password", key="login_pw")
        if st.button("Sign In", key="btn_signin", width="stretch"):
            ok, user = verify_user(ident, pw, session_key=st.session_state.setdefault("sid", secrets.token_hex(8)))
            if not ok or not user:
                st.error("Invalid credentials.")
            else:
                email = str(user["email"]).lower()
                st.session_state["auth_user"] = {
                    "email": email,
                    "username": user.get("username") or email.split("@")[0],
                    "email_verified": bool(user.get("email_verified", False)),
                    "auth_provider": str(user.get("auth_provider") or "local"),
                }
                st.session_state["cached_tier"] = resolve_user_tier_from_db(email)
                st.rerun()

    with tab_signup:
        s_email = st.text_input("Email Address", key="su_email")
        s_user = st.text_input("Username (a-z, 0-9, _, 3-24 chars)", key="su_user")
        s_pw = st.text_input("Password (min 10 characters)", type="password", key="su_pw")
        st.caption("New accounts start on the Free tier and require email verification.")
        if st.button("Create Free Account", key="btn_signup", width="stretch"):
            ok, msg, dev_code = create_user(s_email, s_user, s_pw)
            if ok:
                st.success(msg)
                if dev_code:
                    st.info(f"Development verification code: {html.escape(dev_code)}")
            else:
                st.error(msg)

    with tab_verify:
        v_email = st.text_input("Account Email", key="ve_email")
        v_code = st.text_input("6-Digit Verification Code", key="ve_code")
        if st.button("Verify Email", key="btn_verify_email", width="stretch"):
            ok, msg = verify_signup_email_code(v_email, v_code)
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    with tab_reset:
        r_email = st.text_input("Account Email", key="rs_email")
        if st.button("Request Reset Code", key="btn_req_reset"):
            ok, msg, preview = request_password_reset_code(r_email, client_key=st.session_state.setdefault("sid", secrets.token_hex(8)))
            st.info(msg)
            if preview:
                st.caption(f"Preview code: {html.escape(preview)}")
        r_code = st.text_input("Reset Code", key="rs_code")
        r_new_pw = st.text_input("New Password (min 10 characters)", type="password", key="rs_new_pw")
        if st.button("Update Password", key="btn_do_reset", width="stretch"):
            ok, msg = reset_user_password(r_email, r_code, r_new_pw)
            if ok:
                st.success(msg)
            else:
                st.error(msg)


def _request_ai_cfo(
    verified_stats: Dict[str, Any],
    saved_scenarios: List[Dict[str, Any]],
    currency: str,
    cash_on_hand: Optional[float],
    deep_committee: bool,
    user_email: str,
) -> Dict[str, Any]:
    backend_url = (get_config_value("BACKEND_API_URL") or get_config_value("BACKEND_URL") or "").rstrip("/")
    api_key = get_config_value("BACKEND_SECRET_KEY") or ""
    if not backend_url or not api_key:
        return {
            "advisory": "AI CFO backend is not configured. Using local summary.",
            "advisory_text": "AI CFO backend is not configured. Using local summary.",
            "structured_advisory": {},
            "ai_generated": False,
            "status_note": "Backend URL or API key missing",
        }

    payload = make_json_safe({
        "verified_stats": {k: v for k, v in verified_stats.items() if k != "cleaned_df"},
        "saved_scenarios": saved_scenarios,
        "currency": currency,
        "cash_on_hand": cash_on_hand,
        "deep_committee": deep_committee,
    })

    try:
        resp = requests.post(
            f"{backend_url}/api/ai-advisory",
            json=payload,
            headers={"X-API-Key": api_key, "X-User-Id": user_email},
            timeout=45,
        )
        if resp.status_code == 429:
            return {
                "advisory": "Rate limit reached. Please wait a moment and try again.",
                "advisory_text": "Rate limit reached. Please wait a moment and try again.",
                "structured_advisory": {},
                "ai_generated": False,
                "status_note": "Rate limit reached (429)",
            }
        resp.raise_for_status()
        data = resp.json()
        adv_txt = str(data.get("advisory_text") or data.get("advisory") or "").strip() or "No summary returned."
        return {
            "advisory": adv_txt,
            "advisory_text": adv_txt,
            "structured_advisory": data.get("structured_advisory") or {},
            "ai_generated": bool(data.get("ai_generated", False)),
            "status_note": str(data.get("status_note") or ""),
        }
    except Exception as exc:
        logger.error("AI CFO request failed: %s", exc)
        return {
            "advisory": "AI service is currently unavailable; displaying local summary.",
            "advisory_text": "AI service is currently unavailable; displaying local summary.",
            "structured_advisory": {},
            "ai_generated": False,
            "status_note": "AI service unavailable",
        }


def main() -> None:
    _handle_google_callback()

    if "auth_user" not in st.session_state:
        _render_auth_screen()
        return

    auth_user = st.session_state["auth_user"]
    user_email = str(auth_user["email"]).lower()
    username = str(auth_user.get("username") or user_email.split("@")[0])
    tier = str(st.session_state.get("cached_tier") or resolve_user_tier_from_db(user_email))
    admin_flag = is_verified_admin(
        user_email,
        email_verified=bool(auth_user.get("email_verified", False)),
        auth_provider=str(auth_user.get("auth_provider") or "local"),
    )

    show_finch_intro(mode="banner")

    top_c1, top_c2, top_c3 = st.columns([5, 1.5, 1.2])
    with top_c1:
        safe_user = html.escape(username)
        safe_tier = html.escape(tier.upper())
        admin_badge = '<span class="finch-badge-gold">ADMIN</span>' if admin_flag else ""
        st.markdown(
            f'<div class="finch-card">Signed in as <strong>{safe_user}</strong> · Tier: <strong>{safe_tier}</strong> {admin_badge}</div>',
            unsafe_allow_html=True,
        )
    with top_c2:
        if st.button("Refresh Tier", key="btn_refresh_tier", width="stretch"):
            st.session_state["cached_tier"] = resolve_user_tier_from_db(user_email)
            st.rerun()
    with top_c3:
        if st.button("Sign Out", key="btn_signout", width="stretch"):
            st.session_state.clear()
            st.rerun()

    with st.sidebar:
        st.header("FINCH Controls")
        currency = st.text_input("Currency Symbol", value="₦", max_chars=6)
        cash_input = st.number_input("Cash on Hand (optional)", min_value=0.0, value=0.0, step=1000.0)
        cash_on_hand: Optional[float] = float(cash_input) if cash_input > 0 else None
        remove_within_dups = st.checkbox(
            "Also remove identical rows within a file (may remove genuine repeat sales)",
            value=False,
        )
        deep_committee = st.checkbox("Deep CFO Committee (3-step review)", value=False)
        st.caption(f"Daily usage today: {get_daily_usage_count(user_email)} / 5 (Free limit)")

        uploaded_files = st.file_uploader(
            "Upload CSV or Excel files",
            type=["csv", "xlsx", "xls"],
            accept_multiple_files=True,
        )

    if not uploaded_files:
        st.info("Upload one or more CSV or Excel files in the sidebar to begin financial analysis.")
        return

    file_blobs = [(f.name, f.getvalue()) for f in uploaded_files]
    inputs_fingerprint = hashlib.sha256(
        json.dumps([(n, hashlib.sha256(b).hexdigest()) for n, b in file_blobs]).encode("utf-8")
        + f"|dup={remove_within_dups}|curr={currency}|cash={cash_on_hand}".encode("utf-8")
    ).hexdigest()

    if st.session_state.get("_last_inputs_fp") != inputs_fingerprint:
        st.session_state["_last_inputs_fp"] = inputs_fingerprint
        st.session_state.pop("advisory_bundle", None)
        st.session_state.pop("deck_bytes_cache", None)

    try:
        cached = _cached_reconcile_and_kpis(
            file_blobs=file_blobs,
            remove_within_file_dups=remove_within_dups,
            currency=currency,
            cash_on_hand=cash_on_hand,
            overrides_json=json.dumps(st.session_state.get("col_overrides") or {}),
        )
    except Exception as exc:
        st.error(html.escape(f"File processing error: {exc}"))
        return

    recon = cached["recon"]
    base_kpis = cached["kpis"]
    rec_df: pd.DataFrame = base_kpis["cleaned_df"]
    role_info = base_kpis["role_detection"]

    with st.sidebar:
        st.subheader("Column Mapping")
        col_options = [""] + [str(c) for c in rec_df.columns if not str(c).startswith("_")]
        cur_rev = role_info.get("revenue_column") or ""
        cur_cost = role_info.get("cost_column") or ""
        cur_cat = role_info.get("category_column") or ""
        cur_date = role_info.get("date_column") or ""

        sel_rev = st.selectbox("Revenue Column", col_options, index=col_options.index(cur_rev) if cur_rev in col_options else 0)
        sel_cost = st.selectbox("Cost / Expense Column", col_options, index=col_options.index(cur_cost) if cur_cost in col_options else 0)
        sel_cat = st.selectbox("Category Column", col_options, index=col_options.index(cur_cat) if cur_cat in col_options else 0)
        sel_date = st.selectbox("Date / Period Column", col_options, index=col_options.index(cur_date) if cur_date in col_options else 0)

        new_overrides = {
            "revenue_col": sel_rev or None,
            "cost_col": sel_cost or None,
            "category_col": sel_cat or None,
            "date_col": sel_date or None,
        }
        if new_overrides != (st.session_state.get("col_overrides") or {}):
            st.session_state["col_overrides"] = new_overrides
            st.rerun()

    totals = base_kpis["totals"]
    meta = base_kpis["metadata"]
    rev_str = f"{currency}{totals['total_revenue']:,.2f}" if totals["total_revenue"] is not None else "Not available"
    cost_str = f"{currency}{totals['total_costs']:,.2f}" if totals["total_costs"] is not None else "Not available - add a cost/expense column"
    profit_str = f"{currency}{totals['net_profit']:,.2f}" if totals["net_profit"] is not None else "Not available"
    margin_str = f"{totals['profit_margin']:.2f}%" if totals["profit_margin"] is not None else "Not available"

    c1, c2, c3, c4 = st.columns(4)
    for col_box, lbl, val in [
        (c1, "Total Revenue", rev_str),
        (c2, "Total Costs", cost_str),
        (c3, "Net Profit", profit_str),
        (c4, "Profit Margin", margin_str),
    ]:
        col_box.markdown(
            f'<div class="finch-card"><div class="finch-kpi-label">{html.escape(lbl)}</div><div class="finch-kpi-value">{html.escape(val)}</div></div>',
            unsafe_allow_html=True,
        )

    st.caption(
        f"Detected: revenue={role_info.get('revenue_column') or 'None'}, "
        f"cost={role_info.get('cost_column') or 'None'} · Data Health: {meta['data_health_index']} ({meta['health_grade']})"
    )

    tab1, tab2, tab3, tab4 = st.tabs(["CFO Audit & Charts", "Reconciliation", "What-If & Deck", "Audit History"])

    quota_blocked = False
    chart_series = extract_live_chart_series(rec_df, base_kpis)

    with tab1:
        ch1, ch2 = st.columns(2)
        with ch1:
            st.plotly_chart(build_plotly_category_chart(chart_series["category_series"], currency), width="stretch")
        with ch2:
            st.plotly_chart(build_plotly_trend_chart(chart_series["trend_points"], currency), width="stretch")

        if st.button("Run AI CFO Advisory Audit", key="btn_run_cfo", width="stretch"):
            allowed, q_msg = reserve_daily_quota(user_email, tier, free_limit=5)
            if not allowed:
                quota_blocked = True
                st.warning(q_msg)
            else:
                saved_sc = load_scenarios_db(user_email)
                bundle = _request_ai_cfo(
                    verified_stats=base_kpis,
                    saved_scenarios=saved_sc,
                    currency=currency,
                    cash_on_hand=cash_on_hand,
                    deep_committee=deep_committee,
                    user_email=user_email,
                )
                if bundle.get("ai_generated"):
                    commit_daily_quota(user_email)
                else:
                    refund_daily_quota(user_email, tier)

                bundle_hash = payload_digest({"fp": inputs_fingerprint, "adv": bundle.get("advisory_text", "")})
                st.session_state["advisory_bundle"] = {"hash": bundle_hash, "data": bundle}
                file_names_joined = ", ".join(n for n, _ in file_blobs)
                save_audit_history_db(
                    user_email,
                    file_names_joined,
                    bundle.get("advisory_text") or "Summary unavailable.",
                    base_kpis.get("totals") or {},
                )

        adv_store = st.session_state.get("advisory_bundle")
        if adv_store:
            bdata = adv_store["data"]
            if not bdata.get("ai_generated"):
                st.warning(html.escape(bdata.get("status_note") or "template summary, AI unavailable"))
            st.markdown(bdata.get("advisory_text") or "")

        if base_kpis.get("anomalies"):
            st.subheader("Flagged Anomalies")
            for a in base_kpis["anomalies"][:10]:
                st.markdown(
                    f"- **{html.escape(str(a.get('location', '')))}** — {html.escape(str(a.get('column', '')))}: "
                    f"`{html.escape(str(a.get('value', '')))}`"
                )

    with tab2:
        r_sum = recon["summary"]
        st.write(
            f"Input rows: **{r_sum['total_input_rows']}** | "
            f"Total duplicates: **{r_sum['total_duplicate_rows']}** "
            f"(Within-file: **{r_sum['within_file_duplicates']}**, Cross-file: **{r_sum['cross_file_duplicates']}**) | "
            f"Removed: **{r_sum['removed_count']}**, Flagged only: **{r_sum['flagged_only_count']}**"
        )
        st.caption(
            f"Monetary impact — Removed: {currency}{r_sum['removed_monetary_impact']:,.2f} | "
            f"Flagged only: {currency}{r_sum['flagged_monetary_impact']:,.2f}"
        )
        if not recon["duplicates_df"].empty:
            st.dataframe(recon["duplicates_df"], width="stretch")
        st.dataframe(rec_df.head(200), width="stretch")

    with tab3:
        rev_adj = st.slider("Revenue Adjustment (%)", min_value=-50.0, max_value=100.0, value=0.0, step=1.0)
        if totals["cost_known"]:
            cost_adj = st.slider("Cost Adjustment (%)", min_value=-50.0, max_value=100.0, value=0.0, step=1.0)
        else:
            cost_adj = 0.0
            st.info("Cost slider disabled: no cost/expense column detected.")

        sim_res = run_simulation(
            totals=totals,
            revenue_adj_pct=rev_adj,
            cost_adj_pct=cost_adj,
            cash_on_hand=cash_on_hand,
            periods=meta.get("periods_detected", 1),
        )

        s_c1, s_c2, s_c3 = st.columns(3)
        s_c1.metric("Simulated Revenue", f"{currency}{sim_res['revenue']:,.2f}")
        s_c2.metric(
            "Simulated Net Profit",
            f"{currency}{sim_res['net_profit']:,.2f}" if sim_res["net_profit"] is not None else "Not available",
        )
        s_c3.metric(
            "Simulated Runway",
            f"{sim_res['runway_months']:.1f} months" if sim_res["runway_months"] is not None else "Not available",
        )

        st.image(
            build_what_if_png(
                base_rev=float(totals.get("total_revenue") or 0.0),
                sim_rev=float(sim_res["revenue"] or 0.0),
                base_profit=totals.get("net_profit"),
                sim_profit=sim_res.get("net_profit"),
                currency=currency,
            ),
            width="stretch",
        )

        sc_name = st.text_input("Scenario Name", value="Base Case", key="sc_name_input")
        if st.button("Save this scenario", key="btn_save_scenario"):
            save_scenario_db(user_email, sc_name.strip() or "Scenario", make_json_safe(sim_res))
            st.success("Scenario saved.")

        deck_fp = hashlib.sha256(
            f"{inputs_fingerprint}|rev={rev_adj}|cost={cost_adj}".encode("utf-8")
        ).hexdigest()
        if st.button("Generate 12-Slide Executive Deck (.pptx)", key="btn_gen_deck"):
            struct_adv = (st.session_state.get("advisory_bundle") or {}).get("data", {}).get("structured_advisory")
            pptx_bytes = create_executive_deck(
                verified_stats={k: v for k, v in base_kpis.items() if k != "cleaned_df"},
                currency=currency,
                source_filename=", ".join(n for n, _ in file_blobs),
                simulation_result=sim_res,
                structured_advisory=struct_adv,
            )
            st.session_state["deck_bytes_cache"] = {"fp": deck_fp, "bytes": pptx_bytes}

        deck_cache = st.session_state.get("deck_bytes_cache")
        if deck_cache and deck_cache.get("fp") == deck_fp:
            st.download_button(
                label="Download FINCH Executive Deck (.pptx)",
                data=deck_cache["bytes"],
                file_name="FINCH_Executive_Brief.pptx",
                mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )

    with tab4:
        history_rows = load_user_history_db(user_email, limit=15)
        if not history_rows:
            st.info("No saved audits yet.")
        else:
            for item in history_rows:
                with st.expander(f"{html.escape(str(item.get('file_name', 'Audit')))} — {html.escape(str(item.get('created_at', '')))}"):
                    st.markdown(str(item.get("summary_text") or ""))

    if quota_blocked:
        st.caption("Daily free quota limit active; existing workspace tabs remain accessible.")


if __name__ == "__main__":
    main()