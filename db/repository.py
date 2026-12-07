# db/repository.py
import os
import json
import sqlite3
import hashlib
from pathlib import Path
from datetime import datetime


# ==================================================
# DATABASE PATH + CONNECTION
# ==================================================

BASE_DIR = Path(__file__).resolve().parents[1]  # project root
DEFAULT_DB_PATH = BASE_DIR / "data" / "app.db"

# Railway production must prefer the persistent-volume path. Keep DB_PATH
# as a backwards-compatible fallback for older deployments/local setups.
configured_db_path = (
    os.environ.get("STRATIQ_DB_PATH")
    or os.environ.get("DB_PATH")
    or str(DEFAULT_DB_PATH)
)
DB_PATH = Path(configured_db_path).expanduser().resolve()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    _init_db(conn)
    return conn


# ==================================================
# SCHEMA INIT + SAFE MIGRATIONS
# ==================================================

def _table_exists(cur: sqlite3.Cursor, table: str) -> bool:
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    )
    return cur.fetchone() is not None


def _get_columns(cur: sqlite3.Cursor, table: str) -> set[str]:
    cur.execute(f"PRAGMA table_info({table})")
    return {row["name"] if isinstance(row, sqlite3.Row) else row[1] for row in cur.fetchall()}


def _ensure_column(cur: sqlite3.Cursor, table: str, col_name: str, col_def_sql: str):
    """
    Adds a column if missing.
    col_def_sql should be: "payload TEXT" etc.
    """
    cols = _get_columns(cur, table)
    if col_name not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col_def_sql}")



def _init_db(conn: sqlite3.Connection):
    """
    Create missing tables and apply additive, non-destructive migrations.

    Existing rows and legacy columns are deliberately retained. This is
    important for production databases created by earlier StratIQ versions.
    """
    cur = conn.cursor()

    # ---------- users ----------
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            full_name TEXT,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'User',
            is_active INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    _ensure_column(cur, "users", "full_name", "full_name TEXT")
    _ensure_column(cur, "users", "role", "role TEXT DEFAULT 'User'")
    _ensure_column(cur, "users", "is_active", "is_active INTEGER DEFAULT 0")
    _ensure_column(cur, "users", "created_at", "created_at TEXT")

    # ---------- reviews ----------
    cur.execute("""
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            industry TEXT NOT NULL,
            created_by INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Older schema.sql versions did not include created_by.
    _ensure_column(cur, "reviews", "created_by", "created_by INTEGER")
    _ensure_column(cur, "reviews", "created_at", "created_at TEXT")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_reviews_created_by ON reviews(created_by)"
    )

    # ---------- KPI inputs ----------
    cur.execute("""
        CREATE TABLE IF NOT EXISTS kpi_inputs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id INTEGER NOT NULL,
            kpi_id TEXT NOT NULL,
            value REAL DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    _ensure_column(cur, "kpi_inputs", "updated_at", "updated_at TEXT")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_kpi_inputs_review ON kpi_inputs(review_id)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_kpi_inputs_kpi ON kpi_inputs(kpi_id)"
    )

    # ---------- scores ----------
    cur.execute("""
        CREATE TABLE IF NOT EXISTS scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id INTEGER NOT NULL,
            kpi_id TEXT NOT NULL,
            raw_value REAL DEFAULT 0,
            score REAL DEFAULT 0,
            pillar TEXT DEFAULT 'UNKNOWN',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    _ensure_column(cur, "scores", "raw_value", "raw_value REAL")
    _ensure_column(cur, "scores", "score", "score REAL")
    _ensure_column(cur, "scores", "pillar", "pillar TEXT")
    _ensure_column(cur, "scores", "updated_at", "updated_at TEXT")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_scores_review ON scores(review_id)"
    )

    # ---------- financial raw data ----------
    # metric/value are retained for compatibility with the older row-per-
    # metric schema. Newer uploads are stored in the JSON payload column.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS financial_raw (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id INTEGER NOT NULL,
            metric TEXT,
            value TEXT,
            payload TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    _ensure_column(cur, "financial_raw", "payload", "payload TEXT")
    _ensure_column(cur, "financial_raw", "updated_at", "updated_at TEXT")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_financial_raw_review ON financial_raw(review_id)"
    )

    # ---------- subscriptions ----------
    # Both current and legacy field names are retained. This allows the
    # billing engine and older repository functions to work against the
    # same table without dropping or renaming existing columns.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL UNIQUE,
            plan TEXT DEFAULT 'free',
            start_date TEXT,
            end_date TEXT,
            is_active INTEGER DEFAULT 0,
            max_reviews INTEGER DEFAULT 0,
            max_exports INTEGER DEFAULT 0,
            export_enabled INTEGER DEFAULT 0,
            export_limit INTEGER DEFAULT 0,
            exports_used INTEGER DEFAULT 0,
            reviews_limit INTEGER DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    subscription_columns = {
        "plan": "plan TEXT DEFAULT 'free'",
        "start_date": "start_date TEXT",
        "end_date": "end_date TEXT",
        "is_active": "is_active INTEGER DEFAULT 0",
        "max_reviews": "max_reviews INTEGER DEFAULT 0",
        "max_exports": "max_exports INTEGER DEFAULT 0",
        "export_enabled": "export_enabled INTEGER DEFAULT 0",
        "export_limit": "export_limit INTEGER DEFAULT 0",
        "exports_used": "exports_used INTEGER DEFAULT 0",
        "reviews_limit": "reviews_limit INTEGER DEFAULT 0",
        "updated_at": "updated_at TEXT",
    }
    for column_name, column_definition in subscription_columns.items():
        _ensure_column(cur, "subscriptions", column_name, column_definition)
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id)"
    )

    # ---------- AI reports ----------
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ai_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id INTEGER NOT NULL,
            report_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    _ensure_column(cur, "ai_reports", "report_type", "report_type TEXT")
    _ensure_column(cur, "ai_reports", "payload", "payload TEXT")
    _ensure_column(cur, "ai_reports", "created_at", "created_at TEXT")
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_ai_reports_review_type
        ON ai_reports(review_id, report_type, id)
    """)

    # ---------- scoring summary ----------
    cur.execute("""
        CREATE TABLE IF NOT EXISTS score_summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id INTEGER NOT NULL,
            bhi REAL,
            pillar_averages TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_score_summaries_review
        ON score_summaries(review_id, id)
    """)

    conn.commit()



# ==================================================
# PASSWORD HELPERS (MUST MATCH services/auth.py)
# ==================================================

def _hash_password(password: str) -> str:
    # must match auth.py logic
    salt = os.environ.get("AUTH_SALT", "change_me_salt")
    pepper = os.environ.get("AUTH_PEPPER", "change_me_pepper")
    return hashlib.sha256((password + salt + pepper).encode("utf-8")).hexdigest()


def _looks_like_hash(s: str) -> bool:
    if not isinstance(s, str):
        return False
    if s.startswith("pbkdf2_sha256$"):
        try:
            _, rounds, salt, digest = s.split("$")
            return rounds == "600000" and len(bytes.fromhex(salt)) == 16 and len(bytes.fromhex(digest)) == 32 and len(salt)==32 and len(digest)==64
        except ValueError:
            return False
    if len(s) != 64:
        return False
    try:
        int(s, 16)
        return True
    except Exception:
        return False


# ==================================================
# USERS
# ==================================================

def get_user_by_email(email: str):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, email, full_name, password_hash, role, is_active
        FROM users
        WHERE lower(email)=lower(?)
        LIMIT 1
    """, (email.strip(),))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    # return tuple to match services/auth.py unpacking
    return (row["id"], row["email"], row["full_name"], row["password_hash"], row["role"], row["is_active"])



def create_user(
    email: str,
    password_or_hash: str = None,
    full_name: str = "",
    role: str = "User",
    is_active: int = 0,
    *,
    name: str = None,
    password_hash: str = None,
):
    """
    Create a user while supporting both repository call conventions.

    Supported forms include:
      create_user(email, password_or_hash, full_name, role, is_active)
      create_user(email=email, name=..., password_hash=..., role=..., is_active=...)
      create_user(email=email, full_name=..., password_or_hash=..., ...)
    """
    email_norm = (email or "").strip().lower()
    resolved_name = (full_name or name or "").strip()
    role_norm = (role or "User").strip() or "User"

    credential = password_hash if password_hash is not None else password_or_hash
    if not email_norm:
        raise ValueError("Email is required.")
    if credential is None or str(credential) == "":
        raise ValueError("A password or password hash is required.")

    # Admin and CEO accounts are active immediately.
    if role_norm.lower() in ("admin", "ceo"):
        is_active = 1

    credential = str(credential)
    stored_hash = credential if _looks_like_hash(credential) else _hash_password(credential)

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO users (email, full_name, password_hash, role, is_active)
            VALUES (?, ?, ?, ?, ?)
        """, (email_norm, resolved_name, stored_hash, role_norm, int(is_active)))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()



def approve_user(email: str):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE users SET is_active=1 WHERE lower(email)=lower(?)", (email.strip(),))
    conn.commit()
    conn.close()



def update_user_role(user_identifier, new_role: str):
    """
    Update a user's role. `user_identifier` may be a numeric user ID or email.
    Pending users are deactivated; all assigned operational roles are activated.
    """
    role = (new_role or "").strip()
    if not role:
        raise ValueError("A user role is required.")

    conn = get_conn()
    try:
        cur = conn.cursor()
        if isinstance(user_identifier, int):
            where_sql = "id=?"
            where_value = int(user_identifier)
        else:
            where_sql = "lower(email)=lower(?)"
            where_value = str(user_identifier or "").strip()
            if not where_value:
                raise ValueError("A user ID or email is required.")

        active_value = 0 if role.lower() == "pending" else 1
        cur.execute(
            f"UPDATE users SET role=?, is_active=? WHERE {where_sql}",
            (role, active_value, where_value),
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()




def get_user_subscription(user_id: int):
    """
    Return the current subscription in the shape expected by core.billing_engine.

    Returns None when the user has no subscription or when no subscription
    record exists. Legacy field aliases are included for older callers.
    """
    user_id = int(user_id)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT *
            FROM subscriptions
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 1
        """, (user_id,))
        row = cur.fetchone()
        if not row:
            return None

        cur.execute(
            "SELECT COUNT(*) AS total FROM reviews WHERE created_by=?",
            (user_id,),
        )
        used_reviews = int(cur.fetchone()["total"] or 0)

        keys = set(row.keys())

        def get_value(key, default=None):
            return row[key] if key in keys else default

        reviews_limit = get_value("reviews_limit", 0)
        max_reviews = get_value("max_reviews", 0)
        if max_reviews in (None, 0, "0"):
            max_reviews = reviews_limit or 0
        if reviews_limit in (None, 0, "0"):
            reviews_limit = max_reviews or 0

        export_limit = get_value("export_limit", 0)
        max_exports = get_value("max_exports", 0)
        if max_exports in (None, 0, "0"):
            max_exports = export_limit or 0
        if export_limit in (None, 0, "0"):
            export_limit = max_exports or 0

        exports_used = int(get_value("exports_used", 0) or 0)
        is_active = int(get_value("is_active", 0) or 0)
        export_enabled = int(
            get_value("export_enabled", 1 if int(max_exports or 0) > 0 else 0) or 0
        )

        return {
            "id": get_value("id"),
            "user_id": user_id,
            "plan": get_value("plan", "free") or "free",
            "start_date": get_value("start_date"),
            "end_date": get_value("end_date"),
            "is_active": is_active,
            "max_reviews": int(max_reviews or 0),
            "max_exports": int(max_exports or 0),
            "used_reviews": used_reviews,
            "used_exports": exports_used,
            # Legacy aliases used by earlier repository code.
            "export_enabled": export_enabled,
            "export_limit": int(export_limit or 0),
            "exports_used": exports_used,
            "reviews_limit": int(reviews_limit or 0),
        }
    finally:
        conn.close()




def increment_exports(user_id: int = None, review_id: int = None, export_type: str = None):
    """
    Increment the current user's export usage.

    `review_id` and `export_type` are accepted for compatibility with the
    Scoring Dashboard call signature. Export events are not written to a
    separate log table in this repository version.
    """
    if user_id is None:
        return 0

    user_id = int(user_id)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id
            FROM subscriptions
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 1
        """, (user_id,))
        row = cur.fetchone()

        if not row:
            cur.execute("""
                INSERT INTO subscriptions (
                    user_id, plan, start_date, end_date, is_active,
                    max_reviews, max_exports, export_enabled,
                    export_limit, exports_used, reviews_limit, updated_at
                )
                VALUES (?, 'free', NULL, NULL, 0, 0, 0, 0, 0, 0, 0, CURRENT_TIMESTAMP)
            """, (user_id,))
            subscription_id = cur.lastrowid
        else:
            subscription_id = row["id"]

        cur.execute("""
            UPDATE subscriptions
            SET exports_used=COALESCE(exports_used, 0) + 1,
                updated_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (subscription_id,))
        cur.execute(
            "SELECT exports_used FROM subscriptions WHERE id=?",
            (subscription_id,),
        )
        count = int(cur.fetchone()["exports_used"] or 0)
        conn.commit()
        return count
    finally:
        conn.close()



# ==================================================
# REVIEWS
# ==================================================

def create_review(*args, **kwargs):
    """
    Flexible signature to avoid breaking existing page code.

    Supported calls:
      create_review(company_name, industry, created_by)
      create_review(company_name, industry)
      create_review({"company_name":..., "industry":..., "created_by":...})
      create_review(company=..., industry=..., user_id=...)
    """
    company_name = ""
    industry = ""
    created_by = None

    if args and isinstance(args[0], dict):
        d = args[0]
        company_name = d.get("company_name") or d.get("company") or ""
        industry = d.get("industry") or ""
        created_by = d.get("created_by") or d.get("user_id")
    else:
        if len(args) >= 1:
            company_name = args[0] or ""
        if len(args) >= 2:
            industry = args[1] or ""
        if len(args) >= 3:
            created_by = args[2]

    company_name = (kwargs.get("company_name") or kwargs.get("company") or company_name).strip()
    industry = (kwargs.get("industry") or industry).strip()
    created_by = kwargs.get("created_by") or kwargs.get("user_id") or created_by

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO reviews (company_name, industry, created_by)
        VALUES (?, ?, ?)
    """, (company_name, industry, int(created_by) if created_by is not None else None))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_reviews():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, company_name, industry, created_by, created_at FROM reviews ORDER BY id DESC")
    rows = cur.fetchall()
    conn.close()
    return [tuple(r) for r in rows]


def get_review_by_id(review_id: int):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, company_name, industry, created_by, created_at FROM reviews WHERE id=? LIMIT 1", (int(review_id),))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return tuple(row)


# ==================================================
# KPI INPUTS
# ==================================================

def get_kpi_inputs(review_id: int) -> dict:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT kpi_id, value
        FROM kpi_inputs
        WHERE review_id=?
    """, (int(review_id),))
    rows = cur.fetchall()
    conn.close()
    return {r["kpi_id"]: r["value"] for r in rows} if rows else {}


def save_kpi_value(review_id: int, kpi_id: str, value: float):
    conn = get_conn()
    cur = conn.cursor()

    # delete then insert keeps it simple + consistent
    cur.execute("DELETE FROM kpi_inputs WHERE review_id=? AND kpi_id=?", (int(review_id), str(kpi_id)))
    cur.execute("""
        INSERT INTO kpi_inputs (review_id, kpi_id, value, updated_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
    """, (int(review_id), str(kpi_id), float(value) if value is not None else 0.0))

    conn.commit()
    conn.close()


# ==================================================
# FINANCIAL RAW + FINANCIAL KPIs (PERSISTENCE)
# ==================================================


def save_financial_raw(review_id: int, data: dict):
    """
    Persist the latest financial-analysis payload for a review.

    Existing legacy metric/value rows are retained. Only the latest JSON
    payload row is updated, preventing an upgrade from deleting older
    financial records stored in the legacy schema.
    """
    review_id = int(review_id)
    payload = json.dumps(data or {}, ensure_ascii=False, default=str)

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id
            FROM financial_raw
            WHERE review_id=? AND payload IS NOT NULL
            ORDER BY id DESC
            LIMIT 1
        """, (review_id,))
        row = cur.fetchone()

        if row:
            cur.execute("""
                UPDATE financial_raw
                SET payload=?, updated_at=CURRENT_TIMESTAMP
                WHERE id=?
            """, (payload, row["id"]))
        else:
            cur.execute("""
                INSERT INTO financial_raw (review_id, payload, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
            """, (review_id, payload))

        conn.commit()
    finally:
        conn.close()




def load_financial_raw(review_id: int):
    """
    Load the newest JSON payload. If the database only contains rows from the
    older metric/value schema, return those rows as a dictionary instead.
    """
    review_id = int(review_id)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT payload
            FROM financial_raw
            WHERE review_id=? AND payload IS NOT NULL
            ORDER BY id DESC
            LIMIT 1
        """, (review_id,))
        row = cur.fetchone()

        if row and row["payload"]:
            try:
                return json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                pass

        columns = _get_columns(cur, "financial_raw")
        if {"metric", "value"}.issubset(columns):
            cur.execute("""
                SELECT metric, value
                FROM financial_raw
                WHERE review_id=? AND metric IS NOT NULL
                ORDER BY id ASC
            """, (review_id,))
            legacy_rows = cur.fetchall()
            if legacy_rows:
                legacy = {}
                for item in legacy_rows:
                    value = item["value"]
                    try:
                        value = json.loads(value) if isinstance(value, str) else value
                    except Exception:
                        pass
                    legacy[str(item["metric"])] = value
                return legacy

        return None
    finally:
        conn.close()



def save_financial_kpis(review_id: int, metrics: dict):
    """
    Saves calculated KPIs into kpi_inputs so the Data Input page can display them.
    """
    metrics = metrics or {}
    for kpi_id, value in metrics.items():
        save_kpi_value(review_id, str(kpi_id), float(value) if value is not None else 0.0)


# ==================================================
# SCORES
# ==================================================


def save_scores(
    review_id: int,
    results,
    pillar_avgs=None,
    kpi_scores_map=None,
):
    """
    Save scoring results in either supported form:

    1) save_scores(review_id, list_of_result_dicts_or_tuples)
    2) save_scores(review_id, bhi, pillar_averages, kpi_scores_map)

    The second form is the current Scoring Dashboard call. KPI pillar names
    and raw input values are reconstructed from the local KPI registry and
    saved KPI inputs.
    """
    review_id = int(review_id)
    conn = get_conn()
    try:
        cur = conn.cursor()

        # Current dashboard form: overall BHI, pillar averages, KPI->score map.
        if kpi_scores_map is not None:
            bhi = results
            pillar_avgs = pillar_avgs or {}
            kpi_scores_map = kpi_scores_map or {}

            cur.execute("""
                SELECT kpi_id, value
                FROM kpi_inputs
                WHERE review_id=?
            """, (review_id,))
            input_values = {
                row["kpi_id"]: row["value"] for row in cur.fetchall()
            }

            definitions = {}
            definitions_path = BASE_DIR / "data" / "kpi_definitions.json"
            try:
                with open(definitions_path, "r", encoding="utf-8") as handle:
                    definitions = json.load(handle)
            except (OSError, json.JSONDecodeError):
                definitions = {}

            result_rows = []
            for kpi_id, score_value in kpi_scores_map.items():
                cfg = definitions.get(str(kpi_id), {}) if isinstance(definitions, dict) else {}
                result_rows.append({
                    "kpi_id": str(kpi_id),
                    "raw_value": input_values.get(str(kpi_id), 0.0),
                    "score": score_value,
                    "pillar": cfg.get("pillar", "UNKNOWN"),
                })

            cur.execute("DELETE FROM scores WHERE review_id=?", (review_id,))
            for item in result_rows:
                try:
                    raw_value = float(item["raw_value"] or 0)
                except (TypeError, ValueError):
                    raw_value = 0.0
                try:
                    score_value = float(item["score"] or 0)
                except (TypeError, ValueError):
                    score_value = 0.0

                cur.execute("""
                    INSERT INTO scores (
                        review_id, kpi_id, raw_value, score, pillar, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    review_id,
                    item["kpi_id"],
                    raw_value,
                    score_value,
                    str(item["pillar"] or "UNKNOWN"),
                ))

            # Retain the BHI and pillar-level summary passed by the dashboard.
            cur.execute("""
                SELECT id FROM score_summaries
                WHERE review_id=?
                ORDER BY id DESC LIMIT 1
            """, (review_id,))
            summary_row = cur.fetchone()
            summary_payload = json.dumps(
                pillar_avgs, ensure_ascii=False, default=str
            )
            try:
                bhi_value = float(bhi)
            except (TypeError, ValueError):
                bhi_value = 0.0

            if summary_row:
                cur.execute("""
                    UPDATE score_summaries
                    SET bhi=?, pillar_averages=?, created_at=CURRENT_TIMESTAMP
                    WHERE id=?
                """, (bhi_value, summary_payload, summary_row["id"]))
            else:
                cur.execute("""
                    INSERT INTO score_summaries (review_id, bhi, pillar_averages)
                    VALUES (?, ?, ?)
                """, (review_id, bhi_value, summary_payload))

        else:
            # Backwards-compatible form: list[dict] or list[tuple].
            cur.execute("DELETE FROM scores WHERE review_id=?", (review_id,))
            for item in (results or []):
                if isinstance(item, dict):
                    kpi = item.get("kpi_id") or item.get("kpi")
                    raw = item.get("raw_value")
                    if raw is None:
                        raw = item.get("value")
                    score = item.get("score", 0)
                    pillar = item.get("pillar", "UNKNOWN")
                elif isinstance(item, (list, tuple)) and len(item) >= 4:
                    kpi, raw, score, pillar = item[0], item[1], item[2], item[3]
                else:
                    continue

                try:
                    raw = float(raw) if raw is not None else 0.0
                except (TypeError, ValueError):
                    raw = 0.0
                try:
                    score = float(score) if score is not None else 0.0
                except (TypeError, ValueError):
                    score = 0.0

                cur.execute("""
                    INSERT INTO scores (
                        review_id, kpi_id, raw_value, score, pillar, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    review_id,
                    str(kpi),
                    raw,
                    score,
                    str(pillar or "UNKNOWN"),
                ))

        conn.commit()
    finally:
        conn.close()




def get_scores(review_id: int):
    """Return score rows with both legacy and canonical KPI key names."""
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT kpi_id, raw_value, score, pillar
            FROM scores
            WHERE review_id=?
            ORDER BY kpi_id ASC
        """, (int(review_id),))
        rows = cur.fetchall()
        return [
            {
                "kpi": row["kpi_id"],
                "kpi_id": row["kpi_id"],
                "raw_value": row["raw_value"],
                "score": row["score"],
                "pillar": row["pillar"],
            }
            for row in rows
        ]
    finally:
        conn.close()





def save_ai_report(review_id: int, report_type: str, payload):
    """
    Save or update the latest AI report for a review and report type.
    The JSON payload may be a dict, list, string, or other JSON-serialisable
    object. Existing report history is retained.
    """
    review_id = int(review_id)
    report_type = (report_type or "").strip()
    if not report_type:
        raise ValueError("report_type is required.")

    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id
            FROM ai_reports
            WHERE review_id=? AND report_type=?
            ORDER BY id DESC
            LIMIT 1
        """, (review_id, report_type))
        row = cur.fetchone()

        if row:
            cur.execute("""
                UPDATE ai_reports
                SET payload=?, created_at=CURRENT_TIMESTAMP
                WHERE id=?
            """, (serialized, row["id"]))
            report_id = row["id"]
        else:
            cur.execute("""
                INSERT INTO ai_reports (review_id, report_type, payload)
                VALUES (?, ?, ?)
            """, (review_id, report_type, serialized))
            report_id = cur.lastrowid

        conn.commit()
        return report_id
    finally:
        conn.close()


def load_ai_report(review_id: int, report_type: str):
    """Load the latest saved AI report for a review and report type."""
    review_id = int(review_id)
    report_type = (report_type or "").strip()
    if not report_type:
        return None

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT payload
            FROM ai_reports
            WHERE review_id=? AND report_type=?
            ORDER BY id DESC
            LIMIT 1
        """, (review_id, report_type))
        row = cur.fetchone()
        if not row or not row["payload"]:
            return None
        try:
            return json.loads(row["payload"])
        except (TypeError, json.JSONDecodeError):
            return None
    finally:
        conn.close()


def create_subscription(
    user_id: int,
    plan: str,
    start_date,
    end_date,
    max_reviews: int,
    max_exports: int,
):
    """
    Create or renew a user's subscription without deleting older rows.

    The latest subscription row for the user is updated in place. Both the
    modern billing-engine fields and legacy repository aliases are maintained.
    """
    user_id = int(user_id)
    plan = (plan or "").strip()
    if not plan:
        raise ValueError("A subscription plan is required.")

    start_value = start_date.isoformat() if hasattr(start_date, "isoformat") else str(start_date)
    end_value = end_date.isoformat() if hasattr(end_date, "isoformat") else str(end_date)
    reviews_limit = max(0, int(max_reviews or 0))
    exports_limit = max(0, int(max_exports or 0))

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id
            FROM subscriptions
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT 1
        """, (user_id,))
        row = cur.fetchone()

        if row:
            subscription_id = row["id"]
            cur.execute("""
                UPDATE subscriptions
                SET plan=?,
                    start_date=?,
                    end_date=?,
                    is_active=1,
                    max_reviews=?,
                    max_exports=?,
                    export_enabled=?,
                    export_limit=?,
                    exports_used=0,
                    reviews_limit=?,
                    updated_at=CURRENT_TIMESTAMP
                WHERE id=?
            """, (
                plan, start_value, end_value, reviews_limit, exports_limit,
                1 if exports_limit > 0 else 0, exports_limit, reviews_limit,
                subscription_id,
            ))
        else:
            cur.execute("""
                INSERT INTO subscriptions (
                    user_id, plan, start_date, end_date, is_active,
                    max_reviews, max_exports, export_enabled,
                    export_limit, exports_used, reviews_limit, updated_at
                )
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, 0, ?, CURRENT_TIMESTAMP)
            """, (
                user_id, plan, start_value, end_value,
                reviews_limit, exports_limit,
                1 if exports_limit > 0 else 0, exports_limit, reviews_limit,
            ))
            subscription_id = cur.lastrowid

        conn.commit()
        return subscription_id
    finally:
        conn.close()


def get_all_users():
    """
    Return users as dictionaries for pages/8_Admin_Config.py.
    Inactive non-admin users are presented as Pending in the admin UI.
    """
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, email, full_name, role, is_active, created_at
            FROM users
            ORDER BY id DESC
        """)
        rows = cur.fetchall()
        output = []
        allowed_roles = {"admin", "ceo", "analyst", "pending"}

        for row in rows:
            role = (row["role"] or "Pending").strip()
            active = int(row["is_active"] or 0)
            if role.lower() not in allowed_roles:
                role = "Pending"
            elif active != 1 and role.lower() not in {"admin", "ceo"}:
                role = "Pending"

            output.append({
                "id": row["id"],
                "email": row["email"],
                "full_name": row["full_name"] or "",
                "role": role,
                "is_active": active,
                "created_at": row["created_at"] if "created_at" in row.keys() else None,
            })

        return output
    finally:
        conn.close()


def activate_user(user_identifier):
    """Activate a user by numeric ID or email address."""
    conn = get_conn()
    try:
        cur = conn.cursor()
        if isinstance(user_identifier, int):
            cur.execute(
                "UPDATE users SET is_active=1 WHERE id=?",
                (int(user_identifier),),
            )
        else:
            email = str(user_identifier or "").strip()
            if not email:
                raise ValueError("A user ID or email is required.")
            cur.execute(
                "UPDATE users SET is_active=1 WHERE lower(email)=lower(?)",
                (email,),
            )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()



def upsert_admin_user(email: str, name: str, password_hash: str):
    conn = get_conn()

    try:
        cur = conn.cursor()

        email_norm = (email or "").strip().lower()
        full_name = (name or "").strip()

        if not email_norm:
            raise ValueError("Admin email is required")

        cur.execute(
            "SELECT id FROM users WHERE lower(email)=?",
            (email_norm,)
        )

        row = cur.fetchone()

        if row:
            # Preserve the existing administrator's password.
            # Only update profile and access status.
            cur.execute("""
                UPDATE users
                SET full_name=?,
                    role='Admin',
                    is_active=1
                WHERE id=?
            """, (full_name, row["id"]))

        else:
            # Only create a new administrator with the supplied hash.
            if not password_hash:
                raise ValueError("Admin password hash is required")

            cur.execute("""
                INSERT INTO users
                    (email, full_name, password_hash, role, is_active)
                VALUES (?, ?, ?, 'Admin', 1)
            """, (email_norm, full_name, password_hash))

        conn.commit()

    finally:
        conn.close()
