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


def _advisory_summary(label, value, detail, tone='teal'):
    """Compact, safely escaped presentation cards; no external content or scripts."""
    from html import escape
    palette = {
        'teal': ('#e7f5f2', '#086a66'),
        'navy': ('#eaf0f8', '#254c73'),
        'amber': ('#fff5e1', '#875309'),
        'neutral': ('#f0f3f6', '#475569'),
        'red': ('#fcecec', '#a32f38'),
    }
    bg, ink = palette.get(tone, palette['neutral'])
    st.markdown(
        f'<div style="background:white;border:1px solid #dce5ed;border-radius:12px;'
        f'padding:14px 16px;min-height:115px;box-shadow:0 2px 8px #10263d0a;'
        f'border-top:3px solid {ink};">'
        f'<div style="font-size:.78rem;color:{ink};font-weight:700;letter-spacing:.025em;">{escape(str(label))}</div>'
        f'<div style="font-size:1.75rem;font-weight:750;color:#10263d;line-height:1.5;">{escape(str(value))}</div>'
        f'<div style="font-size:.78rem;color:#475569;background:{bg};padding:5px 8px;'
        f'border-radius:6px;">{escape(str(detail))}</div></div>',
        unsafe_allow_html=True,
    )


_ALERT_ORDER = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'REVIEW': 3, 'LOW': 4}


def _risk_row(level, message):
    from html import escape
    palette = {
        'CRITICAL': ('#fce8e8', '#9b252e'),
        'HIGH': ('#fce8e8', '#9b252e'),
        'MEDIUM': ('#fff3da', '#805006'),
        'REVIEW': ('#fff3da', '#805006'),
        'LOW': ('#eef2f7', '#465a70'),
    }
    bg, ink = palette.get(level, ('#eef2f7', '#465a70'))
    st.markdown(
        f'<div style="display:flex;gap:10px;align-items:flex-start;padding:10px 12px;'
        f'border:1px solid #dce5ed;border-left:4px solid {ink};background:#fff;'
        f'border-radius:8px;margin:0 0 4px 0;color:#172f46;">'
        f'<span style="flex-shrink:0;background:{bg};color:{ink};padding:3px 7px;'
        f'border-radius:5px;font-size:.72rem;font-weight:750;">{escape(str(level))}</span>'
        f'<span style="font-size:.89rem;line-height:1.5;overflow-wrap:anywhere;">{escape(str(message))}</span></div>',
        unsafe_allow_html=True,
    )


def render_findings(results, narrative=None, state='not_run', *, unit='Not specified', inline=False):
    """V2.2.7.1: shared, read-only executive advisory presentation."""
    results = results or {}
    available = bool(results.get('available'))
    quality = results.get('data_quality_warnings') or results.get('warnings') or []
    rules = generate_finance_insights(results, allow_ai=False).get('rule_insights', []) if available else []
    alerts = sorted(generate_finance_alerts(results), key=lambda row: _ALERT_ORDER.get(row[0], 99))
    sections = split_commentary(narrative)
    missing = results.get('missing_fields') or []
    severity_counts = {level: sum(1 for sev, _ in alerts if sev == level) for level in _ALERT_ORDER}
    urgent = severity_counts['CRITICAL'] + severity_counts['HIGH']
    risk_detail = ('Risk assessment unavailable' if not available and not alerts else
                   f"{urgent} high / critical · {severity_counts['MEDIUM']} medium · {severity_counts['REVIEW']} review")
    status_labels = {
        'stale': 'Outdated evidence — regenerate',
        'unverified': 'Evidence alignment unverified',
        'session': 'Last completed session analysis',
        'matched_metrics': 'Saved metrics match current metrics',
    }
    narrative_detail = status_labels.get(state, 'AI-generated; management review required') if sections else 'No successful narrative available'
    narrative_tone = 'amber' if state in ('stale', 'unverified') else ('navy' if sections else 'neutral')
    # Counts are derived from the current assessment, not demo figures.
    with st.container():
        summary = st.columns(3)
        with summary[0]:
            _advisory_summary('Rule-based findings', len(rules) if available else 'N/A',
                              'Calculated from available indicators' if available else 'Financial inputs required', 'teal' if available else 'neutral')
        with summary[1]:
            _advisory_summary('AI commentary', 'Available' if sections else 'Unavailable', narrative_detail, narrative_tone)
        with summary[2]:
            _advisory_summary('Risk & reconciliation alerts', len(alerts) if available or alerts else 'N/A', risk_detail,
                              'red' if urgent else ('amber' if alerts else 'neutral'))

    if quality:
        st.warning('Reconciliation required: profitability and affected financial conclusions are provisional until source statements are verified. Prioritise reconciliation over positive AI interpretations.')
    if state == 'stale':
        st.warning('Saved AI commentary differs from current calculated metrics or warnings. Regenerate in Financial Analyzer before relying on it.')
    elif state == 'unverified':
        st.warning('The saved AI commentary has no comparable evidence snapshot. Its alignment with current inputs cannot be verified.')
    elif sections and state == 'session':
        st.caption('AI-generated commentary from the last completed financial analysis in this session. Save & Analyze Financials after editing inputs to refresh the analysis.')
    elif sections:
        st.caption('Saved AI-generated commentary. Review conclusions against source figures; matching metrics do not establish full source provenance.')
    else:
        st.info('No successful AI commentary is available. Rule-based findings remain available; use Save & Analyze Financials to request fresh commentary when configured.')

    main, support = st.columns([2, 1], gap='medium')
    with main:
        # Put the executive narrative first only when one exists; retain the same three views.
        labels = ['AI executive commentary', 'Financial findings', 'Risk & reconciliation'] if sections else ['Financial findings', 'AI executive commentary', 'Risk & reconciliation']
        tab_map = dict(zip(labels, st.tabs(labels)))
        with tab_map['AI executive commentary']:
            if not sections:
                st.caption('No saved AI narrative to display.')
            for idx, (heading, body) in enumerate(sections, 1):
                with st.container(border=True):
                    st.caption(f'ADVISORY SECTION {idx:02d} · AI-GENERATED')
                    st.subheader(heading)
                    st.markdown(safe_markdown(body), unsafe_allow_html=False)
        with tab_map['Financial findings']:
            with st.container(border=True):
                st.subheader('Calculated and rule-based evidence')
                if not available:
                    st.info('No financial statement inputs are available for this assessment.')
                elif not rules:
                    st.caption('No configured finding was produced for the available indicators.')
                else:
                    for item in rules:
                        st.markdown('- ' + safe_markdown(item), unsafe_allow_html=False)
                st.caption(f'Reporting basis: {unit}. Findings do not establish causes or verified industry benchmarks.')
        with tab_map['Risk & reconciliation']:
            with st.container(border=True):
                st.subheader('Risk and reconciliation register')
                if not alerts:
                    st.caption('No configured alert was triggered. This does not establish absence of risk.' if available else 'Risk assessment unavailable without financial inputs.')
                for level, message in alerts:
                    _risk_row(level, message)
                if missing:
                    st.markdown('**Information not supplied**')
                    for field in missing:
                        st.text(str(field))
    with support:
        with st.container(border=True):
            st.subheader('Financial evidence')
            # Display actual ratios, not interpretations or hardcoded thresholds.
            for label, key, formatter in (
                ('Revenue growth (latest)', 'rev_growth_y2', pct),
                ('EBITDA margin', 'ebitda_margin', pct),
                ('Net profit margin', 'net_margin', pct),
                ('Current ratio', 'current_ratio', multiple),
            ):
                st.markdown(f'**{label}:** {formatter(results.get(key))}')
            st.caption(f'Reporting basis: {unit}')
            if quality:
                st.caption('Ratios affected by data-quality warnings remain provisional.')
        with st.container(border=True):
            st.subheader('Priority alerts')
            if alerts:
                for level, message in alerts[:3]:
                    _risk_row(level, message)
                if len(alerts) > 3:
                    st.caption(f'{len(alerts)-3} additional alert(s) in Risk & reconciliation.')
            else:
                st.caption('No configured alert triggered; not a clean bill of health.' if available else 'Financial assessment unavailable.')
        with st.container(border=True):
            st.subheader('Management follow-up')
            if quality:
                st.markdown('1. Reconcile flagged financial inputs to source statements.')
                st.markdown('2. Regenerate analysis once corrected.')
            else:
                st.markdown('1. Validate the evidence and investigate drivers.')
                st.markdown('2. Agree accountable owners, measures and review dates.')
            st.caption('Suggested workflow, not an approved management action plan.')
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
