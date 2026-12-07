"""Explicit one-time administrator provisioning, never a default password."""
import os
from db.repository import create_user, get_user_by_email
from services.auth import hash_password

if __name__ == "__main__":
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not email or len(password) < 12 or get_user_by_email(email):
        raise SystemExit("Explicit new admin email and strong password required; existing account not modified.")
    create_user(email=email, name="System Administrator", password_hash=hash_password(password), role="Admin", is_active=1)
    print("Administrator created.")
