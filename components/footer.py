"""Shared application footer."""
import streamlit as st


def render_footer():
    st.markdown(
        '<div class="siq-footer"><span><strong>Chumcred StratIQ</strong> &middot; Business intelligence</span>'
        '<span>Evidence-led decisions &middot; Chumcred Limited</span></div>',
        unsafe_allow_html=True,
    )
