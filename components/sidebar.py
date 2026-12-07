"""Grouped navigation for the existing role-specific StratIQ pages."""
from pathlib import Path
import streamlit as st
from components.navigation import ROLE_PAGES
from core.commercial_controls import active_account, AccessDenied

# Presentation-only mapping. ROLE_PAGES remains the source of allowed links.
NAV_GROUPS = (
    ("Workspace", ("pages/1_Home.py", "pages/2_New_Review.py")),
    ("Performance intelligence", ("pages/11_Financial_Analyzer.py", "pages/3_Data_Input.py", "pages/4_Scoring_Dashboard.py", "pages/5_Benchmarking.py")),
    ("Strategic advisory", ("pages/6_SWOT.py", "pages/7_Recommendations.py", "pages/9_Advisor.py")),
    ("Account & administration", ("pages/10_Subscription.py", "pages/8_Admin_Config.py")),
)
LABELS = {
    "pages/1_Home.py": "Home",
    "pages/2_New_Review.py": "New company review",
    "pages/11_Financial_Analyzer.py": "Financial analyzer",
    "pages/3_Data_Input.py": "KPI data input",
    "pages/4_Scoring_Dashboard.py": "Scoring dashboard",
    "pages/5_Benchmarking.py": "Benchmarking",
    "pages/6_SWOT.py": "SWOT analysis",
    "pages/7_Recommendations.py": "Recommendations",
    "pages/9_Advisor.py": "AI advisor",
    "pages/10_Subscription.py": "Subscription",
    "pages/8_Admin_Config.py": "Admin configuration",
}


def grouped_pages(pages):
    """Keep every existing allowed path exactly once, including future unknown paths."""
    allowed = {path: label for label, path in pages}
    seen = set()
    result = []
    for group, paths in NAV_GROUPS:
        links = [(LABELS.get(path, allowed[path]), path) for path in paths if path in allowed and path not in seen]
        seen.update(path for _, path in links)
        if links:
            result.append((group, links))
    remaining = [(label, path) for path, label in allowed.items() if path not in seen]
    if remaining:
        result.append(("Other", remaining))
    return result


def safe_page_link(label, path):
    # Native multipage links retain real Streamlit navigation and active-page styling.
    st.page_link(path, label=label)


def handle_logout():
    st.session_state.clear()
    st.switch_page("pages/Login.py")


def render_sidebar():
    if "user" not in st.session_state:
        st.switch_page("pages/Login.py")
        st.stop()

    user = st.session_state["user"]
    try:
        current = active_account(user.get("id"))
        if current["role"] != user.get("role"):
            raise AccessDenied("Role changed")
    except Exception:
        st.session_state.clear()
        st.error("Your account access has changed or could not be verified. Sign in again.")
        st.switch_page("pages/Login.py")
        st.stop()
    role = current["role"]
    name = user.get("full_name", "User")
    email = user.get("email", "")
    pages = ROLE_PAGES.get(role, [])
    logo_path = Path(__file__).resolve().parents[1] / "assets" / "logo.png"

    with st.sidebar:
        if logo_path.is_file():
            st.image(str(logo_path), width=140)
        st.markdown(
            '<div class="siq-brand"><div class="siq-name">Strat<span class="siq-accent">IQ</span></div>'
            '<div class="siq-subtitle">Business &amp; Financial Intelligence<br>Enterprise workspace</div></div>',
            unsafe_allow_html=True,
        )
        for group, links in grouped_pages(pages):
            # Group labels are static presentation strings, never user-provided data.
            st.markdown(f'<div class="siq-nav-label">{group}</div>', unsafe_allow_html=True)
            for label, path in links:
                safe_page_link(label, path)
        st.divider()
        st.text(str(name))
        if email:
            st.caption(str(email))
        st.caption(f"Role: {role}")
        if st.button("Sign out", key="siq_sidebar_logout", use_container_width=True):
            handle_logout()
