"""Hardened Multi-User Auth, Expiring Sessions, CSRF Tokens, Rate Limiting & Own-Identity Lock.

Security guarantees:
- Salted PBKDF2-SHA256 password hashing (200,000 iterations) with constant-time compare
- Cryptographic session tokens + bound per-session CSRF tokens + 24h TTL expiry
- Sliding-window brute-force login rate limiting per IP & email
- Strict single-identity enforcement (locked email/name + CV ownership + duplicate SHA-256 lock)
- Admin-only user creation (zero public self-registration) & Admin password change
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any

from uni_bot.db import DBIntegrityError, DatabaseBackend, load_dotenv

load_dotenv()
DEFAULT_ADMIN_EMAIL = os.environ.get("UNI_ADMIN_EMAIL", "admin@uniapply.local").strip().lower()
SESSION_TTL_HOURS = 24
PBKDF2_ITERATIONS = 200_000

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _utc_now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now() -> str:
    return _utc_now_dt().isoformat(timespec="seconds")


def hash_password(password: str, salt: str | None = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) == 4 and parts[0] == "pbkdf2":
        try:
            iters = int(parts[1])
        except ValueError:
            return False
        salt_hex, expected_hex = parts[2], parts[3]
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), iters).hex()
        return hmac.compare_digest(dk, expected_hex)
    # Legacy format migration support (salt$hex with 120,000 iterations)
    if len(parts) == 2:
        salt_hex, expected_hex = parts
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), 120_000).hex()
        return hmac.compare_digest(dk, expected_hex)
    return False


def validate_password_strength(password: str) -> tuple[bool, str]:
    if len(password or "") < 8:
        return False, "Password must be at least 8 characters long."
    if not any(c.isupper() for c in password):
        return False, "Password must include at least one uppercase letter."
    if not any(c.islower() for c in password):
        return False, "Password must include at least one lowercase letter."
    if not any(c.isdigit() for c in password):
        return False, "Password must include at least one number."
    return True, ""


def normalize_name_tokens(full_name: str) -> list[str]:
    cleaned = re.sub(r"[^A-Za-z\u0600-\u06FF\s]+", " ", full_name or "").lower()
    return [tok for tok in cleaned.split() if len(tok) >= 2]


def validate_profile_identity(user: dict, incoming_profile: dict) -> tuple[bool, str]:
    """Ensure a regular user cannot change their profile to another person's email or name."""
    if user.get("role") == "admin":
        return True, ""

    reg_email = (user.get("email") or "").strip().lower()
    reg_name = (user.get("full_name") or "").strip()
    reg_tokens = normalize_name_tokens(reg_name)

    personal = incoming_profile.get("personal") or {}
    new_email = (personal.get("email") or "").strip().lower()
    if new_email and new_email != reg_email:
        return (
            False,
            f"Identity Policy Blocked: Profile email '{new_email}' does not match your registered email '{reg_email}'. You can only use your own email.",
        )

    first = (personal.get("first_name") or "").strip()
    last = (personal.get("last_name") or "").strip()
    submitted_name = f"{first} {last}".strip()
    if submitted_name and submitted_name.lower() not in ("yourfirstname yourlastname", "yourfirstname"):
        sub_tokens = normalize_name_tokens(submitted_name)
        if reg_tokens and sub_tokens and not (set(reg_tokens) & set(sub_tokens)):
            return (
                False,
                f"Identity Policy Blocked: Profile name '{submitted_name}' does not match your registered account name '{reg_name}'. Only your own profile is allowed.",
            )

    return True, ""


def validate_cv_ownership(
    user: dict,
    cv_text: str,
    cv_sha256: str,
    existing_hash_owner_id: int | None,
) -> tuple[bool, str]:
    """Verify that an uploaded CV belongs strictly to the logged-in user (not another person)."""
    if user.get("role") == "admin":
        return True, ""

    uid = int(user["id"])
    reg_email = (user.get("email") or "").strip().lower()
    reg_name = (user.get("full_name") or "").strip()
    reg_tokens = normalize_name_tokens(reg_name)

    if existing_hash_owner_id is not None and existing_hash_owner_id != uid:
        return (
            False,
            "Document Rejected: This exact CV/document is already registered under another user's account. You may only upload your own CV.",
        )

    found_emails = sorted({m.group(0).lower() for m in _EMAIL_RE.finditer(cv_text or "")})
    if found_emails:
        other_emails = [e for e in found_emails if e != reg_email]
        if other_emails and reg_email not in found_emails:
            return (
                False,
                f"Document Rejected: This CV contains a different email ({other_emails[0]}) instead of your registered email ({reg_email}). Uploading another person's CV is not allowed.",
            )

    cv_lower = (cv_text or "").lower()
    if reg_tokens:
        matched_tokens = [tok for tok in reg_tokens if re.search(r"(?<!\w)" + re.escape(tok) + r"(?!\w)", cv_lower)]
        if not matched_tokens:
            return (
                False,
                f"Document Rejected: Your registered name ('{reg_name}') was not found inside this CV. Please upload your own CV containing your registered name and email ({reg_email}).",
            )

    return True, ""


def validate_uploaded_file_signature(filename: str, data: bytes) -> tuple[bool, str]:
    """Strictly validate allowed CV extensions and magic bytes to block disguised executables/scripts."""
    ext = Path(filename or "").suffix.lower()
    if ext not in (".pdf", ".docx", ".txt", ".md"):
        return False, f"Unsupported file type '{ext}'. Only PDF, DOCX, TXT, and MD resumes are permitted."
    if len(data) == 0:
        return False, "Uploaded file is empty."
    if len(data) > 6 * 1024 * 1024:
        return False, "CV file exceeds the 6 MB maximum size limit."

    if ext == ".pdf":
        if not data[:16].lstrip().startswith(b"%PDF-"):
            return False, "Invalid PDF file signature (file does not start with %PDF-)."
    elif ext == ".docx":
        if not data[:4].startswith(b"PK\x03\x04"):
            return False, "Invalid DOCX file signature."
    else:
        # Reject binary/executable bytes disguised as .txt/.md
        if b"\x00" in data[:4096] or data[:2] in (b"MZ", b"\x7fE"):
            return False, "Invalid text file content."
    return True, ""


class LoginRateLimiter:
    """In-memory sliding-window brute-force guard (per IP + per email)."""

    def __init__(self, max_attempts: int = 5, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, list[float]] = defaultdict(list)

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        arr = [t for t in self._buckets[key] if t > cutoff]
        self._buckets[key] = arr
        return arr

    def is_blocked(self, *keys: str) -> bool:
        now = time.monotonic()
        with self._lock:
            return any(len(self._prune(k, now)) >= self.max_attempts for k in keys if k)

    def record_failure(self, *keys: str) -> None:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                if k:
                    self._prune(k, now).append(now)

    def reset(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._buckets.pop(k, None)


_AUTH_INIT_LOCK = threading.Lock()
_AUTH_INIT_DONE: set[str] = set()

# Short-lived session cache (15s TTL; immediately invalidated on logout, password change, suspend, profile/CV edit)
_SESS_CACHE_LOCK = threading.Lock()
_SESS_CACHE: dict[str, tuple[float, dict, str]] = {}
_SESS_CACHE_TTL = 15.0


def _invalidate_session_cache(*, token: str = "", user_id: int | None = None) -> None:
    with _SESS_CACHE_LOCK:
        if token:
            _SESS_CACHE.pop(token, None)
        if user_id is not None:
            stale = [tok for tok, (_, u, _) in _SESS_CACHE.items() if int(u["id"]) == int(user_id)]
            for tok in stale:
                _SESS_CACHE.pop(tok, None)


class AuthStore:
    """Dual-engine (Neon PostgreSQL / SQLite) multi-user auth, expiring sessions + CSRF & audit."""

    def __init__(self, db_path: Path, db_url: str = "", *, bootstrap_admin: bool = True) -> None:
        self.db_path = db_path
        self.backend = DatabaseBackend(db_path, db_url=db_url)
        key = self.backend.db_url if self.backend.is_postgres else str(self.db_path.resolve())
        self.bootstrap_admin_password = ""
        with _AUTH_INIT_LOCK:
            need_init = (key not in _AUTH_INIT_DONE) or (not self.backend.is_postgres and not self.db_path.exists())
            if need_init:
                self._init_db()
                if bootstrap_admin:
                    self.bootstrap_admin_password = self._ensure_default_admin()
                    _AUTH_INIT_DONE.add(key)

    @property
    def backend_label(self) -> str:
        return self.backend.label

    def _connect(self):
        return self.backend.connect()

    def _init_db(self) -> None:
        pk_auto = "BIGSERIAL PRIMARY KEY" if self.backend.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self._connect() as conn:
            if conn.is_postgres:
                chk = conn.execute(
                    "SELECT to_regclass('public.users') AS u, to_regclass('public.sessions') AS s, to_regclass('public.activity_logs') AS a"
                ).fetchone()
                if chk and chk["u"] and chk["s"] and chk["a"]:
                    return
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS users (
                    id {pk_auto},
                    full_name TEXT NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    profile_json TEXT,
                    cv_filename TEXT DEFAULT '',
                    cv_path TEXT DEFAULT '',
                    cv_sha256 TEXT DEFAULT '',
                    cv_analysis_json TEXT DEFAULT '{{}}',
                    created_at TEXT NOT NULL,
                    last_active_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    csrf_token TEXT NOT NULL DEFAULT '',
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
                )
                """
            )
            # Safe schema migration if older sessions table exists without csrf_token/expires_at
            if conn.is_postgres:
                conn.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS csrf_token TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS expires_at TEXT NOT NULL DEFAULT ''")
            else:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
                if "csrf_token" not in cols:
                    conn.execute("ALTER TABLE sessions ADD COLUMN csrf_token TEXT NOT NULL DEFAULT ''")
                if "expires_at" not in cols:
                    conn.execute("ALTER TABLE sessions ADD COLUMN expires_at TEXT NOT NULL DEFAULT ''")

            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS activity_logs (
                    id {pk_auto},
                    user_id INTEGER,
                    user_email TEXT,
                    action TEXT NOT NULL,
                    detail TEXT,
                    is_violation INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            # Performance indexes for fast session checks & Admin Portal overview
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_user ON activity_logs (user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_viol_id ON activity_logs (is_violation, id DESC)")

    def _ensure_default_admin(self) -> str:
        """Ensure an admin account exists; generate a strong random password if env var is unset."""
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
            if row is not None:
                return ""
            env_pass = os.environ.get("UNI_ADMIN_PASSWORD", "").strip()
            if env_pass:
                pw = env_pass
            else:
                # Generate strong random password on first bootstrap (never hardcoded in UI!)
                pw = f"Adm!{secrets.token_urlsafe(10)}9A"
            conn.execute(
                """
                INSERT INTO users (
                    full_name, email, password_hash, role, is_active,
                    profile_json, created_at, last_active_at
                ) VALUES (?, ?, ?, 'admin', 1, ?, ?, ?)
                ON CONFLICT (email) DO NOTHING
                """,
                ("System Admin", DEFAULT_ADMIN_EMAIL, hash_password(pw), json.dumps({}), now, now),
            )
            return pw

    def register_user(self, full_name: str, email: str, password: str, default_profile: dict | None = None) -> tuple[dict | None, str]:
        full_name = re.sub(r"\s+", " ", (full_name or "")).strip()
        email = (email or "").strip().lower()
        password = password or ""

        if len(full_name) < 2 or len(full_name) > 100:
            return None, "Please enter a valid full name (2–100 characters)."
        if not _EMAIL_RE.fullmatch(email):
            return None, "Please enter a valid email address."
        ok_pw, pw_err = validate_password_strength(password)
        if not ok_pw:
            return None, pw_err

        parts = full_name.split(" ", 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ""

        base_prof = json.loads(json.dumps(default_profile or {}))
        pers = base_prof.setdefault("personal", {})
        pers["first_name"] = first_name
        pers["last_name"] = last_name
        pers["email"] = email
        base_prof.setdefault("documents", {})["cv_path"] = ""

        now = _utc_now()
        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    INSERT INTO users (
                        full_name, email, password_hash, role, is_active,
                        profile_json, created_at, last_active_at
                    ) VALUES (?, ?, ?, 'user', 1, ?, ?, ?)
                    RETURNING id
                    """,
                    (full_name, email, hash_password(password), json.dumps(base_prof, ensure_ascii=False), now, now),
                ).fetchone()
                uid = int(row["id"])
        except DBIntegrityError:
            return None, "An account with this email already exists."

        self.log_activity(uid, email, "USER_CREATED", f"Account created for {full_name}")
        return self.get_user_by_id(uid), ""

    def change_password(self, user_id: int, current_password: str, new_password: str) -> tuple[bool, str]:
        with self._connect() as conn:
            row = conn.execute("SELECT email, password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not verify_password(current_password or "", row["password_hash"]):
            return False, "Current password is incorrect."
        ok_pw, pw_err = validate_password_strength(new_password)
        if not ok_pw:
            return False, pw_err
        with self._connect() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), user_id))
            # Invalidate old sessions so stolen tokens cannot persist after password change
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        _invalidate_session_cache(user_id=user_id)
        self.log_activity(user_id, row["email"], "PASSWORD_CHANGED", "Password updated and old sessions revoked")
        return True, ""

    def authenticate(self, email: str, password: str) -> tuple[dict | None, str]:
        email = (email or "").strip().lower()
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not row or not verify_password(password or "", row["password_hash"]):
                conn.execute(
                    "INSERT INTO activity_logs (user_id, user_email, action, detail, is_violation, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (None, email, "LOGIN_FAILED", "Invalid email or password", 0, now),
                )
                return None, "Invalid email or password."
            if not row["is_active"]:
                conn.execute(
                    "INSERT INTO activity_logs (user_id, user_email, action, detail, is_violation, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (row["id"], email, "LOGIN_BLOCKED", "Suspended account attempted login", 1, now),
                )
                return None, "Account is suspended. Contact the administrator."
            conn.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (now, row["id"]))
            conn.execute(
                "INSERT INTO activity_logs (user_id, user_email, action, detail, is_violation, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (row["id"], email, "LOGIN", f"{row['role'].title()} signed in", 0, now),
            )
        return self._row_to_user(row), ""

    def create_session(self, user_id: int) -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(24)
        now_dt = _utc_now_dt()
        now = now_dt.isoformat(timespec="seconds")
        expires = (now_dt + timedelta(hours=SESSION_TTL_HOURS)).isoformat(timespec="seconds")
        with self._connect() as conn:
            # Prune expired sessions opportunistically
            conn.execute("DELETE FROM sessions WHERE expires_at != '' AND expires_at < ?", (now,))
            conn.execute(
                "INSERT INTO sessions (token, csrf_token, user_id, created_at, last_seen_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                (token, csrf_token, user_id, now, now, expires),
            )
        return token, csrf_token

    def get_session(self, token: str) -> tuple[dict | None, str]:
        """Return (user_dict, csrf_token) for an active, unexpired session token (cached + 1-query fast path)."""
        if not token:
            return None, ""
        now_mono = time.monotonic()
        with _SESS_CACHE_LOCK:
            cached = _SESS_CACHE.get(token)
            if cached and (now_mono - cached[0]) < _SESS_CACHE_TTL:
                return cached[1], cached[2]

        now_dt = _utc_now_dt()
        now = now_dt.isoformat(timespec="seconds")
        stale_cutoff = (now_dt - timedelta(seconds=60)).isoformat(timespec="seconds")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.*, s.csrf_token AS sess_csrf, s.expires_at AS sess_exp, s.last_seen_at AS sess_seen
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            if not row or not row["is_active"]:
                _invalidate_session_cache(token=token)
                return None, ""
            if row["sess_exp"] and row["sess_exp"] < now:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                _invalidate_session_cache(token=token)
                return None, ""
            csrf = row["sess_csrf"]
            # Fast path: only write last_seen_at/last_active_at once per 60s (avoids 2 extra RTTs per request!)
            if not csrf or (row["sess_seen"] or "") < stale_cutoff:
                if not csrf:
                    csrf = secrets.token_urlsafe(24)
                conn.execute("UPDATE sessions SET last_seen_at = ?, csrf_token = ? WHERE token = ?", (now, csrf, token))
                conn.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (now, row["id"]))
        user_dict = self._row_to_user(row)
        with _SESS_CACHE_LOCK:
            _SESS_CACHE[token] = (now_mono, user_dict, csrf)
        return user_dict, csrf

    def get_user_by_token(self, token: str) -> dict | None:
        user, _ = self.get_session(token)
        return user

    def delete_session(self, token: str) -> None:
        if not token:
            return
        _invalidate_session_cache(token=token)
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def get_user_by_id(self, user_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._row_to_user(row) if row else None

    def touch_user(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (_utc_now(), user_id))

    def save_user_profile(self, user_id: int, profile: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET profile_json = ?, last_active_at = ? WHERE id = ?",
                (json.dumps(profile, ensure_ascii=False), _utc_now(), user_id),
            )
        _invalidate_session_cache(user_id=user_id)

    def find_cv_hash_owner(self, sha256_hex: str) -> int | None:
        if not sha256_hex:
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE cv_sha256 = ? LIMIT 1", (sha256_hex,)).fetchone()
        return int(row["id"]) if row else None

    def save_user_cv(self, user_id: int, filename: str, cv_path: str, sha256_hex: str, analysis: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET cv_filename = ?, cv_path = ?, cv_sha256 = ?, cv_analysis_json = ?, last_active_at = ?
                WHERE id = ?
                """,
                (filename, cv_path, sha256_hex, json.dumps(analysis, ensure_ascii=False), _utc_now(), user_id),
            )
        _invalidate_session_cache(user_id=user_id)

    def reset_user_cv(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET cv_filename = '', cv_path = '', cv_sha256 = '', cv_analysis_json = '{}' WHERE id = ?",
                (user_id,),
            )
        _invalidate_session_cache(user_id=user_id)

    def set_user_active(self, user_id: int, is_active: bool) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE users SET is_active = ? WHERE id = ? AND role != 'admin'", (1 if is_active else 0, user_id))
            if not is_active:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        _invalidate_session_cache(user_id=user_id)

    def log_activity(
        self,
        user_id: int | None,
        user_email: str,
        action: str,
        detail: str = "",
        *,
        is_violation: bool = False,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO activity_logs (user_id, user_email, action, detail, is_violation, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, user_email or "", action, detail[:500], 1 if is_violation else 0, _utc_now()),
            )

    def get_admin_overview(self) -> dict:
        q_users = """
                SELECT u.*,
                    (SELECT COUNT(*) FROM activity_logs a WHERE a.user_id = u.id) AS total_actions,
                    (SELECT COUNT(*) FROM activity_logs a WHERE a.user_id = u.id AND a.is_violation = 1) AS violation_count
                FROM users u
                ORDER BY (CASE WHEN u.role = 'admin' THEN 1 ELSE 0 END) DESC, u.last_active_at DESC
                """
        q_viol = "SELECT * FROM activity_logs WHERE is_violation = 1 ORDER BY id DESC LIMIT 60"
        q_logs = "SELECT * FROM activity_logs ORDER BY id DESC LIMIT 80"
        with self._connect() as conn:
            if conn.is_postgres:
                with conn._conn.pipeline():
                    c1 = conn.execute(q_users)
                    c2 = conn.execute(q_viol)
                    c3 = conn.execute(q_logs)
                    user_rows = c1.fetchall()
                    violations = c2.fetchall()
                    recent_logs = c3.fetchall()
            else:
                user_rows = conn.execute(q_users).fetchall()
                violations = conn.execute(q_viol).fetchall()
                recent_logs = conn.execute(q_logs).fetchall()

        users_list = []
        for r in user_rows:
            cv_an = json.loads(r["cv_analysis_json"] or "{}")
            users_list.append(
                {
                    "id": r["id"],
                    "full_name": r["full_name"],
                    "email": r["email"],
                    "role": r["role"],
                    "is_active": bool(r["is_active"]),
                    "cv_filename": r["cv_filename"] or "",
                    "has_cv": bool(r["cv_filename"] or cv_an.get("skills")),
                    "cv_skills_count": len(cv_an.get("skills") or []),
                    "cv_inferred_roles": cv_an.get("inferred_roles") or [],
                    "total_actions": int(r["total_actions"] or 0),
                    "violation_count": int(r["violation_count"] or 0),
                    "created_at": r["created_at"],
                    "last_active_at": r["last_active_at"],
                }
            )

        return {
            "summary": {
                "total_users": len(users_list),
                "active_users": sum(1 for u in users_list if u["is_active"]),
                "users_with_cv": sum(1 for u in users_list if u["has_cv"]),
                "total_violations": len(violations),
                "db_backend": self.backend.label,
                "db_is_postgres": self.backend.is_postgres,
            },
            "users": users_list,
            "violations": [dict(v) for v in violations],
            "recent_activity": [dict(a) for a in recent_logs],
        }

    def _row_to_user(self, row: Any) -> dict:
        return {
            "id": int(row["id"]),
            "full_name": row["full_name"],
            "email": row["email"],
            "role": row["role"],
            "is_active": bool(row["is_active"]),
            "profile": json.loads(row["profile_json"] or "{}"),
            "cv_filename": row["cv_filename"] or "",
            "cv_path": row["cv_path"] or "",
            "cv_sha256": row["cv_sha256"] or "",
            "cv_analysis": json.loads(row["cv_analysis_json"] or "{}"),
            "created_at": row["created_at"],
            "last_active_at": row["last_active_at"],
        }
