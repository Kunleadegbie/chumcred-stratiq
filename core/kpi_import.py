"""V2.2.9.3. Calculate assessment percentages from a validated annual KPI workbook.
No spreadsheet formulas are evaluated on the server. Import and audit are atomic.
"""
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
import math
import re
from uuid import uuid4
from zipfile import ZipFile, BadZipFile

from openpyxl import load_workbook
from core.commercial_controls import transaction, _review, _audit
from core.financial_engine import analyze_financials, derive_financial_kpis
from core.kpi_registry import load_kpis

VERSION = 'STRATIQ-KPI-1'
SHEET = 'KPI Inputs'
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_EXPANDED_BYTES = 12 * 1024 * 1024
FIELDS = (
    ('opening_customers', 'Customers at start of year'),
    ('lost_customers', 'Opening customers lost'),
    ('prior_revenue', 'Revenue – previous year'),
    ('current_revenue', 'Revenue – current year'),
    ('net_profit', 'Net profit after tax – current year'),
    ('operating_costs', 'Operating costs – current year'),
    ('opening_employees', 'Employees at start of year'),
    ('closing_employees', 'Employees at end of year'),
    ('employee_leavers', 'Employees who left during year'),
)
COUNTS = {'opening_customers','lost_customers','opening_employees','closing_employees','employee_leavers'}
KPI_LABELS = {
    'CUST_CHURN':'Customer Churn Rate', 'FIN_REV_GROWTH':'Revenue Growth (YoY)',
    'FIN_PROFIT_MARGIN':'Profit Margin', 'OPS_COST_RATIO':'Operating Cost Ratio',
    'PEOPLE_ATTRITION':'Employee Attrition Rate',
}

class KPIImportError(ValueError):
    pass


def calculate(raw):
    """Use percent-point values compatible with the existing scoring engine."""
    values = {}
    for key, label in FIELDS:
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) or abs(v)>1e15:
            raise KPIImportError(f'{label}: enter a finite numeric value (not a formula or text).')
        if key != 'net_profit' and v < 0:
            raise KPIImportError(f'{label}: a negative value is not permitted.')
        if key in COUNTS and v != int(v):
            raise KPIImportError(f'{label}: enter a whole-number count.')
        values[key] = float(v)
    x = values
    if x['opening_customers'] <= 0:
        raise KPIImportError('Opening customer count must be greater than zero.')
    if x['lost_customers'] > x['opening_customers']:
        raise KPIImportError('Opening customers lost cannot exceed the opening customer count.')
    if x['prior_revenue'] <= 0 or x['current_revenue'] <= 0:
        raise KPIImportError('Both revenue figures must be greater than zero to calculate all five KPIs.')
    avg = (x['opening_employees'] + x['closing_employees']) / 2
    if avg <= 0:
        raise KPIImportError('Average opening and closing headcount must be greater than zero.')
    result = {
        'CUST_CHURN': round(100*x['lost_customers']/x['opening_customers'],2),
        'FIN_REV_GROWTH': round(((x['current_revenue']-x['prior_revenue'])/x['prior_revenue'])*100,2),
        'FIN_PROFIT_MARGIN': round((x['net_profit']/x['current_revenue'])*100,2),
        'OPS_COST_RATIO': round((x['operating_costs']/x['current_revenue'])*100,2),
        'PEOPLE_ATTRITION': round((x['employee_leavers']/avg)*100,2),
    }
    configured = load_kpis()
    for k,v in result.items():
        if k not in configured or not math.isfinite(v):
            raise KPIImportError('Calculated KPI is unavailable in the current configuration.')
        cfg = configured[k]
        if (cfg.get('min_value') is not None and v < float(cfg['min_value'])) or (cfg.get('max_value') is not None and v > float(cfg['max_value'])):
            raise KPIImportError(f'{KPI_LABELS[k]} is outside its configured input range.')
    return result


def read_workbook(blob):
    if not isinstance(blob, bytes) or not blob or len(blob)>MAX_FILE_BYTES:
        raise KPIImportError('Upload a completed .xlsx template no larger than 2 MB.')
    try:
        with ZipFile(BytesIO(blob)) as archive:
            entries=archive.infolist()
            if len(entries)>150 or sum(e.file_size for e in entries)>MAX_EXPANDED_BYTES:
                raise KPIImportError('The workbook expands beyond the permitted size.')
            if any(e.flag_bits & 1 or 'vbaproject' in e.filename.lower() for e in entries):
                raise KPIImportError('Encrypted or macro-enabled workbooks are not supported.')
        wb=load_workbook(BytesIO(blob), read_only=True, data_only=False, keep_links=False)
        try:
            if SHEET not in wb.sheetnames:
                raise KPIImportError('Use the StratIQ template without renaming its KPI Inputs sheet.')
            sheet=wb[SHEET]
            rows=list(sheet.iter_rows(min_row=3,max_row=17,min_col=1,max_col=2))
            def read(n):
                a,b=rows[n-3]
                if b.data_type in ('f','e'):
                    raise KPIImportError(f'Row {n}: paste a literal value, not a formula or Excel error.')
                return a.value,b.value
            if read(3)!=('Template version',VERSION) or read(8)!=('Source figure','Your data'):
                raise KPIImportError('Template version or layout is incorrect. Download a fresh template.')
            meta={}
            for n, label, key in [(4,'Financial year end','period_end'),(5,'Currency','currency'),(6,'Amount scale','scale')]:
                actual,value=read(n)
                if actual!=label:
                    raise KPIImportError('Template metadata rows were modified.')
                meta[key]=value
            raw={}
            for n,(key,label) in enumerate(FIELDS,9):
                actual,value=read(n)
                if actual!=label:
                    raise KPIImportError(f'Template row {n} was changed. Download a fresh template.')
                raw[key]=value
        finally:
            wb.close()
    except KPIImportError:
        raise
    except Exception as exc:
        raise KPIImportError('The Excel file could not be read. Use the unmodified .xlsx template.') from exc
    p=meta['period_end']
    try:
        if isinstance(p,datetime): p=p.date()
        elif isinstance(p,str): p=date.fromisoformat(p.strip())
        if not isinstance(p,date): raise ValueError()
    except (TypeError,ValueError):
        raise KPIImportError('Enter the financial year-end date as YYYY-MM-DD.')
    currency=str(meta['currency'] or '').strip().upper()
    if not re.fullmatch('[A-Z]{3}',currency):
        raise KPIImportError('Enter a three-letter currency code, such as NGN.')
    scale=str(meta['scale'] or '').strip()
    if scale not in ('Units','Thousands','Millions','Billions'):
        raise KPIImportError('Choose Units, Thousands, Millions or Billions as the amount scale.')
    result=calculate(raw)
    return {'source_sha256':sha256(blob).hexdigest(),'template':VERSION,'period_end':p.isoformat(),
            'currency':currency,'scale':scale,'raw':raw,'values':result}


def _existing(c,rid):
    return {r['kpi_id']:r['value'] for r in c.execute('SELECT kpi_id,value FROM kpi_inputs WHERE review_id=? ORDER BY id',(rid,)) if r['kpi_id'] in KPI_LABELS}


def _financial_check(c,rid,values):
    row=c.execute('SELECT payload FROM financial_raw WHERE review_id=? AND payload IS NOT NULL ORDER BY id DESC LIMIT 1',(rid,)).fetchone()
    if not row:
        if c.execute('SELECT 1 FROM financial_raw WHERE review_id=? LIMIT 1',(rid,)).fetchone():
            raise KPIImportError('Legacy financial records exist. Review or reconcile them in Financial Analyzer before importing all five KPIs.')
        return False
    try:
        raw=json.loads(row['payload'])
        if not isinstance(raw,dict): raise ValueError()
    except (TypeError,ValueError):
        raise KPIImportError('Saved financial data could not be verified. Reconcile it in Financial Analyzer first.')
    known=derive_financial_kpis(analyze_financials(raw))
    mismatch=[KPI_LABELS[k] for k,v in known.items() if k in values and abs(values[k]-v)>0.005]
    if mismatch:
        raise KPIImportError('The workbook conflicts with saved Financial Analyzer ratios: '+', '.join(mismatch)+'. Reconcile the source figures or use a different review; nothing has been saved.')
    return bool(known)


def preview_import(uid,rid,blob):
    data=read_workbook(blob)
    with transaction() as c:
        _review(c,int(uid),int(rid))
        data['existing']=_existing(c,int(rid))
        data['financial_match']=_financial_check(c,int(rid),data['values'])
    return data


def save_import(uid,rid,blob,expected):
    uid,rid=int(uid),int(rid)
    data=read_workbook(blob)
    if data['source_sha256']!=expected.get('source_sha256'):
        raise KPIImportError('The workbook changed; preview it again before saving.')
    with transaction(True) as c:
        account=_review(c,uid,rid)
        if _existing(c,rid)!=expected.get('existing'):
            raise KPIImportError('Saved KPI values changed since preview. Review the current values and confirm again.')
        _financial_check(c,rid,data['values'])
        for k,v in data['values'].items():
            c.execute('DELETE FROM kpi_inputs WHERE review_id=? AND kpi_id=?',(rid,k))
            c.execute('INSERT INTO kpi_inputs(review_id,kpi_id,value,updated_at) VALUES (?,?,?,CURRENT_TIMESTAMP)',(rid,k,v))
        _audit(c)
        # Keep raw source figures and period metadata as evidence, not uploaded file bytes.
        detail=json.dumps({**data,'role':account['role']},ensure_ascii=False,allow_nan=False,separators=(',',':'))
        c.execute('INSERT INTO stratiq_control_events(event_id,event_type,actor_id,subject_id,review_id,detail) VALUES (?,?,?,?,?,?)',
                  (str(uuid4()),'kpi_imported',uid,uid,rid,detail))
    return data['values']
