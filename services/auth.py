
import os
import hashlib
import hmac
import secrets
import streamlit as st

from db.repository import get_user_by_email, get_conn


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


def _legacy_hash(password):
    salt = get_auth_secret("AUTH_SALT", "change_me_salt")
    pepper = get_auth_secret("AUTH_PEPPER", "change_me_pepper")
    return hashlib.sha256((password + salt + pepper).encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    iterations = 600_000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def check_password(password: str, password_hash: str) -> bool:
    if not isinstance(password_hash,str) or len(password)>256:
        return False
    if password_hash.startswith("pbkdf2_sha256$"):
        try:
            _, rounds, salt, expected = password_hash.split("$")
            count = int(rounds)
            if count != 600_000 or len(salt)!=32 or len(expected)!=64:
                return False
            calculated=hashlib.pbkdf2_hmac("sha256",password.encode("utf-8"),bytes.fromhex(salt),count)
            return hmac.compare_digest(calculated,bytes.fromhex(expected))
        except (ValueError,TypeError):
            return False
    return hmac.compare_digest(_legacy_hash(password),password_hash)


def _upgrade_password(user_id,password,old):
    if old.startswith("pbkdf2_sha256$"):
        return True
    new=hash_password(password)
    conn=get_conn()
    try:
        result=conn.execute("UPDATE users SET password_hash=? WHERE id=? AND password_hash=? AND is_active=1",(new,user_id,old))
        conn.commit()
        return result.rowcount==1
    finally:
        conn.close()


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

    if int(active or 0) != 1 or role_norm not in ("admin", "ceo", "analyst"):
        return "PENDING"

    if not _upgrade_password(user_id, password, pw_hash):
        return None

    return {
        "id": user_id,
        "email": email.strip(),
        "name": name or "",
        "role": role or "User"
    }
