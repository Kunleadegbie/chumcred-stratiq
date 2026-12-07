"""StratIQ V2.2.3 executive overview — read-only assessment workspace."""
import math
import pandas as pd
import streamlit as st

from core.roles import ROLE_PAGES
from components.navigation import ROLE_PAGES as NAV_PAGES
from components.styling import apply_talentiq_sidebar_style
from components.sidebar import render_sidebar
from components.footer import render_footer
from core.scoring_engine import compute_scorecard
from core.financial_engine import analyze_financials
from core.finance_alerts import generate_finance_alerts
from db.repository import get_reviews, get_kpi_inputs, load_financial_raw


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def percent(value):
    n = number(value)
    return 'Not available' if n is None else f'{n * 100:.2f}%'


def series(payload, key):
    raw = payload.get(key)
    if not isinstance(raw, (list, tuple)):
        return [None] * 3
    return ([number(v) for v in raw[:3]] + [None] * 3)[:3]


def available_reviews(reviews, user):
    # Admin has existing global access. The new overview is conservative for
    # other roles: only records explicitly owned by that authenticated user.
    if user.get('role') == 'Admin':
        return list(reviews)
    uid = user.get('id')
    if uid is None:
        return []
    return [r for r in reviews if len(r) > 3 and r[3] is not None and str(r[3]) == str(uid)]


def quick_link(path, label, allowed):
    if path in allowed:
        st.page_link(path, label=label)


def render():
    if not st.session_state.get('user'):
        st.switch_page('pages/Login.py')
        st.stop()
    user = st.session_state['user']
    role = str(user.get('role') or '').strip()
    allowed = {path for _, path in NAV_PAGES.get(role, [])}
    if '1_Home' not in ROLE_PAGES.get(role, []) or 'pages/1_Home.py' not in allowed:
        st.error('Access denied.')
        st.stop()

    apply_talentiq_sidebar_style()
    render_sidebar()
    st.title('Executive Intelligence Dashboard')
    st.caption('STRATIQ  /  EXECUTIVE WORKSPACE  /  Saved assessment overview')
    try:
        reviews = available_reviews(get_reviews() or [], user)
    except Exception:
        st.error('Company reviews could not be retrieved. Please try again.')
        render_footer()
        return
    if not reviews:
        st.info('No accessible company reviews are available. Start a new review if your role permits, or ask your administrator.')
        quick_link('pages/2_New_Review.py', 'Create a company review', allowed)
        render_footer()
        return

    review_map = {int(r[0]): r for r in reviews}
    ids = list(review_map)
    active = st.session_state.get('active_review')
    default = ids.index(active) if active in ids else 0
    review_id = st.selectbox('Active company review', ids, index=default,
                             format_func=lambda i: f'{review_map[i][1]} (#{i})',
                             key='siq_executive_review')
    review = review_map[review_id]
    st.session_state['active_review'] = review_id
    st.text(f'{review[1]}  |  {review[2] or "Industry not specified"}  |  Review #{review_id}')
    st.caption('Read-only overview. Figures are calculated from saved inputs; opening this page does not save scores or call the AI service.')
    try:
        card = compute_scorecard(get_kpi_inputs(review_id) or {})
        payload = load_financial_raw(review_id) or {}
        if not isinstance(payload, dict):
            payload = {}
        financial = analyze_financials(payload)
        alerts = generate_finance_alerts(financial)
    except Exception:
        st.error('This assessment could not be calculated. Check the saved inputs or contact your administrator.')
        render_footer()
        return

    quality = financial.get('data_quality_warnings') or []
    weak = sorted((r for r in card['kpi_rows'] if r['status'] == 'SCORED' and r['score'] is not None and r['score'] <= 2), key=lambda r: r['score'])
    m = st.columns(4)
    m[0].metric('Business Health Index', 'Not available' if card['bhi'] is None else f"{card['bhi']:.2f} / 5")
    m[1].metric('Revenue growth (YoY)', percent(financial.get('rev_growth_y2')))
    m[2].metric('Net profit margin', percent(financial.get('net_margin')))
    m[3].metric('Low-scoring KPIs (≤2)', str(len(weak)))
    c = st.columns(3)
    c[0].metric('Weighted pillar coverage', f"{card['weighted_assessment_coverage_pct']:.1f}%")
    c[1].metric('Configured KPI coverage', f"{card['kpi_coverage_pct']:.1f}%")
    ratio = number(financial.get('current_ratio'))
    c[2].metric('Current ratio', 'Not available' if ratio is None else f'{ratio:.2f}x')
    if card['bhi_status'] == 'PROVISIONAL':
        missing = card['unassessed_pillars'] + card['partially_assessed_pillars']
        st.warning('Provisional BHI. Outstanding pillars: ' + (', '.join(missing) or 'incomplete weighted coverage') + '. Only fully assessed pillars contribute.')
    else:
        st.success('Final BHI — configured weighted assessment complete.')
    if quality:
        st.warning('Financial data require reconciliation. Profitability and other financial conclusions are provisional until the source figures are verified.')

    left, right = st.columns([3, 2])
    with left:
        with st.container(border=True):
            st.subheader('Financial performance')
            currency = str(payload.get('currency_code') or 'Not specified')
            scale = str(payload.get('amount_scale') or 'Not specified')
            st.caption(f'Reporting basis: {currency} / {scale}. Amounts in supplied units.')
            chart = pd.DataFrame({'Revenue': series(payload, 'rev'), 'EBITDA': series(payload, 'ebitda'), 'Net profit': series(payload, 'profit')}, index=['Y-2', 'Y-1', 'Current'])
            if chart.notna().any().any():
                # Numeric period index ensures chronological ordering in the chart.
                chart.index = [1, 2, 3]
                chart.index.name = 'Period'
                st.line_chart(chart, use_container_width=True)
                st.caption('Period 1 = Y-2; period 2 = Y-1; period 3 = current year.')
                st.metric('EBITDA margin', percent(financial.get('ebitda_margin')))
                fcf = number(financial.get('free_cash_flow'))
                st.metric('Free cash flow (supplied units)', 'Not available' if fcf is None else f'{fcf:,.2f}')
            else:
                st.info('No saved financial trend data for this review.')
            quick_link('pages/11_Financial_Analyzer.py', 'Open Financial Analyzer', allowed)
    with right:
        with st.container(border=True):
            st.subheader('Pillar performance')
            for pillar, weight in card['pillar_weights'].items():
                status = card['pillar_status'].get(pillar, 'NOT_ASSESSED')
                score = number(card['pillar_scores'].get(pillar))
                st.text(f'{pillar.title()}  ·  {weight * 100:.0f}% weight')
                if score is None or status in ('NOT_ASSESSED', 'UNCONFIGURED'):
                    st.caption('Not assessed')
                    continue
                partial = status != 'ASSESSED'
                colour = 'gray' if partial else ('green' if score >= 4 else 'orange' if score >= 3 else 'red')
                # Only trusted engine numeric output is interpolated into the colour markup.
                st.markdown(f':{colour}[**{score:.2f} / 5**]' + ('  ·  Partial; excluded from BHI' if partial else ''))
                st.progress(max(0.0, min(score / 5.0, 1.0)))
            quick_link('pages/4_Scoring_Dashboard.py', 'Open detailed scorecard and reports', allowed)

    st.subheader('Management attention')
    risk_col, action_col = st.columns(2)
    with risk_col:
        with st.container(border=True):
            st.markdown('**Financial risk signals**')
            if not financial.get('available'):
                st.info('Financial risk assessment unavailable without financial inputs.')
            elif not alerts:
                st.caption('No alerts triggered by the configured rules; this does not establish absence of risk.')
            for level, message in alerts:
                if level in ('CRITICAL', 'HIGH'):
                    st.error(f'{level}: {message}')
                elif level in ('MEDIUM', 'REVIEW'):
                    st.warning(f'{level}: {message}')
                else:
                    st.info(f'{level}: {message}')
    with action_col:
        with st.container(border=True):
            st.markdown('**Priority management actions**')
            if quality:
                st.write('1. Reconcile financial data against the source statements before relying on financial conclusions.')
            if weak:
                for row in weak:
                    st.text(f'{row["name"]} — {row["score"]:.1f}/5')
                    st.caption('Validate the underlying KPI, investigate drivers, assign an accountable owner and agree corrective measures.')
            elif card['scored_kpi_count'] == 0:
                st.info('No scored KPIs. Complete the assessment first.')
            else:
                st.caption('No scored KPI at or below 2. Continue monitoring and complete any missing assessments.')
            quick_link('pages/7_Recommendations.py', 'Open management recommendations', allowed)
            quick_link('pages/9_Advisor.py', 'Open AI Advisor', allowed)
    st.caption('Navigation: confirm the same company review is selected on the destination page before saving or exporting.')
    with st.expander('Assessment guide'):
        st.write('Create a company review, enter KPIs or analyze financial statements, review the scorecard, investigate risks and export the executive report if authorised.')
        st.write('Revenue growth = (current revenue − prior revenue) / prior revenue × 100. Net profit margin = net profit / revenue × 100. Customer churn, operating cost ratio and employee attrition are manually supplied percentage values.')
        st.caption('Scores are performance signals, not proof of root causes. The overview uses the existing configured KPI definitions and financial engine.')
    render_footer()


render()
