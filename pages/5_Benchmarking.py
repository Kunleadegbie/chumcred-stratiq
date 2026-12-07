import streamlit as st
from components.enterprise_pages import setup, select_assessment, benchmark_rows, render_footer

user = setup('pages/5_Benchmarking.py','Industry Benchmarking','PERFORMANCE INTELLIGENCE / Comparative assessment')
review, card = select_assessment(user,'siq_benchmark_review')
rows = benchmark_rows(card,review[2])
st.caption('Comparisons use the current saved KPI inputs and the existing configured reference scores. References are illustrative configuration values, not independently validated industry statistics.')
if not rows:
    st.info('No configured reference scores are available for this industry.')
else:
    valid = [r for r in rows if r['Gap'] is not None]
    a,b,c = st.columns(3)
    a.metric('Comparable metrics',len(valid))
    b.metric('Above reference',sum(r['Gap']>0 for r in valid))
    c.metric('Below reference',sum(r['Gap']<0 for r in valid))
    st.subheader('Performance against reference')
    values = [{'Metric':r['Metric'],'Series':k,'Value':r[k]} for r in valid for k in ('Score','Reference')]
    if values:
        st.vega_lite_chart(spec={'data':{'values':values},'height':300,'mark':{'type':'bar','cornerRadiusEnd':4},'encoding':{'x':{'field':'Metric','type':'nominal','title':None},'xOffset':{'field':'Series'},'y':{'field':'Value','type':'quantitative','scale':{'domain':[0,5]},'title':'Score out of 5'},'color':{'field':'Series','scale':{'domain':['Score','Reference'],'range':['#087f79','#94a3b8']}},'tooltip':[{'field':'Metric'},{'field':'Series'},{'field':'Value','format':'.2f'}]}},use_container_width=True)
    st.dataframe(rows,use_container_width=True,hide_index=True)
    st.caption('Missing or partially assessed pillars and provisional BHI are not compared or treated as zero.')
render_footer()
