"""V2.2.9.1: server-side account, entitlement and usage controls.
All writes use the existing database path and short SQLite write transactions.
"""
from contextlib import contextmanager
from datetime import date, timedelta
from uuid import UUID
import json
from pathlib import Path
from db.repository import get_conn

PLANS = json.loads((Path(__file__).resolve().parents[1]/'data/plans.json').read_text())
ROLES = {'Admin','CEO','Analyst'}

class AccessDenied(Exception):
    pass

@contextmanager
def transaction(write=False):
    conn = get_conn()
    try:
        if write:
            conn.execute('BEGIN IMMEDIATE')
        yield conn
        if write:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def _account(c, uid, allowed=ROLES):
    row = c.execute('SELECT id,email,full_name,role,is_active FROM users WHERE id=?',(uid,)).fetchone()
    if not row or row['role'] not in allowed or int(row['is_active'] or 0)!=1:
        raise AccessDenied('Account is inactive or not authorised.')
    return dict(row)

def active_account(uid):
    with transaction() as c:
        return _account(c,uid)

def _review(c, uid, rid, allowed=ROLES):
    account = _account(c,uid,allowed)
    row = c.execute('SELECT created_by FROM reviews WHERE id=?',(rid,)).fetchone()
    if not row or (account['role']!='Admin' and row['created_by']!=uid):
        raise AccessDenied('This review is not assigned to your account.')
    return account

def assert_review(uid,rid,allowed=ROLES):
    with transaction() as c:
        return _review(c,int(uid),int(rid),allowed)

def _subscription(c,uid):
    row=c.execute('SELECT * FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1',(uid,)).fetchone()
    if not row or not row['is_active'] or row['plan'] not in PLANS:
        return None
    try:
        if not date.fromisoformat(row['start_date'])<=date.today()<=date.fromisoformat(row['end_date']):
            return None
    except (ValueError,TypeError):
        return None
    return dict(row)

def _limit(sub,new,legacy):
    # Legacy aliases are supported, but never grant more than the configured plan.
    limits=[int(sub[k]) for k in (new,legacy) if sub.get(k) is not None and int(sub[k])>0]
    return min([int(PLANS[sub['plan']][new]),*limits]) if limits else 0

def _export_entitlement(c, uid,rid):
    account=_review(c,uid,rid,{'Admin','CEO'})
    if account['role']=='Admin':
        return ('Admin',)
    sub=_subscription(c,uid)
    if not sub or not sub['export_enabled'] or int(sub['exports_used'] or 0)>=_limit(sub,'max_exports','export_limit'):
        raise AccessDenied('No active export entitlement or export quota exhausted.')
    return ('CEO',sub['id'],sub['plan'],sub['start_date'],sub['end_date'])

def check_export(uid,rid):
    with transaction() as c:
        return _export_entitlement(c,int(uid),int(rid))

def _audit(c):
    c.execute('''CREATE TABLE IF NOT EXISTS stratiq_control_events (
        event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, actor_id INTEGER NOT NULL,
        subject_id INTEGER NOT NULL, review_id INTEGER, detail TEXT NOT NULL, plan TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')

def record_export(uid,rid,request_id,expected):
    """One successful PDF preparation per unique request; quota checked under write lock."""
    uid,rid=int(uid),int(rid)
    request_id=str(UUID(str(request_id)))
    with transaction(True) as c:
        _review(c,uid,rid,{'Admin','CEO'})
        _audit(c)
        if c.execute('SELECT 1 FROM stratiq_control_events WHERE event_id=?',(request_id,)).fetchone():
            raise AccessDenied('This export request has already been recorded.')
        actual=_export_entitlement(c,uid,rid)
        if actual!=expected:
            raise AccessDenied('Export entitlement changed during preparation. Retry.')
        if actual[0]!='Admin':
            c.execute('UPDATE subscriptions SET exports_used=COALESCE(exports_used,0)+1, updated_at=CURRENT_TIMESTAMP WHERE id=?',(actual[1],))
        c.execute('INSERT INTO stratiq_control_events(event_id,event_type,actor_id,subject_id,review_id,detail) VALUES (?,?,?,?,?,?)',
                  (request_id,'pdf_prepared',uid,uid,rid,actual[0]))

def check_advisor(uid):
    with transaction() as c:
        account=_account(c,int(uid))
        if account['role']=='Admin': return True
        sub=_subscription(c,int(uid))
        return bool(sub and PLANS[sub['plan']]['advisor'])

def create_review_authorized(uid,company,industry):
    uid=int(uid)
    with transaction(True) as c:
        account=_account(c,uid,{'Admin','Analyst'})
        if account['role']!='Admin':
            sub=_subscription(c,uid)
            used=c.execute('SELECT COUNT(*) FROM reviews WHERE created_by=?',(uid,)).fetchone()[0]
            if not sub or used>=_limit(sub,'max_reviews','reviews_limit'):
                raise AccessDenied('No active review entitlement or review limit reached.')
        return c.execute('INSERT INTO reviews(company_name,industry,created_by) VALUES (?,?,?)',(company,industry,uid)).lastrowid

def approve_subscription(actor,target,plan,reference,request_id):
    """Admin records external payment/approved exception. No payment processing here."""
    actor,target=int(actor),int(target)
    reference=reference.strip()
    if plan not in PLANS or not 5<=len(reference)<=200 or actor==target:
        raise AccessDenied('Select a valid plan, another account and a verification reference.')
    request_id=str(UUID(str(request_id)))
    with transaction(True) as c:
        _account(c,actor,{'Admin'}); _account(c,target,{'CEO','Analyst'})
        _audit(c)
        if c.execute('SELECT 1 FROM stratiq_control_events WHERE event_id=?',(request_id,)).fetchone():
            raise AccessDenied('Approval already recorded.')
        if _subscription(c,target):
            raise AccessDenied('Active plans cannot be replaced or reset here. Renew after expiry.')
        if c.execute("SELECT 1 FROM stratiq_control_events WHERE event_type='subscription_approved' AND detail=?",(reference,)).fetchone():
            raise AccessDenied('This approval reference has already been used.')
        p=PLANS[plan]; start=date.today(); end=start+timedelta(days=364)
        values=(plan,start.isoformat(),end.isoformat(),p['max_reviews'],p['max_exports'],p['max_exports'],p['max_reviews'])
        row=c.execute('SELECT id FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1',(target,)).fetchone()
        if row:
            c.execute('''UPDATE subscriptions SET plan=?,start_date=?,end_date=?,max_reviews=?,max_exports=?,export_limit=?,reviews_limit=?,is_active=1,export_enabled=1,exports_used=0,updated_at=CURRENT_TIMESTAMP WHERE id=?''',(*values,row['id']))
        else:
            c.execute('''INSERT INTO subscriptions(plan,start_date,end_date,max_reviews,max_exports,export_limit,reviews_limit,is_active,export_enabled,exports_used,user_id) VALUES (?,?,?,?,?,?,?,1,1,0,?)''',(*values,target))
        c.execute('INSERT INTO stratiq_control_events(event_id,event_type,actor_id,subject_id,detail,plan) VALUES (?,?,?,?,?,?)',(request_id,'subscription_approved',actor,target,reference,plan))

def plan_view(uid):
    with transaction() as c:
        _account(c,int(uid))
        sub=_subscription(c,int(uid))
        if not sub: return None
        sub['max_reviews']=_limit(sub,'max_reviews','reviews_limit')
        sub['max_exports']=_limit(sub,'max_exports','export_limit') if sub['export_enabled'] else 0
        sub['used_reviews']=c.execute('SELECT COUNT(*) FROM reviews WHERE created_by=?',(uid,)).fetchone()[0]
        sub['used_exports']=int(sub['exports_used'] or 0)
        return sub

def validate_prepared(uid,rid,expected):
    """Re-download is permitted without remaining quota but not after role/plan changes."""
    with transaction() as c:
        account=_review(c,int(uid),int(rid),{'Admin','CEO'})
        if account['role']=='Admin': current=('Admin',)
        else:
            sub=_subscription(c,int(uid))
            if not sub or not sub['export_enabled']:
                raise AccessDenied('Export entitlement is no longer active.')
            current=('CEO',sub['id'],sub['plan'],sub['start_date'],sub['end_date'])
        if current!=expected:
            raise AccessDenied('Export entitlement changed. Prepare a new report.')
