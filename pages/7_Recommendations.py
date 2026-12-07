import streamlit as st
from components.enterprise_pages import setup, select_assessment, benchmark_rows, render_footer
user = setup('pages/7_Recommendations.py','Management Action Priorities','STRATEGIC ADVISORY / Evidence-based recommendations')
review, card = select_assessment(user,'siq_recommend_review')
weak = sorted([r for r in card['kpi_rows'] if r['status']=='SCORED' and r['score'] is not None and r['score']<=2],key=lambda r:r['score'])
gaps = sorted([r for r in benchmark_rows(card,review[2]) if r['Gap'] is not None and r['Gap']<0],key=lambda r:r['Gap'])
a,b,c = st.columns(3)
a.metric('Priority KPIs',len(weak)); b.metric('Below reference',len(gaps)); c.metric('Unscored KPIs',card['expected_kpi_count']-card['scored_kpi_count'])
st.caption('Suggested actions are not approved commitments. Confirm root causes, owners and targets with management.')
for r in weak:
    with st.container(border=True):
        st.subheader(r['name'])
        st.text(f"Recorded score: {r['score']:.1f}/5 | {r['pillar'].title()}")
        st.write('Validate the source input, identify root causes and assign an accountable owner. Agree an improvement target and review progress against the same KPI.')
        st.caption('Suggested follow-up: baseline validation within 30 days; review agreed corrective actions within 90 days.')
for r in gaps:
    with st.container(border=True):
        st.subheader(f"{r['Metric']} reference gap")
        st.text(f"{r['Gap']:+.2f} points vs configured reference")
        st.write('Investigate the underlying drivers and determine whether the configured reference is appropriate for the company.')
if not weak and not gaps: st.info('No priorities were identified from scored and comparable inputs. This does not establish that the business has no risks.')
if card['unassessed_pillars'] or card['partially_assessed_pillars']: st.warning('Complete outstanding assessment coverage before treating the recommendations as comprehensive.')
render_footer()
