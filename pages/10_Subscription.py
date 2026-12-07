# ==================================================
# pages/10_Subscription.py — Subscription Plans
# ==================================================

import streamlit as st
import json
from datetime import date, timedelta

from uuid import uuid4
from db.repository import get_all_users
from core.commercial_controls import approve_subscription, AccessDenied
from core.billing_engine import get_active_plan

from components.sidebar import render_sidebar
from components.styling import apply_talentiq_sidebar_style


# ==================================================
# AUTH
# ==================================================

if "user" not in st.session_state:
    st.switch_page("pages/Login.py")
    st.stop()


user = st.session_state["user"]
user_id = user["id"]


# ==================================================
# UI
# ==================================================

apply_talentiq_sidebar_style()
render_sidebar()

st.title("Plans & Subscription")
st.caption("STRATIQ / ACCOUNT & ADMINISTRATION / Plan entitlements")
st.info("Plans are activated only by an administrator after external payment or an authorised commercial exception is verified. No online payment is collected here.")


# ==================================================
# LOAD PLANS
# ==================================================

with open("data/plans.json") as f:
    plans = json.load(f)


# ==================================================
# CURRENT PLAN
# ==================================================

current = get_active_plan(user_id)

if current:

    st.success(f"Active Plan: {current['plan']}")

    st.caption(
        f"Expires: {current['end_date']}"
    )

    st.divider()


# ==================================================
# PLANS DISPLAY
# ==================================================

cols = st.columns(len(plans))


for col, (plan, info) in zip(cols, plans.items()):

    with col:

        st.subheader(plan)

        st.metric("Annual plan price (₦)", f"{info['price']:,}")

        st.write(f"Max Reviews: {info['max_reviews']}")
        st.write(f"Max Exports: {info['max_exports']}")
        st.write(f"AI Advisor: {'Yes' if info['advisor'] else 'No'}")

        st.divider()


        st.caption("Contact your administrator to request this plan.")

if user.get("role") == "Admin":
    st.divider()
    st.subheader("Authorise a subscription")
    candidates = {int(u["id"]): u["email"] for u in get_all_users() if u.get("role") in ("CEO", "Analyst") and u.get("is_active")}
    if candidates:
        with st.form("manual_plan_approval"):
            target = st.selectbox("Account", list(candidates), format_func=candidates.get)
            selected_plan = st.selectbox("Approved plan", list(plans))
            reference = st.text_input("Unique verified payment or exception reference", max_chars=200)
            verified = st.checkbox("I have verified payment or an authorised commercial exception outside StratIQ.")
            submit = st.form_submit_button("Activate approved plan", type="primary")
        if submit:
            if not verified:
                st.error("External verification is required.")
            else:
                try:
                    approve_subscription(user_id, target, selected_plan, reference, uuid4())
                    st.success("Subscription activated and approval recorded.")
                except AccessDenied as exc:
                    st.error(str(exc))
                except Exception:
                    st.error("Approval failed. No entitlement change was committed.")
    else:
        st.info("No eligible active CEO or Analyst accounts.")

# other imports
from components.footer import render_footer

# page code ...

render_footer()

