"""StratIQ V2.2.6 — dedicated advisory workspace over saved assessment evidence."""
import streamlit as st

from core.billing_engine import can_use_advisor
from core.commercial_controls import assert_review, AccessDenied
from core.scoring_engine import compute_scorecard
from core.financial_engine import analyze_financials
from db.repository import get_reviews, get_kpi_inputs, load_financial_raw, load_ai_report
from components.sidebar import render_sidebar
from components.styling import apply_talentiq_sidebar_style
from components.footer import render_footer
from components.advisory_workspace import (permitted_reviews, reporting_unit, pct, multiple,
    saved_narrative, render_findings, evidence_answer)


def render():
    if not st.session_state.get('user'):
        st.switch_page('pages/Login.py')
        st.stop()
    user = st.session_state['user']
    role, uid = user.get('role'), user.get('id')
    if role not in ('Admin','CEO','Analyst') or uid is None:
        st.error('Advisor access requires an authorised account.')
        st.stop()
    apply_talentiq_sidebar_style()
    render_sidebar()
    st.title('Executive AI Advisory Workspace')
    st.caption('STRATIQ / STRATEGIC ADVISORY / Financial and business intelligence')
    if not can_use_advisor(uid, role):
        st.warning('Business Advisor locked. Upgrade to an eligible plan to access this workspace.')
        st.page_link('pages/10_Subscription.py', label='View subscription plans')
        render_footer()
        return
    try:
        reviews = permitted_reviews(get_reviews() or [],user)
    except Exception:
        st.error('Company reviews could not be loaded.')
        return
    if not reviews:
        st.info('No accessible company reviews. Contact your administrator if you need access.')
        render_footer()
        return
    by_id = {int(r[0]): r for r in reviews}
    ids = list(by_id)
    active = st.session_state.get('active_review')
    review_id = st.selectbox('Company review', ids, index=ids.index(active) if active in ids else 0,
        format_func=lambda i: f'{by_id[i][1]} (#{i})', key=f'siq_advisor_review_{uid}')
    review = by_id[review_id]
    st.session_state['active_review'] = review_id
    st.text(f'{review[1]} | {review[2]} | Review #{review_id}')
    try:
        assert_review(uid, review_id)
        raw = load_financial_raw(review_id) or {}
        if not isinstance(raw,dict):
            raw = {}
        results = analyze_financials(raw)
        card = compute_scorecard(get_kpi_inputs(review_id) or {})
        report = load_ai_report(review_id,'financial_analyzer')
    except Exception:
        st.error('Assessment evidence could not be loaded. Check saved inputs or contact your administrator.')
        render_footer()
        return
    unit = reporting_unit(raw)
    narrative, state = saved_narrative(report, results)
    st.caption('Read-only workspace. Opening it does not regenerate AI commentary, save financial records or change scores.')
    m = st.columns(4)
    bhi = card.get('bhi')
    m[0].metric('Business Health Index', 'Not available' if bhi is None else f'{bhi:.2f} / 5')
    m[1].metric('Revenue growth', pct(results.get('rev_growth_y2')))
    m[2].metric('Net profit margin', pct(results.get('net_margin')))
    m[3].metric('Current ratio', multiple(results.get('current_ratio')))
    st.caption(f"Weighted pillar coverage: {card['weighted_assessment_coverage_pct']:.1f}% | BHI status: {card['bhi_status'].title()} | Reporting basis: {unit}")
    st.page_link('pages/11_Financial_Analyzer.py', label='Open Financial Analyzer to save data or regenerate AI commentary')
    render_findings(results,narrative,state,unit=unit)
    st.subheader('Ask about the assessment')
    st.caption('Evidence-based question responses use the saved financial indicators and KPI scores. This is a rule-based tool, not an open-ended generative AI chat.')
    with st.form(key=f'siq_advisor_question_{uid}_{review_id}'):
        question = st.text_input('Business question',placeholder='Why has revenue growth slowed?',max_chars=500)
        submitted = st.form_submit_button('Ask Advisor')
    if submitted:
        if not question.strip():
            st.warning('Enter a question to continue.')
        else:
            with st.container(border=True):
                st.markdown('**Evidence-based response**')
                for line in evidence_answer(question,results,card,unit):
                    st.write(line)
    render_footer()


render()
