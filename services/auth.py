
import os
import hashlib
import hmac
import streamlit as st

from db.repository import get_user_by_email


def get_auth_secret(name: str, default: str) -> str:
    """
    Read authentication configuration from environment variables.
    Fall back to Streamlit secrets when available.
    """

    env_value = os.environ.get(name)

    if env_value is not None:
        return env_value

    try:
        return st.secrets.get(name, default)
    except Exception:
        return default


def hash_password(password: str) -> str:
    salt = get_auth_secret("AUTH_SALT", "change_me_salt")
    pepper = get_auth_secret("AUTH_PEPPER", "change_me_pepper")

    return hashlib.sha256(
        (password + salt + pepper).encode("utf-8")
    ).hexdigest()


def check_password(password: str, password_hash: str) -> bool:
    calculated_hash = hash_password(password)

    return hmac.compare_digest(
        calculated_hash,
        password_hash or ""
    )


def authenticate(email: str, password: str):
    """
    Returns:
      {id, email, name, role} on success
      None on invalid credentials
      "PENDING" when inactive user tries to login (non-admin)
    """

    user = get_user_by_email(email)

    if not user:
        return None

    user_id, _, name, pw_hash, role, active = user

    if not check_password(password, pw_hash):
        return None

    role_norm = (role or "").strip().lower()

    # Allow Admin/CEO login even if inactive.
    if role_norm not in ("admin", "ceo"):
        if int(active or 0) != 1:
            return "PENDING"

    return {
        "id": user_id,
        "email": email.strip(),
        "name": name or "",
        "role": role or "User"
    }
