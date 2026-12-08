"""Existing public billing helpers backed by current account and plan data."""
from core.commercial_controls import PLANS, plan_view, active_account, check_advisor, AccessDenied

def load_plans(): return dict(PLANS)

def get_active_plan(user_id):
    try: return plan_view(user_id)
    except AccessDenied: return None

def can_create_review(user_id, role=None):
    try:
        account=active_account(user_id)
        if account['role']=='Admin': return True
        if account['role'] not in ('CEO','Analyst'): return False
        plan=plan_view(user_id)
        return bool(plan and plan['used_reviews']<plan['max_reviews'])
    except AccessDenied: return False

def can_export(user_id):
    try:
        account=active_account(user_id)
        if account['role']=='Admin': return True
        if account['role'] not in ('CEO','Analyst'): return False
        plan=plan_view(user_id)
        return bool(plan and plan['used_exports']<plan['max_exports'])
    except AccessDenied: return False

def can_use_advisor(user_id,role=None):
    try: return check_advisor(user_id)
    except AccessDenied: return False
