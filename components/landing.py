"""Public marketing page: static illustrative content only; native navigation."""
from textwrap import dedent
import streamlit as st

PUBLIC_CSS = '''<style>
[data-testid="stSidebar"], [data-testid="stSidebarNav"], [data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"] {display:none!important}
</style>'''
LANDING_CSS = '''<style>
[data-testid="stMainBlockContainer"], .main .block-container {max-width:1180px;padding:2rem 2rem 3rem;}
.siq-public {font-family:inherit;color:#173248;line-height:1.65;}
.siq-public * {box-sizing:border-box;}
.siq-public h1,.siq-public h2,.siq-public h3,.siq-public p {margin:0;}
.siq-public .brand {font-size:2rem;font-weight:800;letter-spacing:-.06em;color:#142e44;line-height:1.2;}
.siq-public .brand b {color:#087f79;}
.siq-public .overline {font-size:.75rem;text-transform:uppercase;letter-spacing:.14em;font-weight:750;color:#087f79;}
.siq-public .hero {display:grid;grid-template-columns:1.13fr 1fr;gap:2.4rem;align-items:center;background:linear-gradient(135deg,#10263d,#183e54);border-radius:24px;padding:clamp(1.4rem,4vw,3.2rem);color:#e8f2f6;}
.siq-public .hero h1 {font-size:clamp(2.25rem,4.1vw,3.65rem);line-height:1.08;letter-spacing:-.045em;font-weight:800;color:white;margin:.8rem 0 1.2rem;}
.siq-public .hero p {font-size:1.08rem;color:#d8e7ee;}
.siq-public .hero .overline {color:#7fe2d3;}
.siq-public .proof {font-size:.8rem;margin-top:1.3rem;color:#a9d9d8;}
.siq-public .demo {background:#f5fafb;border:1px solid #dae7ec;border-radius:17px;padding:1.2rem;color:#173248;box-shadow:0 20px 38px #081c2f50;}
.siq-public .demo h3 {font-size:1.05rem;color:#173248;}
.siq-public .demo-note {font-size:.72rem;color:#536b7b;margin:.3rem 0 1rem;}
.siq-public .metrics {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.55rem;}
.siq-public .metric {background:#fff;border:1px solid #dce5ed;border-radius:10px;padding:.75rem .6rem;}
.siq-public .metric small {font-size:.7rem;color:#53677a;display:block;}
.siq-public .metric strong {font-size:clamp(1rem,1.7vw,1.45rem);color:#10263d;display:block;white-space:nowrap;}
.siq-public .bars {margin-top:1.05rem;display:grid;gap:.5rem;}
.siq-public .bar {display:grid;grid-template-columns:85px 1fr 30px;align-items:center;gap:.5rem;font-size:.76rem;}
.siq-public .track {background:#e0e9ee;border-radius:5px;height:8px;overflow:hidden;}
.siq-public .track i {display:block;height:100%;background:#087f79;border-radius:5px;}
.siq-public .section {margin:2.7rem 0 .5rem;}
.siq-public .section h2 {font-size:clamp(1.6rem,2.7vw,2.35rem);line-height:1.2;letter-spacing:-.035em;color:#10263d;margin:.45rem 0 .65rem;}
.siq-public .intro {max-width:790px;color:#52687a;margin-bottom:1.3rem!important;}
.siq-public .cards {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1rem;}
.siq-public .tile {background:#fff;border:1px solid #dce5ed;border-radius:15px;padding:1.25rem;box-shadow:0 3px 12px #10263d08;}
.siq-public .tile h3 {font-size:1.13rem;color:#10263d;margin:.65rem 0 .45rem;line-height:1.3;}
.siq-public .tile p {font-size:.93rem;color:#52687a;}
.siq-public .index {display:inline-block;background:#e5f4f0;color:#076762;border-radius:8px;padding:.3rem .65rem;font-weight:800;font-size:.8rem;}
.siq-public .how {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.8rem;}
.siq-public .step {display:flex;gap:1rem;align-items:flex-start;background:#fff;border:1px solid #dce5ed;padding:1.15rem;border-radius:13px;}
.siq-public .number {flex:0 0 2.3rem;text-align:center;line-height:2.3rem;background:#087f79;color:white;border-radius:50%;font-weight:800;}
.siq-public .step h3 {font-size:1.03rem;color:#10263d;margin-bottom:.25rem;}
.siq-public .step p {font-size:.91rem;color:#52687a;}
.siq-public .price {font-size:1.8rem;color:#10263d;font-weight:800;line-height:1.3;margin:.5rem 0;}
.siq-public .price small {font-size:.75rem;font-weight:500;color:#52687a;}
.siq-public .pro {border-top:4px solid #087f79;}
.siq-public .notice {border-left:4px solid #087f79;background:#e8f3f1;border-radius:8px;padding:1rem;margin-top:1rem;font-size:.9rem;}
.siq-public details {background:#fff;border:1px solid #dce5ed;border-radius:10px;padding:.9rem 1.1rem;margin:.65rem 0;}
.siq-public summary {font-weight:700;cursor:pointer;color:#10263d;}
.siq-public details p {margin:.65rem 0 .15rem;color:#52687a;font-size:.94rem;}
.siq-public .closing {background:#10263d;border-radius:18px;padding:2rem;color:#dbe8ee;text-align:center;margin-top:2.8rem;}
.siq-public .closing h2 {color:white;font-size:1.9rem;line-height:1.2;margin-bottom:.65rem;}
.siq-public .footer {font-size:.78rem;color:#52687a;border-top:1px solid #dce5ed;padding-top:1.1rem;margin-top:1.6rem;}
@media(max-width:800px){.siq-public .hero{grid-template-columns:1fr;gap:1.5rem}.siq-public .cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:520px){[data-testid="stMainBlockContainer"], .main .block-container{padding:1.5rem 1rem 2rem}.siq-public .cards,.siq-public .how{grid-template-columns:1fr}.siq-public .metric{padding:.6rem .4rem}.siq-public .bar{grid-template-columns:70px 1fr 25px}.siq-public .demo{padding:.85rem}}
</style>'''

HERO = '''<div class="siq-public"><div class="hero"><div>
<div class="overline">Business &amp; financial intelligence</div><h1>Turn business data into strategic decisions.</h1>
<p>Know how your business is performing, uncover weaknesses and turn your findings into an actionable improvement plan. No advanced financial or analytical expertise required.</p>
<div class="proof">Excel-powered KPI automation &bull; Financial diagnostics &bull; Executive reports</div></div>
<div class="demo"><h3>Business intelligence overview</h3><div class="demo-note">Illustrative assessment &middot; fictional data only</div>
<div class="metrics"><div class="metric"><small>Revenue growth</small><strong>28.57%</strong></div><div class="metric"><small>Profit margin</small><strong>30.00%</strong></div><div class="metric"><small>Business health</small><strong>2.71/5</strong></div></div>
<div class="bars"><div class="bar"><span>Financial</span><div class="track"><i style="width:90%"></i></div><strong>4.5</strong></div><div class="bar"><span>Customer</span><div class="track"><i style="width:60%;background:#b07721"></i></div><strong>3.0</strong></div><div class="bar"><span>Operations</span><div class="track"><i style="width:20%;background:#b13b3b"></i></div><strong>1.0</strong></div><div class="bar"><span>People</span><div class="track"><i style="width:20%;background:#b13b3b"></i></div><strong>1.0</strong></div></div>
<div class="demo-note" style="margin:1rem 0 0">Provisional BHI &middot; 85% weighted pillar coverage &middot; Strategy not assessed</div></div></div></div>'''

FEATURES = [
('01','Automatic KPI calculations','Supply ordinary revenue, cost, customer and employee figures in Excel. StratIQ calculates five performance indicators for you.'),
('02','Financial intelligence','Assess revenue trends, margins, liquidity, leverage and cash flow from supplied financial statements. Identify data reconciliation concerns.'),
('03','Business health assessment','Understand performance across configured business pillars using a transparent, coverage-aware Business Health Index.'),
('04','Risk, SWOT and reference comparison','Identify weak performance areas, compare configured reference scores and investigate the causes. References are indicative, not verified market benchmarks.'),
('05','AI advisory workspace','Explore saved financial findings and AI-assisted interpretation on eligible plans. Recommendations require management validation.'),
('06','Executive diagnostic reports','Prepare professional PDF reports with key findings, risk priorities, recommendations and a proposed 30-60-90 day roadmap.'),
]
AUDIENCES = [
('SME owners &amp; entrepreneurs','Understand the health of your business without calculating ratios yourself.'),
('CEOs &amp; managing directors','Prioritise management decisions and focus resources on critical performance gaps.'),
('CFOs &amp; finance teams','Review financial trends, reconcile unusual figures and support planning.'),
('Business &amp; financial analysts','Standardise recurring diagnostics and reduce manual calculations.'),
('Management consultants','Create structured client assessments and professional advisory outputs.'),
('Corporate organisations','Establish a repeatable review process across business units and reporting periods.'),
]
STEPS = [
('Request access','Register, obtain administrator approval and arrange your subscription.'),
('Create a company review','Enter the company name and select the appropriate industry.'),
('Upload your business data','Download and complete the KPI Excel template. Add financial statements in Financial Analyzer where available.'),
('Review your calculated results','Preview and confirm the five KPI values, then open the scoring dashboard for your business health assessment.'),
('Explore improvement priorities','Review weaknesses, SWOT, risks and recommendations. AI advisory is available on eligible plans.'),
('Prepare your executive report','Download the PDF within your plan allowance and use the proposed roadmap to guide management action.'),
]

def public_chrome():
    st.markdown(PUBLIC_CSS, unsafe_allow_html=True)


def _html(content):
    st.markdown(dedent(content).strip(), unsafe_allow_html=True)


def _cta(key):
    a,b = st.columns(2)
    if a.button('Get started — request access', key=key+'_register', type='primary', use_container_width=True):
        st.switch_page('pages/Register.py')
        st.stop()
    if b.button('Sign in to StratIQ', key=key+'_login', use_container_width=True):
        st.switch_page('pages/Login.py')
        st.stop()


def render_landing():
    public_chrome()
    _html(LANDING_CSS)
    _html('<div class="siq-public"><div class="brand">Strat<b>IQ</b></div><div class="overline">A Chumcred Limited product</div></div>')
    _html(HERO)
    _cta('landing_top')
    cards=''.join(f'<article class="tile"><span class="index">{n}</span><h3>{h}</h3><p>{d}</p></article>' for n,h,d in FEATURES)
    _html(f'<section class="siq-public"><div class="section"><div class="overline">Capabilities</div><h2>Everything you need to assess your business</h2><p class="intro">From raw data to management priorities, StratIQ makes structured business diagnostics more accessible.</p><div class="cards">{cards}</div></div></section>')
    cards=''.join(f'<article class="tile"><h3>{h}</h3><p>{d}</p></article>' for h,d in AUDIENCES)
    _html(f'<section class="siq-public"><div class="section"><div class="overline">Built for decision-makers</div><h2>Who should use StratIQ?</h2><p class="intro">For professionals and organisations that want to move from scattered records to evidence-led action.</p><div class="cards">{cards}</div></div></section>')
    cards=''.join(f'<article class="step"><span class="number">{i}</span><div><h3>{h}</h3><p>{d}</p></div></article>' for i,(h,d) in enumerate(STEPS,1))
    _html(f'<section class="siq-public"><div class="section"><div class="overline">Your first assessment</div><h2>How StratIQ works</h2><p class="intro">You supply the business figures. StratIQ calculates, assesses and reports.</p><div class="how">{cards}</div></div></section>')
    _html('''<section class="siq-public"><div class="section"><div class="overline">Choose your annual plan</div><h2>Transparent subscription options</h2><p class="intro">Both CEO and Analyst accounts receive their approved plan entitlements. Access is account-based.</p><div class="cards"><article class="tile"><h3>Starter</h3><div class="price">₦50,000 <small>/ year</small></div><p>3 company reviews<br>3 executive PDF preparations<br>KPI and financial diagnostics<br>AI Advisor not included</p></article><article class="tile pro"><h3>Pro</h3><div class="price">₦250,000 <small>/ year</small></div><p>20 company reviews<br>50 executive PDF preparations<br>KPI and financial diagnostics<br>AI Advisor included</p></article><article class="tile"><h3>Enterprise</h3><div class="price">₦2,000,000 <small>/ year</small></div><p>999 company reviews<br>999 executive PDF preparations<br>KPI and financial diagnostics<br>AI Advisor included</p></article></div><div class="notice">Registration and subscription activation require administrator approval. Payment is arranged externally; no online payment is collected here. Review allowances count reviews owned by the account; each new report preparation consumes an export.</div></div></section>''')
    _html('''<section class="siq-public"><div class="section"><div class="overline">Frequently asked questions</div><h2>Before you get started</h2><details><summary>Do I need to know how to calculate KPIs?</summary><p>No. Enter nine underlying business figures for a completed 12-month period in the supplied Excel template. StratIQ calculates customer churn, revenue growth, profit margin, operating cost ratio and employee attrition. Manual entry remains available.</p></details><details><summary>Can I start without full financial statements?</summary><p>Yes. Start with available KPI information. Financial analysis requires the relevant statements; unavailable data is not treated as zero. The business health assessment may be provisional.</p></details><details><summary>Will other customers see my company records?</summary><p>Customer accounts are restricted to their own reviews. Authorised administrators have administrative access.</p></details><details><summary>Does StratIQ replace an accountant or auditor?</summary><p>No. It supports analysis and management decisions. Results depend on the quality of the supplied data; reconcile warnings and validate recommendations before relying on them. Reports are not audit or assurance opinions.</p></details></div><div class="closing"><h2>Understand your business. Decide with evidence.</h2><p>Request access and begin your first structured business assessment.</p></div></section>''')
    _cta('landing_bottom')
    _html('<div class="siq-public"><div class="footer">StratIQ &middot; Business &amp; Financial Intelligence &middot; Chumcred Limited</div></div>')
