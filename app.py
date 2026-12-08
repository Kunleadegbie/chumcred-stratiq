"""Public entry point. Protected pages retain their existing access guards."""
import os
import streamlit as st
from db.repository import get_user_by_email, create_user
from services.auth import hash_password
from components.landing import render_landing

st.set_page_config(page_title="StratIQ | Business & Financial Intelligence", layout="wide", initial_sidebar_state="collapsed")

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

if "user" in st.session_state:
    st.switch_page("pages/1_Home.py")
    st.stop()

render_landing()
