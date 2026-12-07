import streamlit as st
from components.enterprise_pages import setup, select_assessment, benchmark_rows, strategic_findings, render_footer
user = setup('pages/6_SWOT.py','Strategic SWOT Analysis','STRATEGIC ADVISORY / Evidence and hypotheses')
review, card = select_assessment(user,'siq_swot_review')
findings = strategic_findings(card,benchmark_rows(card,review[2]))
st.caption('Strengths and weaknesses are based on scored KPIs. Opportunities and threats are investigation hypotheses, not verified external market findings.')
for pair in (list(findings.items())[:2],list(findings.items())[2:]):
    for col,(name,items) in zip(st.columns(2),pair):
        with col:
            with st.container(border=True):
                st.subheader(name)
                st.metric('Identified items',len(items))
                for item in items: st.text(item)
                if not items: st.caption('None identified from available evidence.')
st.page_link('pages/7_Recommendations.py',label='Open management recommendations')
render_footer()
