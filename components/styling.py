"""Shared enterprise presentation layer; no application or database logic."""
import streamlit as st

ENTERPRISE_CSS = """
<style>
:root {
    --siq-navy: #10263d;
    --siq-teal: #087f79;
    --siq-ink: #172f46;
    --siq-muted: #53677a;
    --siq-border: #dce5ed;
    --siq-surface: #ffffff;
}
/* Preserve Streamlit's header and the native sidebar collapse/reopen controls. */
[data-testid="stSidebarNav"] { display: none !important; }
[data-testid="stSidebar"] { border-right: 1px solid #243e55; }
[data-testid="stSidebar"] [data-testid="stSidebarContent"] { padding-top: .65rem; }
[data-testid="stMainBlockContainer"], .main .block-container {
    padding-top: 2.4rem; padding-bottom: 2.5rem;
}
[data-testid="stMain"] h1 { font-size: clamp(1.9rem, 3vw, 2.6rem); letter-spacing: -.035em; }
[data-testid="stMain"] h2 { font-size: 1.45rem; letter-spacing: -.018em; }
[data-testid="stMain"] h3 { font-size: 1.18rem; }
[data-testid="stMetric"] {
    border: 1px solid var(--siq-border); background: var(--siq-surface);
    border-radius: 14px; padding: 1rem 1.1rem; min-height: 112px;
    box-shadow: 0 2px 8px rgba(16,38,61,.035);
}
[data-testid="stMetricValue"] { font-weight: 650; letter-spacing: -.025em; }
[data-testid="stMetricLabel"] { color: var(--siq-muted); }
[data-testid="stForm"] {
    background: var(--siq-surface); border: 1px solid var(--siq-border);
    border-radius: 14px; padding: 1.15rem;
}
[data-testid="stDataFrame"], [data-testid="stTable"] {
    border: 1px solid var(--siq-border); border-radius: 9px;
}
[data-testid="stButton"] button, [data-testid="stDownloadButton"] button,
[data-testid="stFormSubmitButton"] button { border-radius: 9px; font-weight: 600; }
[data-testid="stMain"] [data-testid="stButton"] button:not(:disabled):hover,
[data-testid="stMain"] [data-testid="stDownloadButton"] button:not(:disabled):hover {
    border-color: var(--siq-teal);
}
[data-testid="stAlert"] { border-radius: 10px; }
[data-testid="stSidebar"] [data-testid="stPageLink"] a {
    border-radius: 8px; min-height: 2.25rem; padding: .45rem .65rem;
}
[data-testid="stSidebar"] [data-testid="stPageLink"] a:hover {
    background: #25465f; color: #ffffff;
}
[data-testid="stSidebar"] [data-testid="stPageLink"] a[aria-current="page"] {
    background: #087f79; color: #ffffff; font-weight: 600;
}
.siq-brand { padding: .25rem 0 .6rem; }
.siq-brand .siq-name { font-size: 1.7rem; font-weight: 750; letter-spacing: -.045em; line-height: 1.2; }
.siq-brand .siq-accent { color: #64dfd0; }
.siq-brand .siq-subtitle { color: #c5d6e5; font-size: .78rem; line-height: 1.5; margin-top: .25rem; }
.siq-nav-label { color: #a6bdcf; font-size: .69rem; font-weight: 700;
    letter-spacing: .11em; text-transform: uppercase; margin: .55rem 0 .05rem; }
.siq-footer { border-top: 1px solid var(--siq-border); margin-top: 2.5rem;
    padding: 1rem 0; display: flex; justify-content: space-between; gap: .75rem;
    flex-wrap: wrap; font-size: .78rem; color: var(--siq-muted); }
.siq-footer strong { color: var(--siq-ink); }
@media (max-width: 640px) {
    [data-testid="stMainBlockContainer"], .main .block-container { padding-top: 2.5rem; }
    [data-testid="stMetric"] { padding: .8rem; min-height: auto; }
    [data-testid="stForm"] { padding: .75rem; }
}
</style>
"""


def apply_talentiq_sidebar_style():
    """Retain the existing public function used by all legacy pages."""
    st.markdown(ENTERPRISE_CSS, unsafe_allow_html=True)
