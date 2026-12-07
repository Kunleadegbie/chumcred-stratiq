"""Presentation helpers for the V2.2.6 advisory workspace. No database writes or AI calls."""
import math
import re
import streamlit as st

from core.finance_advisor import generate_finance_insights
from core.finance_alerts import generate_finance_alerts


def number(value):
    try:
        if isinstance(value, bool):
            return None
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def pct(value):
    n = number(value)
    return 'Not available' if n is None else f'{100*n:.2f}%'


def multiple(value):
    n = number(value)
    return 'Not available' if n is None else f'{n:.2f}x'


def amount(value, unit):
    n = number(value)
    return 'Not available' if n is None else f'{n:,.2f} ({unit})'


def reporting_unit(raw):
    return f"{raw.get('currency_code') or 'Not specified'} / {raw.get('amount_scale') or 'Not specified'}"


def permitted_reviews(reviews, user):
    if user.get('role') == 'Admin':
        return list(reviews)
    uid = user.get('id')
    return [r for r in reviews if uid is not None and len(r)>3 and r[3] is not None and str(r[3]) == str(uid)]


def safe_markdown(text):
    # Keep headings/lists/bold; prevent model output from injecting HTML, links or images.
    return str(text).replace('\\', '\\\\').replace('[', r'\[').replace(']', r'\]').replace('<', '&lt;').replace('>', '&gt;').replace('$', r'\$').replace('`', r'\`')


_SECTIONS = [
    ('Executive interpretation', ('executive interpretation', 'executive summary', 'financial position')),
    ('Material risks and trends', ('material financial risks', 'financial risks and trends', 'material risks', 'risks and trends')),
    ('Management investigation', ('opportunities for management investigation', 'management investigation', 'hypotheses')),
    ('Recommendations', ('practical recommendations', 'recommendations with measurable', 'management recommendations', 'recommendations')),
    ('Limitations', ('limitations', 'analytical limitations')),
]


def split_commentary(text):
    sections = []
    title, body = 'Executive commentary', []
    for line in str(text or '').strip().splitlines():
        stripped = line.strip()
        candidate = re.sub(r'^#{1,6}\s*', '', stripped).strip('* ').rstrip(':').strip()
        candidate = re.sub(r'^\d+[.)]\s*', '', candidate).strip('* ')
        lower = candidate.lower()
        match = next((name for name, prefixes in _SECTIONS if any(lower == p or lower.startswith(p+' ') or lower.startswith(p+':') for p in prefixes)), None)
        # Only heading-like lines, never truncate a long paragraph that starts with a keyword.
        if match and len(candidate) <= 105 and (stripped.startswith(('#','**')) or len(candidate.split()) <= 12) and not candidate.endswith('.'):
            if '\n'.join(body).strip():
                sections.append((title, '\n'.join(body).strip()))
            title, body = match, []
        else:
            body.append(line)
    if '\n'.join(body).strip():
        sections.append((title, '\n'.join(body).strip()))
    return sections


def saved_narrative(report, results):
    """Return saved narrative and a conservative match status; no claim of exact source provenance."""
    if not isinstance(report, dict):
        return None, 'not_run'
    narrative = report.get('ai_analysis')
    if report.get('ai_status') != 'generated' or not isinstance(narrative, str) or not narrative.strip():
        return None, 'unavailable'
    metrics = report.get('metrics')
    current = results.get('metrics')
    if not isinstance(metrics, dict) or not metrics or not isinstance(current, dict):
        return narrative, 'unverified'
    if metrics != current or (report.get('data_quality_warnings') or []) != (results.get('data_quality_warnings') or []):
        return narrative, 'stale'
    return narrative, 'matched_metrics'


def session_narrative(insights, status):
    for item in insights or []:
        if status == 'generated' and isinstance(item, str) and item.startswith('AI-generated commentary: '):
            return item[len('AI-generated commentary: '):]
    return None


def render_findings(results, narrative=None, state='not_run', *, unit='Not specified', inline=False):
    quality = results.get('data_quality_warnings') or []
    rules = generate_finance_insights(results, allow_ai=False).get('rule_insights', []) if results.get('available') else []
    alerts = generate_finance_alerts(results)
    if quality:
        st.warning('Reconciliation required: profitability and affected financial conclusions are provisional until source statements are verified. Prioritise reconciliation over positive AI interpretations.')
    if state == 'stale':
        st.warning('Saved AI commentary differs from current calculated metrics or warnings. Regenerate in Financial Analyzer before relying on it.')
    elif state == 'unverified':
        st.warning('The saved AI commentary has no comparable evidence snapshot. Its alignment with current inputs cannot be verified.')
    elif narrative:
        st.caption('Saved AI-generated commentary. Review its conclusions against the source figures and current rule-based evidence.')
    else:
        st.info('No successful AI commentary is available for this view. Rule-based findings remain available; use Save & Analyze Financials to request fresh commentary when configured.')

    sections = split_commentary(narrative)
    tabs = st.tabs(['Financial findings', 'AI executive commentary', 'Risk & reconciliation'])
    with tabs[0]:
        with st.container(border=True):
            st.markdown('**Calculated and rule-based evidence**')
            if not results.get('available'):
                st.info('No financial statement inputs are available for this assessment.')
            else:
                for item in rules:
                    st.markdown('- ' + safe_markdown(item))
                st.caption(f'Reporting basis: {unit}. Findings do not establish causes or verified industry benchmarks.')
    with tabs[1]:
        if sections:
            for heading, body in sections:
                with st.container(border=True):
                    st.subheader(heading)
                    st.markdown(safe_markdown(body), unsafe_allow_html=False)
        else:
            st.caption('No saved AI narrative to display.')
    with tabs[2]:
        if not alerts:
            st.caption('No configured alert was triggered. This does not establish absence of risk.' if results.get('available') else 'Risk assessment unavailable without financial inputs.')
        for level, message in alerts:
            text = f'{level}: {message}'
            if level in ('CRITICAL','HIGH'):
                st.error(text)
            elif level in ('MEDIUM','REVIEW'):
                st.warning(text)
            else:
                st.info(text)
        missing = results.get('missing_fields') or []
        if missing:
            st.caption('Information not supplied: ' + '; '.join(map(str,missing)))
    st.caption('Advisory outputs support management judgement; they are not an audit or a verified diagnosis of root causes.')


def evidence_answer(question, results, scorecard, unit):
    """Limited, transparent question routing; never calls an external AI service."""
    q = question.casefold()
    lines = []
    if any(k in q for k in ('profit','ebitda','margin','return on')):
        lines += [f"Latest EBITDA margin: {pct(results.get('ebitda_margin'))}; net profit margin: {pct(results.get('net_margin'))}.", f"Return on assets: {pct(results.get('roa'))}; return on equity: {pct(results.get('roe'))}.", 'Compare margins with the approved plan and reconcile operating costs, finance costs, tax and non-operating items.']
    if any(k in q for k in ('growth','revenue','sales')):
        lines += [f"Earlier revenue growth: {pct(results.get('rev_growth_y1'))}; latest: {pct(results.get('rev_growth_y2'))}; two-year CAGR: {pct(results.get('rev_cagr'))}.", 'Investigate price, volume, product mix and customer retention; the data do not establish a cause.']
    if any(k in q for k in ('cash','liquidity','debt','leverage','working capital')):
        lines += [f"Current ratio: {multiple(results.get('current_ratio'))}; debt-to-assets: {pct(results.get('debt_ratio'))}; free cash flow: {amount(results.get('free_cash_flow'),unit)}.", 'Review cash timing, debt maturities and covenant information before drawing conclusions about funding capacity.']
    if any(k in q for k in ('risk','threat','compliance','warning','reconcil')):
        alerts = generate_finance_alerts(results)
        lines += [f'{level}: {msg}' for level,msg in alerts] or (['No configured financial alert was triggered; this does not establish absence of risk.'] if results.get('available') else ['Risk assessment is unavailable without financial inputs.'])
    if any(k in q for k in ('kpi','bhi','health','operation','cost','employee','attrition','customer','churn','efficiency','priority','recommend')):
        bhi = scorecard.get('bhi')
        lines += [f"Business Health Index: {'Not available' if bhi is None else f'{bhi:.2f}/5'}; {scorecard.get('weighted_assessment_coverage_pct',0):.1f}% weighted coverage. This is an overall performance measure, not a profitability ratio."]
        weak = [r for r in scorecard.get('kpi_rows',[]) if r.get('status')=='SCORED' and r.get('score') is not None and r['score']<=2]
        lines += [f"{r['name']}: {r['score']:.1f}/5; validate underlying inputs and investigate drivers." for r in weak] or ['No scored KPI at or below 2 was identified; missing assessments still require review.']
    if not lines:
        lines = ['This evidence-based advisor supports profitability, growth, liquidity, financial risks and KPI performance questions. Rephrase within those topics; a general conversational AI response is not available in this version.']
    if results.get('data_quality_warnings'):
        lines.insert(0,'Financial figures require reconciliation. Treat affected financial conclusions as provisional until verified.')
    return lines
