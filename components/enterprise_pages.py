"""Shared view helpers; no database writes or AI requests."""
import streamlit as st
from components.navigation import ROLE_PAGES
from components.styling import apply_talentiq_sidebar_style
from components.sidebar import render_sidebar
from components.footer import render_footer
from components.advisory_workspace import permitted_reviews
from db.repository import get_reviews, get_kpi_inputs
from core.scoring_engine import compute_scorecard
from core.benchmarking import BENCHMARKS, INDUSTRY_ALIASES


def setup(path, title, section):
    user = st.session_state.get('user')
    if not user:
        st.switch_page('pages/Login.py')
        st.stop()
    if user.get('id') is None or path not in [p for _, p in ROLE_PAGES.get(user.get('role'), [])]:
        st.error('Access denied.')
        st.stop()
    apply_talentiq_sidebar_style()
    render_sidebar()
    st.title(title)
    st.caption('STRATIQ / ' + section)
    return user


def select_assessment(user, key):
    reviews = permitted_reviews(get_reviews() or [], user)
    if not reviews:
        st.info('No accessible company reviews. Create a review or contact your administrator.')
        render_footer()
        st.stop()
    by_id = {int(r[0]): r for r in reviews}
    ids = list(by_id)
    active = st.session_state.get('active_review')
    # Each page uses its own widget; initialize from the active review when entering.
    if st.session_state.get(key) not in ids:
        st.session_state[key] = active if active in ids else ids[0]
    rid = st.selectbox('Company review', ids, format_func=lambda i: f'{by_id[i][1]} (#{i})', key=key)
    st.session_state['active_review'] = rid
    review = by_id[rid]
    st.text(f'{review[1]} | {review[2]} | Review #{rid}')
    card = compute_scorecard(get_kpi_inputs(rid) or {})
    return review, card


def benchmark_rows(card, industry):
    key = str(industry or '').strip().lower()
    store = BENCHMARKS.get(INDUSTRY_ALIASES.get(key,key), {})
    scores = card.get('assessed_pillar_scores', {})
    # A provisional BHI cannot be assumed comparable with a full reference BHI.
    out = []
    for metric, reference in store.items():
        score = (card.get('bhi') if card.get('bhi_status') == 'FINAL' else None) if metric == 'BHI' else scores.get(metric)
        median = reference.get('median')
        gap = round(score - median,2) if score is not None and median is not None else None
        out.append({'Metric':metric.title() if metric != 'BHI' else metric, 'Score':score, 'Reference':median, 'Gap':gap,
                    'Status': 'Not comparable' if gap is None else 'Above reference' if gap > 0 else 'Below reference' if gap < 0 else 'At reference'})
    return out


def strategic_findings(card, comparisons):
    valid = [r for r in card.get('kpi_rows',[]) if r['status']=='SCORED' and r['score'] is not None]
    return {
        'Strengths': [f"{r['name']}: {r['score']:.1f}/5" for r in valid if r['score'] >= 4],
        'Weaknesses': [f"{r['name']}: {r['score']:.1f}/5" for r in valid if r['score'] <= 2],
        'Opportunities to investigate': [f"Investigate practices to close the {abs(r['Gap']):.2f}-point gap in {r['Metric']}." for r in comparisons if r['Gap'] is not None and r['Gap'] < 0],
        'Threats to investigate': ['Investigate whether persistent low KPI scores could affect business performance.'] if any(r['score'] <= 2 for r in valid) else [],
    }
