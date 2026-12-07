import streamlit as st

from db.repository import get_user_by_email, create_user
from services.auth import hash_password


# ==========================================================
# AUTO BOOTSTRAP ADMIN
# ==========================================================

import os
import streamlit as st

from db.repository import upsert_admin_user
from services.auth import hash_password


def bootstrap_admin():
    # Existing administrators are never silently reactivated or re-promoted.
    from db.repository import get_conn
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM users WHERE role='Admin' LIMIT 1").fetchone():
            return
    finally:
        conn.close()
    admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    admin_password = os.getenv("ADMIN_PASSWORD", "")
    if not admin_email or len(admin_password) < 12:
        return
    # Only create a new account, never promote a registered account based on email.
    if get_user_by_email(admin_email) is None:
        try:
            create_user(email=admin_email, name="System Administrator", password_hash=hash_password(admin_password), role="Admin", is_active=1)
        except Exception:
            # A concurrent startup may already have created the account.
            if get_user_by_email(admin_email) is None:
                raise


bootstrap_admin()

# ==========================================================
# PAGE CONFIG (MUST BE FIRST)
# ==========================================================

st.set_page_config(
    page_title="Chumcred StratIQ",
    layout="wide",
    initial_sidebar_state="expanded"
)


# ==========================================================
# AUTH CHECK
# ==========================================================

if "user" not in st.session_state:
    st.switch_page("pages/Login.py")
    st.stop()


# ==========================================================
# SIDEBAR + STYLING
# ==========================================================

from components.sidebar import render_sidebar
from components.styling import apply_talentiq_sidebar_style


render_sidebar()

apply_talentiq_sidebar_style()


# ==========================================================
# MAIN DASHBOARD
# ==========================================================

user = st.session_state["user"]

st.title("📊 Chumcred StratIQ")

st.caption(
    f"Welcome, {user.get('full_name','User')} "
    f"({user.get('role','')})"
)

st.markdown(
    """
    **AI-Powered Business & Financial Intelligence Platform**

    Use the navigation menu to:
    - Create and analyze reviews
    - Enter financial and KPI data
    - Generate board reports
    - Access AI advisory
    """
)

st.markdown("---")

st.info(
    "Tip: Complete a review and financial analysis first "
    "to unlock full StratIQ insights."
)
