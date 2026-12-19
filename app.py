#!/usr/bin/env python3
"""Hardened Local Web App Server for UNIAPPLY° (100% Python stdlib, zero pip installs).

Security controls:
- Strict authentication on all data, search, upload, download, and mutation routes
- Admin-only user creation (public self-registration disabled -> HTTP 403)
- Strict Single-Identity Lock (locked email/name + CV ownership + magic-byte validation + SHA-256 lock)
- Per-session CSRF token validation + Origin check + HttpOnly SameSite=Lax cookies + 24h session TTL
- Sliding-window brute-force login rate limiting (HTTP 429)
- Request body size limits (HTTP 413), path-traversal guards, generic 500 masking & OWASP headers
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import gzip
import hashlib
import hmac
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sys
import threading
import urllib.parse
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from uni_bot.auth import (
    AuthStore,
    DEFAULT_ADMIN_EMAIL,
    LoginRateLimiter,
    validate_cv_ownership,
    validate_profile_identity,
    validate_uploaded_file_signature,
)
from uni_bot.config import COUNTRY_CODE_NAMES
from uni_bot.conferences import discover_conferences
from uni_bot.cv_parser import (
    analyze_cv_text,
    extract_cv_text,
    score_conferences_against_profile,
    score_grants_against_profile,
    score_jobs_against_cv,
    score_scholarships_against_profile,
    score_tasks_against_cv,
)
from uni_bot.db import get_configured_database_url, load_dotenv
from uni_bot.email_writer import (
    EMAIL_TEMPLATES,
    draft_custom_professor_email,
    export_eml_draft,
    verify_email_citations,
)
from uni_bot.form_filler import (
    build_bookmarklet_href,
    build_flat_profile_fields,
    generate_autofill_js,
    launch_assisted_autofill,
)
from uni_bot.grants import discover_grants
from uni_bot.jobs import discover_jobs
from uni_bot.professors import find_matching_professors
from uni_bot.scholarships import discover_scholarships
from uni_bot.sources import INGESTION_QUEUE, SOURCE_REGISTRY
from uni_bot.storage import UniversityBotStore
from uni_bot.tasks import discover_tasks
from uni_bot.taxonomy import ACADEMIC_FACULTIES, WORK_DISCIPLINES

IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
_RUNTIME_ROOT = Path("/tmp/uniapply") if IS_VERCEL else BASE_DIR

PROFILE_PATH = BASE_DIR / "profile.json"
WEB_DIR = BASE_DIR / "web"
REPORTS_DIR = _RUNTIME_ROOT / "reports"
DRAFTS_DIR = _RUNTIME_ROOT / "drafts" / "emails"
UPLOADS_DIR = (_RUNTIME_ROOT / "uploads") if IS_VERCEL else (BASE_DIR / "data" / "uploads")
DEFAULT_DB_PATH = (_RUNTIME_ROOT / "university_bot.db") if IS_VERCEL else (BASE_DIR / "data" / "university_bot.db")
DB_PATH = DEFAULT_DB_PATH
load_dotenv(BASE_DIR / ".env")
DATABASE_URL = get_configured_database_url(BASE_DIR / ".env")


def _active_db_url() -> str:
    """Use Neon PostgreSQL when configured, while keeping temp-path unit tests strictly isolated on SQLite."""
    if DB_PATH != DEFAULT_DB_PATH:
        return ""
    return DATABASE_URL or get_configured_database_url(BASE_DIR / ".env")


def get_auth_store() -> AuthStore:
    return AuthStore(DB_PATH, db_url=_active_db_url())


def get_data_store() -> UniversityBotStore:
    return UniversityBotStore(DB_PATH, db_url=_active_db_url())

SESSION_COOKIE = "uniapply_session"
MAX_JSON_BODY_BYTES = 256 * 1024       # 256 KB for regular API requests
MAX_CV_BODY_BYTES = 9 * 1024 * 1024    # 9 MB for base64-encoded 6 MB CV upload

LOGIN_LIMITER = LoginRateLimiter(max_attempts=5, window_seconds=300)

_ALLOWED_ORIGINS_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", re.IGNORECASE)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_CACHE: dict[str, tuple[float, bytes]] = {}


def load_template_profile() -> dict:
    if PROFILE_PATH.exists():
        try:
            return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "personal": {},
        "academics": {},
        "targets": {
            "fields": ["engineering", "medical"],
            "degrees": ["bachelors", "masters", "phd", "medical_fellowship"],
            "regions": ["Europe", "North America", "Asia & Middle East", "Australia & NZ"],
            "countries_iso2": ["DE", "GB", "US", "CA", "AU", "JP", "KR", "CN", "SE", "CH"],
            "research_topics": ["biomedical AI medical imaging", "robotics autonomous systems"],
        },
        "research_profile": {},
        "documents": {},
        "email_settings": {},
    }


def effective_user_profile(user: dict) -> dict:
    """Return isolated profile for the logged-in user (enforcing their registered email & name)."""
    template = load_template_profile()
    stored = user.get("profile") or {}
    merged = json.loads(json.dumps(template))
    for section, val in stored.items():
        if isinstance(val, dict) and isinstance(merged.get(section), dict):
            merged[section].update(val)
        else:
            merged[section] = val

    pers = merged.setdefault("personal", {})
    if user.get("role") != "admin":
        pers["email"] = user["email"]
        if not pers.get("first_name") or pers.get("first_name") == "YourFirstName":
            parts = (user.get("full_name") or "").split(" ", 1)
            pers["first_name"] = parts[0] if parts else ""
            pers["last_name"] = parts[1] if len(parts) > 1 else ""
    if user.get("cv_path"):
        merged.setdefault("documents", {})["cv_path"] = user["cv_path"]
    return merged


def sanitize_user_public(user: dict | None) -> dict | None:
    if not user:
        return None
    return {
        "id": user["id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "role": user["role"],
        "cv_filename": user.get("cv_filename") or "",
        "created_at": user.get("created_at") or "",
        "last_active_at": user.get("last_active_at") or "",
    }


def build_app_state(user: dict | None = None, csrf_token: str = "") -> dict:
    """Return full workspace state ONLY for authenticated users (zero data leak when signed out)."""
    if not user:
        return {
            "authenticated": False,
            "current_user": None,
            "csrf_token": "",
            "countries": COUNTRY_CODE_NAMES,
            "server_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }

    profile = effective_user_profile(user)
    store = get_data_store()
    scholarships, professors, jobs, tasks, grants, conferences = store.load_full_workspace()

    cv_info = user.get("cv_analysis") or {}
    cv_path = user.get("cv_path") or ""
    has_cv = bool(cv_info.get("skills") or user.get("cv_filename") or (cv_path and Path(cv_path).is_file()))

    sch_out = score_scholarships_against_profile(scholarships, profile, cv_info)
    jobs_out = score_jobs_against_cv(jobs, cv_info, profile) if cv_info.get("skills") else [j.to_dict() for j in jobs]
    tasks_out = score_tasks_against_cv(tasks, cv_info) if cv_info.get("skills") else [t.to_dict() for t in tasks]
    grants_out = score_grants_against_profile(grants, profile, cv_info)
    confs_out = score_conferences_against_profile(conferences, profile, cv_info)

    return {
        "authenticated": True,
        "current_user": sanitize_user_public(user),
        "csrf_token": csrf_token,
        "profile": profile,
        "flat_profile": build_flat_profile_fields(profile),
        "bookmarklet_href": build_bookmarklet_href(profile),
        "autofill_js": generate_autofill_js(profile),
        "scholarships": sch_out,
        "professors": [p.to_dict() for p in professors],
        "jobs": jobs_out,
        "tasks": tasks_out,
        "grants": grants_out,
        "conferences": confs_out,
        "cv_analysis": {k: v for k, v in cv_info.items() if k != "full_text"},
        "has_cv": has_cv,
        "countries": COUNTRY_CODE_NAMES,
        "faculties": {k: v["label"] for k, v in ACADEMIC_FACULTIES.items()},
        "disciplines": {k: v["label"] for k, v in WORK_DISCIPLINES.items()},
        "email_templates": {k: v["label"] for k, v in EMAIL_TEMPLATES.items()},
        "source_counts": SOURCE_REGISTRY.count_by_category(),
        "server_time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def _strip_frontend_comments(html_bytes: bytes) -> bytes:
    """Strip HTML comments before serving so internal notes aren't exposed in View Source."""
    try:
        text = html_bytes.decode("utf-8")
        text = _HTML_COMMENT_RE.sub("", text)
        return text.encode("utf-8")
    except Exception:
        return html_bytes


class UniAppHandler(BaseHTTPRequestHandler):
    server_version = "UNIAPPLY"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        return

    def _is_https(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return IS_VERCEL or proto == "https"

    def _client_ip(self) -> str:
        xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if xff:
            return xff
        return self.client_address[0] if self.client_address else "unknown"

    def _apply_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none';",
        )
        if self._is_https():
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")

    def _get_session_token(self) -> str:
        hdr_tok = (self.headers.get("X-Session-Token") or "").strip()
        if hdr_tok:
            return hdr_tok
        cookie_hdr = self.headers.get("Cookie") or ""
        if not cookie_hdr:
            return ""
        c = SimpleCookie()
        try:
            c.load(cookie_hdr)
        except Exception:
            return ""
        morsel = c.get(SESSION_COOKIE)
        return morsel.value if morsel else ""

    def _current_session(self) -> tuple[dict | None, str]:
        tok = self._get_session_token()
        if not tok:
            return None, ""
        return get_auth_store().get_session(tok)

    def _verify_origin(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        if _ALLOWED_ORIGINS_RE.match(origin):
            return True
        parsed_o = urllib.parse.urlsplit(origin)
        if parsed_o.scheme.lower() != "https" or not parsed_o.netloc:
            return False
        origin_host = parsed_o.netloc.lower()
        allowed_hosts: set[str] = set()
        for hdr in ("X-Forwarded-Host", "Host"):
            val = (self.headers.get(hdr) or "").split(",")[0].strip().lower()
            if val and not val.startswith(("127.0.0.1", "localhost")):
                allowed_hosts.add(val)
        for env_k in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
            v = (os.environ.get(env_k) or "").strip().lower()
            if v:
                allowed_hosts.add(v.replace("https://", "").replace("http://", "").strip("/"))
        for extra in (os.environ.get("ALLOWED_ORIGINS") or "").split(","):
            e = extra.strip().lower()
            if e:
                ep = urllib.parse.urlsplit(e if "://" in e else f"https://{e}")
                if ep.netloc:
                    allowed_hosts.add(ep.netloc)
        return origin_host in allowed_hosts

    def _verify_csrf(self, expected_csrf: str) -> bool:
        provided = (self.headers.get("X-CSRF-Token") or "").strip()
        if not expected_csrf or not provided:
            return False
        return hmac.compare_digest(provided, expected_csrf)

    def _maybe_gzip(self, raw: bytes) -> tuple[bytes, bool]:
        ae = (self.headers.get("Accept-Encoding") or "").lower()
        if "gzip" in ae and len(raw) >= 1024:
            return gzip.compress(raw, compresslevel=5), True
        return raw, False

    def _send_json(
        self,
        payload: dict,
        status: int = HTTPStatus.OK,
        set_cookie: str = "",
        clear_cookie: bool = False,
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        body, is_gz = self._maybe_gzip(raw)
        self.send_response(status)
        self._apply_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if is_gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        sec_flag = "; Secure" if self._is_https() else ""
        if set_cookie:
            self.send_header(
                "Set-Cookie",
                f"{SESSION_COOKIE}={set_cookie}; Path=/; HttpOnly; SameSite=Lax{sec_flag}; Max-Age=86400",
            )
        elif clear_cookie:
            self.send_header(
                "Set-Cookie",
                f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax{sec_flag}; Max-Age=0",
            )
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str, filename: str = "") -> None:
        body, is_gz = (self._maybe_gzip(data) if not filename else (data, False))
        self.send_response(HTTPStatus.OK)
        self._apply_security_headers()
        self.send_header("Content-Type", content_type)
        if is_gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        if filename:
            safe_fn = re.sub(r"[^A-Za-z0-9._\-]+", "_", filename)
            self.send_header("Content-Disposition", f'attachment; filename="{safe_fn}"')
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self, max_bytes: int = MAX_JSON_BODY_BYTES) -> tuple[dict | None, int, str]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None, HTTPStatus.BAD_REQUEST, "Invalid Content-Length header."
        if length < 0:
            return None, HTTPStatus.BAD_REQUEST, "Invalid Content-Length."
        if length > max_bytes:
            return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request payload exceeds maximum allowed size."
        if length == 0:
            return {}, HTTPStatus.OK, ""
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw.strip() else {}
            if not isinstance(parsed, dict):
                return None, HTTPStatus.BAD_REQUEST, "JSON payload must be an object."
            return parsed, HTTPStatus.OK, ""
        except Exception:
            return None, HTTPStatus.BAD_REQUEST, "Malformed JSON payload."

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            # Serve cached minified production bundle if built, otherwise strip comments from web/index.html
            dist_index = WEB_DIR / "index.min.html"
            index_file = dist_index if dist_index.is_file() else (WEB_DIR / "index.html")
            if not index_file.is_file():
                self._send_json({"error": "Application UI unavailable."}, status=404)
                return
            key = str(index_file)
            mtime = index_file.stat().st_mtime
            cached = _HTML_CACHE.get(key)
            if cached and cached[0] == mtime:
                html_bytes = cached[1]
            else:
                html_bytes = index_file.read_bytes() if index_file == dist_index else _strip_frontend_comments(index_file.read_bytes())
                _HTML_CACHE[key] = (mtime, html_bytes)
            self._send_bytes(html_bytes, "text/html; charset=utf-8")
            return

        if path == "/api/auth/me":
            user, csrf = self._current_session()
            self._send_json({"ok": True, "authenticated": bool(user), "user": sanitize_user_public(user), "csrf_token": csrf})
            return

        if path == "/api/state":
            try:
                user, csrf = self._current_session()
                self._send_json(build_app_state(user, csrf))
            except Exception:
                self._send_json({"error": "Internal server error."}, status=500)
            return

        if path == "/api/admin/overview":
            user, _ = self._current_session()
            if not user:
                self._send_json({"error": "Authentication required."}, status=401)
                return
            if user.get("role") != "admin":
                self._send_json({"error": "Administrator privileges required."}, status=403)
                return
            try:
                overview = get_auth_store().get_admin_overview()
                overview["source_health"] = SOURCE_REGISTRY.health_summary()
                overview["recent_runs"] = INGESTION_QUEUE.list_runs(limit=15)
                self._send_json({"ok": True, **overview})
            except Exception:
                self._send_json({"error": "Internal server error."}, status=500)
            return

        if path == "/api/sources/health":
            user, _ = self._current_session()
            if not user:
                self._send_json({"error": "Authentication required."}, status=401)
                return
            summary = SOURCE_REGISTRY.health_summary()
            if user.get("role") == "admin":
                self._send_json({"ok": True, **summary})
            else:
                # Non-admin users receive aggregate health metrics only (no internal endpoint URLs/errors)
                self._send_json(
                    {
                        "ok": True,
                        "total_sources": summary["total_sources"],
                        "by_status": summary["by_status"],
                        "by_category": summary["by_category"],
                        "by_tier": summary["by_tier"],
                    }
                )
            return

        if path == "/api/jobs/runs":
            user, _ = self._current_session()
            if not user:
                self._send_json({"error": "Authentication required."}, status=401)
                return
            uid_filter = None if user.get("role") == "admin" else int(user["id"])
            runs = INGESTION_QUEUE.list_runs(user_id=uid_filter, limit=25)
            self._send_json({"ok": True, "runs": runs})
            return

        if path.startswith("/api/jobs/run/"):
            user, _ = self._current_session()
            if not user:
                self._send_json({"error": "Authentication required."}, status=401)
                return
            run_id = path[len("/api/jobs/run/") :].strip()
            if not re.fullmatch(r"run_[0-9a-f]{16}", run_id):
                self._send_json({"error": "Invalid run ID."}, status=400)
                return
            rec = INGESTION_QUEUE.get_run(run_id)
            if not rec:
                self._send_json({"error": "Run not found."}, status=404)
                return
            # Strict IDOR guard: regular users can ONLY inspect their own ingestion runs
            if user.get("role") != "admin" and int(rec.get("user_id", -1)) != int(user["id"]):
                get_auth_store().log_activity(
                    user["id"],
                    user["email"],
                    "IDOR_RUN_BLOCKED",
                    f"Blocked cross-user access to run {run_id}",
                    is_violation=True,
                )
                self._send_json({"error": "Access denied to another user's ingestion run."}, status=403)
                return
            self._send_json({"ok": True, "run": rec})
            return

        if path == "/api/download-eml":
            user, _ = self._current_session()
            if not user:
                self._send_json({"error": "Authentication required."}, status=401)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            raw_fname = (qs.get("file") or [""])[0]
            if not raw_fname or "/" in raw_fname or "\\" in raw_fname or ".." in raw_fname or not raw_fname.endswith(".eml"):
                self._send_json({"error": "Invalid draft filename."}, status=400)
                return
            base_resolved = DRAFTS_DIR.resolve()
            target = (DRAFTS_DIR / raw_fname).resolve()
            if not target.is_relative_to(base_resolved) or not target.is_file():
                self._send_json({"error": "Draft not found."}, status=404)
                return
            self._send_bytes(target.read_bytes(), "message/rfc822", filename=target.name)
            return

        self._send_json({"error": "Not found."}, status=404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # 1. Strict Origin check against cross-site POST attacks
        if not self._verify_origin():
            self._send_json({"error": "Cross-origin requests are forbidden."}, status=403)
            return

        # 2. Enforce body size limits BEFORE parsing JSON
        max_len = MAX_CV_BODY_BYTES if path == "/api/cv-match-jobs" else MAX_JSON_BODY_BYTES
        body, err_code, err_msg = self._read_json_body(max_bytes=max_len)
        if body is None:
            self._send_json({"error": err_msg}, status=err_code)
            return

        auth = get_auth_store()
        client_ip = self._client_ip()

        try:
            # --- PUBLIC SELF-REGISTRATION PERMANENTLY BLOCKED ---
            if path == "/api/auth/register":
                auth.log_activity(
                    None,
                    (body.get("email") or "").strip().lower(),
                    "PUBLIC_SIGNUP_BLOCKED",
                    f"Blocked direct public sign-up from {client_ip}",
                    is_violation=True,
                )
                self._send_json(
                    {"error": "Direct sign-up is disabled. Only an Administrator can add new users."},
                    status=403,
                )
                return

            # --- LOGIN WITH BRUTE-FORCE RATE LIMITING ---
            if path == "/api/auth/login":
                email_key = (body.get("email") or "").strip().lower()
                if LOGIN_LIMITER.is_blocked(f"ip:{client_ip}", f"email:{email_key}"):
                    auth.log_activity(
                        None,
                        email_key,
                        "BRUTE_FORCE_BLOCKED",
                        f"Rate-limited repeated failed logins from {client_ip}",
                        is_violation=True,
                    )
                    self._send_json(
                        {"error": "Too many failed login attempts. Please wait 5 minutes and try again."},
                        status=429,
                    )
                    return

                user, err = auth.authenticate(email_key, body.get("password", ""))
                if not user:
                    LOGIN_LIMITER.record_failure(f"ip:{client_ip}", f"email:{email_key}")
                    self._send_json({"error": err}, status=401)
                    return

                LOGIN_LIMITER.reset(f"ip:{client_ip}", f"email:{email_key}")
                token, csrf_token = auth.create_session(user["id"])
                self._send_json(
                    {
                        "ok": True,
                        "token": token,
                        "csrf_token": csrf_token,
                        "user": sanitize_user_public(user),
                        "state": build_app_state(user, csrf_token),
                    },
                    set_cookie=token,
                )
                return

            # --- ALL OTHER POST ENDPOINTS REQUIRE AUTHENTICATION + VALID CSRF TOKEN ---
            user, expected_csrf = self._current_session()
            if not user:
                self._send_json({"error": "Authentication required. Please sign in first."}, status=401)
                return
            if not self._verify_csrf(expected_csrf):
                auth.log_activity(
                    user["id"],
                    user["email"],
                    "CSRF_BLOCKED",
                    f"Missing or invalid CSRF token on POST {path}",
                    is_violation=True,
                )
                self._send_json({"error": "Invalid or missing CSRF security token. Please refresh the page."}, status=403)
                return

            if path == "/api/auth/logout":
                tok = self._get_session_token()
                auth.log_activity(user["id"], user["email"], "LOGOUT", "User signed out")
                auth.delete_session(tok)
                self._send_json({"ok": True, "state": build_app_state(None)}, clear_cookie=True)
                return

            if path == "/api/auth/change-password":
                ok_pw, pw_err = auth.change_password(
                    user["id"],
                    body.get("current_password", ""),
                    body.get("new_password", ""),
                )
                if not ok_pw:
                    self._send_json({"error": pw_err}, status=400)
                    return
                # Issue a fresh rotated session + CSRF token immediately
                new_tok, new_csrf = auth.create_session(user["id"])
                refreshed = auth.get_user_by_id(user["id"])
                self._send_json(
                    {"ok": True, "token": new_tok, "csrf_token": new_csrf, "state": build_app_state(refreshed, new_csrf)},
                    set_cookie=new_tok,
                )
                return

            # --- ADMIN-ONLY ENDPOINTS ---
            if path == "/api/admin/create-user":
                if user.get("role") != "admin":
                    auth.log_activity(user["id"], user["email"], "PRIVILEGE_ESCALATION_BLOCKED", "Non-admin attempted /api/admin/create-user", is_violation=True)
                    self._send_json({"error": "Only an Administrator can add new users."}, status=403)
                    return
                new_user, err = auth.register_user(
                    body.get("full_name", ""),
                    body.get("email", ""),
                    body.get("password", ""),
                    default_profile=load_template_profile(),
                )
                if not new_user:
                    self._send_json({"error": err}, status=400)
                    return
                auth.log_activity(
                    user["id"],
                    user["email"],
                    "ADMIN_CREATE_USER",
                    f"Admin created account for {new_user['full_name']} ({new_user['email']})",
                )
                self._send_json(
                    {"ok": True, "created_user": sanitize_user_public(new_user), "overview": auth.get_admin_overview()}
                )
                return

            if path == "/api/admin/user-action":
                if user.get("role") != "admin":
                    auth.log_activity(user["id"], user["email"], "PRIVILEGE_ESCALATION_BLOCKED", "Non-admin attempted /api/admin/user-action", is_violation=True)
                    self._send_json({"error": "Administrator privileges required."}, status=403)
                    return
                target_id = int(body.get("user_id") or 0)
                action = (body.get("action") or "").strip().lower()
                target = auth.get_user_by_id(target_id)
                if not target:
                    self._send_json({"error": "User not found."}, status=404)
                    return
                if action == "suspend":
                    auth.set_user_active(target_id, False)
                    auth.log_activity(user["id"], user["email"], "ADMIN_SUSPEND", f"Suspended {target['email']}")
                elif action == "activate":
                    auth.set_user_active(target_id, True)
                    auth.log_activity(user["id"], user["email"], "ADMIN_ACTIVATE", f"Activated {target['email']}")
                elif action == "reset_cv":
                    auth.reset_user_cv(target_id)
                    auth.log_activity(user["id"], user["email"], "ADMIN_RESET_CV", f"Reset CV lock for {target['email']}")
                else:
                    self._send_json({"error": "Unknown admin action."}, status=400)
                    return
                self._send_json({"ok": True, "overview": auth.get_admin_overview()})
                return

            # --- PROFILE SAVE (STRICT OWN-IDENTITY ENFORCEMENT) ---
            if path == "/api/profile":
                ok_id, id_err = validate_profile_identity(user, body)
                if not ok_id:
                    auth.log_activity(user["id"], user["email"], "PROFILE_IDENTITY_VIOLATION", id_err, is_violation=True)
                    self._send_json({"error": id_err, "policy_violation": True}, status=403)
                    return

                if user.get("role") != "admin":
                    body.setdefault("personal", {})["email"] = user["email"]
                auth.save_user_profile(user["id"], body)
                auth.log_activity(user["id"], user["email"], "PROFILE_UPDATE", "Updated own student/career profile")

                store = get_data_store()
                _, professors = store.load_all()
                if professors:
                    for prof in professors:
                        subj, email_body, gmail_url = draft_custom_professor_email(prof, body)
                        prof.email_subject = subj
                        prof.email_body = email_body
                        prof.gmail_compose_url = gmail_url
                        prof.eml_path = str(export_eml_draft(prof, body, DRAFTS_DIR))
                    store.upsert_professors(professors)

                refreshed = auth.get_user_by_id(user["id"])
                self._send_json({"ok": True, "state": build_app_state(refreshed, expected_csrf)})
                return

            # --- CV UPLOAD & REMOTE JOB MATCHING (STRICT FILE SIGNATURE + OWN-IDENTITY LOCK) ---
            if path == "/api/cv-match-jobs":
                profile = effective_user_profile(user)
                raw_text = (body.get("cv_text") or "").strip()
                filename = (body.get("filename") or "").strip()
                file_b64 = (body.get("content_base64") or "").strip()
                saved_file_path = ""
                file_bytes: bytes = b""

                if file_b64 and filename:
                    if "," in file_b64 and file_b64.startswith("data:"):
                        file_b64 = file_b64.split(",", 1)[1]
                    try:
                        file_bytes = base64.b64decode(file_b64, validate=True)
                    except Exception:
                        self._send_json({"error": "Invalid base64 file encoding."}, status=400)
                        return
                    ok_sig, sig_err = validate_uploaded_file_signature(filename, file_bytes)
                    if not ok_sig:
                        auth.log_activity(user["id"], user["email"], "INVALID_FILE_BLOCKED", f"{filename}: {sig_err}", is_violation=True)
                        self._send_json({"error": sig_err}, status=400)
                        return
                    raw_text = extract_cv_text(filename, file_bytes)
                elif not raw_text:
                    prev_an = user.get("cv_analysis") or {}
                    existing_cv = (user.get("cv_path") or "").strip()
                    if existing_cv and Path(existing_cv).is_file():
                        fp_cv = Path(existing_cv)
                        saved_file_path = str(fp_cv)
                        filename = fp_cv.name
                        file_bytes = fp_cv.read_bytes()
                        raw_text = extract_cv_text(fp_cv.name, file_bytes)
                    elif prev_an.get("full_text") or prev_an.get("snippet"):
                        raw_text = prev_an.get("full_text") or prev_an.get("snippet") or ""
                        filename = user.get("cv_filename") or "Saved_CV.txt"

                if not raw_text or len(raw_text.strip()) < 15:
                    self._send_json(
                        {"error": "Could not read text from that CV. Upload a text-based PDF, DOCX, TXT, or paste your CV text."},
                        status=400,
                    )
                    return

                norm_hash_input = file_bytes if file_bytes else re.sub(r"\s+", " ", raw_text.strip().lower()).encode("utf-8")
                cv_sha256 = hashlib.sha256(norm_hash_input).hexdigest()
                existing_owner = auth.find_cv_hash_owner(cv_sha256)

                ok_cv, cv_err = validate_cv_ownership(user, raw_text, cv_sha256, existing_owner)
                if not ok_cv:
                    auth.log_activity(
                        user["id"],
                        user["email"],
                        "CV_OWNERSHIP_VIOLATION",
                        f"File={filename or 'pasted'} | {cv_err}",
                        is_violation=True,
                    )
                    self._send_json({"error": cv_err, "policy_violation": True}, status=403)
                    return

                if file_bytes and filename:
                    safe_name = re.sub(r"[^A-Za-z0-9._\-]+", "_", Path(filename).name) or "cv.pdf"
                    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
                    dest = (UPLOADS_DIR / f"u{user['id']}_{safe_name}").resolve()
                    if not dest.is_relative_to(UPLOADS_DIR.resolve()):
                        self._send_json({"error": "Invalid filename."}, status=400)
                        return
                    dest.write_bytes(file_bytes)
                    saved_file_path = str(dest)

                analysis = analyze_cv_text(raw_text)
                analysis["filename"] = Path(filename).name if filename else "Pasted_CV.txt"
                analysis["saved_path"] = saved_file_path or (user.get("cv_path") or "")
                analysis["uploaded_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                analysis["full_text"] = raw_text[:12000]

                auth.save_user_cv(user["id"], analysis["filename"], analysis["saved_path"], cv_sha256, analysis)
                if analysis["saved_path"]:
                    profile.setdefault("documents", {})["cv_path"] = analysis["saved_path"]
                if analysis.get("skills"):
                    profile.setdefault("research_profile", {})["key_skills"] = ", ".join(s.title() for s in analysis["skills"][:12])
                auth.save_user_profile(user["id"], profile)
                auth.log_activity(
                    user["id"],
                    user["email"],
                    "CV_VERIFIED_UPLOAD",
                    f"Verified own CV ({analysis['filename']}) — roles: {', '.join(analysis.get('inferred_roles', [])[:3])}",
                )

                search_kws = analysis.get("inferred_roles") or analysis.get("skills")[:3] or []
                job_items, job_errs = discover_jobs(keywords=search_kws, remote_only=True)
                if len(job_items) < 5:
                    broader, b_errs = discover_jobs(tracks=analysis.get("top_tracks") or [], remote_only=True)
                    job_errs.extend(b_errs)
                    seen_fps = {j.fingerprint for j in job_items}
                    for bj in broader:
                        if bj.fingerprint not in seen_fps:
                            job_items.append(bj)
                            seen_fps.add(bj.fingerprint)

                ranked_dicts = score_jobs_against_cv(job_items, analysis)
                score_by_fp = {d["fingerprint"]: d["match_score"] for d in ranked_dicts}
                for j in job_items:
                    if j.fingerprint in score_by_fp:
                        j.match_score = score_by_fp[j.fingerprint]
                store = get_data_store()
                _, new_jobs = store.upsert_jobs(job_items)

                refreshed = auth.get_user_by_id(user["id"])
                self._send_json(
                    {
                        "ok": True,
                        "analysis": {k: v for k, v in analysis.items() if k != "full_text"},
                        "found": len(ranked_dicts),
                        "new_count": new_jobs,
                        "results": ranked_dicts[:80],
                        "warnings": job_errs,
                        "state": build_app_state(refreshed, expected_csrf),
                    }
                )
                return

            # --- DISCOVERY & TRACKING ENDPOINTS (ALL AUTHENTICATED) ---
            if path == "/api/scan-scholarships":
                profile = effective_user_profile(user)
                targets = profile.get("targets", {})
                fields = body.get("fields")
                if fields is None:
                    fields = []  # All global faculties by default
                degrees = body.get("degrees") or []
                regions = body.get("regions") or []
                funding_levels = body.get("funding_levels") or []
                items, errs = discover_scholarships(
                    fields=fields,
                    degrees=degrees,
                    regions=regions,
                    funding_levels=funding_levels,
                    check_live=bool(body.get("check_live", False)),
                    include_live_news=bool(body.get("include_live_news", True)),
                )
                store = get_data_store()
                saved, new_cnt = store.upsert_scholarships(items)
                store.upsert_source_health(SOURCE_REGISTRY.snapshot_health_rows())
                auth.log_activity(user["id"], user["email"], "SEARCH_SCHOLARSHIPS", f"Found {len(saved)} scholarships")
                self._send_json({"ok": True, "found": len(saved), "new_count": new_cnt, "warnings": errs, "state": build_app_state(user, expected_csrf)})
                return

            if path == "/api/scan-grants":
                raw_kws = body.get("keywords") or []
                kws = [k.strip() for k in raw_kws.split(",") if k.strip()] if isinstance(raw_kws, str) else [str(k).strip() for k in raw_kws if str(k).strip()]
                fields = body.get("fields") or []
                include_live = bool(body.get("include_live_apis", True))
                grant_items, grant_errs = discover_grants(keywords=kws[:5], fields=fields, include_live_apis=include_live)
                store = get_data_store()
                saved_g, new_g = store.upsert_grants(grant_items)
                store.upsert_source_health(SOURCE_REGISTRY.snapshot_health_rows())
                auth.log_activity(user["id"], user["email"], "SEARCH_GRANTS", f"Query: {', '.join(kws[:3]) or 'All'} ({len(saved_g)} grants)")
                self._send_json(
                    {
                        "ok": True,
                        "found": len(saved_g),
                        "new_count": new_g,
                        "results": [g.to_dict() for g in saved_g],
                        "warnings": grant_errs,
                        "state": build_app_state(user, expected_csrf),
                    }
                )
                return

            if path == "/api/scan-conferences":
                raw_kws = body.get("keywords") or []
                kws = [k.strip() for k in raw_kws.split(",") if k.strip()] if isinstance(raw_kws, str) else [str(k).strip() for k in raw_kws if str(k).strip()]
                fields = body.get("fields") or []
                ev_types = body.get("event_types") or []
                fmt_mode = (body.get("format_mode") or "").strip()
                include_live = bool(body.get("include_live", True))
                conf_items, conf_errs = discover_conferences(
                    keywords=kws[:5],
                    fields=fields,
                    event_types=ev_types,
                    format_mode=fmt_mode,
                    include_live=include_live,
                )
                store = get_data_store()
                saved_c, new_c = store.upsert_conferences(conf_items)
                store.upsert_source_health(SOURCE_REGISTRY.snapshot_health_rows())
                auth.log_activity(user["id"], user["email"], "SEARCH_CONFERENCES", f"Query: {', '.join(kws[:3]) or 'All'} ({len(saved_c)} events)")
                self._send_json(
                    {
                        "ok": True,
                        "found": len(saved_c),
                        "new_count": new_c,
                        "results": [c.to_dict() for c in saved_c],
                        "warnings": conf_errs,
                        "state": build_app_state(user, expected_csrf),
                    }
                )
                return

            if path == "/api/jobs/run":
                kind = (body.get("kind") or "jobs").strip().lower()
                if kind not in ("jobs", "tasks", "scholarships", "grants", "conferences", "professors", "all"):
                    self._send_json({"error": "Invalid ingestion run kind."}, status=400)
                    return
                profile = effective_user_profile(user)
                raw_kws = body.get("keywords") or []
                kws = [k.strip() for k in raw_kws.split(",") if k.strip()] if isinstance(raw_kws, str) else [str(k).strip() for k in raw_kws if str(k).strip()]
                fields_arg = body.get("fields") or []
                tracks_arg = body.get("tracks") or []
                cats_arg = body.get("categories") or []
                remote_only_arg = bool(body.get("remote_only", False))
                include_live_arg = bool(body.get("include_live", True))
                # Capture active DB settings for background worker parity
                db_path_snap = DB_PATH
                db_url_snap = _active_db_url()

                def _persist_run(run_rec: dict) -> None:
                    st = UniversityBotStore(db_path_snap, db_url=db_url_snap)
                    st.save_ingestion_run(run_rec)
                    st.upsert_source_health(SOURCE_REGISTRY.snapshot_health_rows())

                def _worker(progress_cb) -> dict:
                    st = UniversityBotStore(db_path_snap, db_url=db_url_snap)
                    total_found = 0
                    total_new = 0
                    errs: list[str] = []
                    if kind in ("jobs", "all"):
                        progress_cb({"progress_pct": 25, "message": "Scanning 105+ global job boards..."})
                        j_items, j_errs = discover_jobs(keywords=kws[:5], tracks=tracks_arg, remote_only=remote_only_arg)
                        j_saved, j_new = st.upsert_jobs(j_items)
                        total_found += len(j_saved)
                        total_new += j_new
                        errs.extend(j_errs)
                    if kind in ("tasks", "all"):
                        progress_cb({"progress_pct": 50, "message": "Scanning 72+ live task feeds & 32 platforms..."})
                        t_items, t_errs = discover_tasks(keywords=kws[:5], categories=cats_arg)
                        t_saved, t_new = st.upsert_tasks(t_items)
                        total_found += len(t_saved)
                        total_new += t_new
                        errs.extend(t_errs)
                    if kind in ("scholarships", "all"):
                        progress_cb({"progress_pct": 70, "message": "Scanning global all-faculty scholarships..."})
                        s_items, s_errs = discover_scholarships(fields=fields_arg, check_live=False, include_live_news=include_live_arg)
                        s_saved, s_new = st.upsert_scholarships(s_items)
                        total_found += len(s_saved)
                        total_new += s_new
                        errs.extend(s_errs)
                    if kind in ("grants", "all"):
                        progress_cb({"progress_pct": 80, "message": "Scanning research grants & global funders..."})
                        g_items, g_errs = discover_grants(keywords=kws[:5], fields=fields_arg, include_live_apis=include_live_arg)
                        g_saved, g_new = st.upsert_grants(g_items)
                        total_found += len(g_saved)
                        total_new += g_new
                        errs.extend(g_errs)
                    if kind in ("conferences", "all"):
                        progress_cb({"progress_pct": 92, "message": "Scanning worldwide conferences & seminars..."})
                        c_items, c_errs = discover_conferences(keywords=kws[:5], fields=fields_arg, include_live=include_live_arg)
                        c_saved, c_new = st.upsert_conferences(c_items)
                        total_found += len(c_saved)
                        total_new += c_new
                        errs.extend(c_errs)
                    if kind == "professors":
                        progress_cb({"progress_pct": 60, "message": "Querying OpenAlex professors & labs..."})
                        targets = profile.get("targets", {})
                        topics = kws or targets.get("research_topics") or ["biomedical AI"]
                        profs, p_errs = find_matching_professors(topics=topics[:4], countries_iso2=targets.get("countries_iso2") or [])
                        for pr in profs:
                            subj, eb, gu = draft_custom_professor_email(pr, profile)
                            pr.email_subject, pr.email_body, pr.gmail_compose_url = subj, eb, gu
                            pr.eml_path = str(export_eml_draft(pr, profile, DRAFTS_DIR))
                        p_saved, p_new = st.upsert_professors(profs)
                        total_found += len(p_saved)
                        total_new += p_new
                        errs.extend(p_errs)
                    return {"total": total_found, "new": total_new, "errors": errs[:25]}

                rec = INGESTION_QUEUE.submit(kind=kind, user_id=int(user["id"]), worker_fn=_worker, on_persist=_persist_run)
                auth.log_activity(user["id"], user["email"], "ASYNC_SCAN_QUEUED", f"{kind} ({rec['run_id']})")
                self._send_json({"ok": True, "run_id": rec["run_id"], "run": rec}, status=HTTPStatus.ACCEPTED)
                return

            if path == "/api/find-professors":
                profile = effective_user_profile(user)
                targets = profile.get("targets", {})
                topics = body.get("topics") or targets.get("research_topics") or ["biomedical AI"]
                if isinstance(topics, str):
                    topics = [t.strip() for t in topics.split(",") if t.strip()]
                countries = body.get("countries")
                if countries is None:
                    countries = targets.get("countries_iso2") or []
                max_per = min(15, max(1, int(body.get("max_per_topic") or 6)))
                tpl = (body.get("email_template") or "").strip().lower()

                profs, errs = find_matching_professors(topics=topics[:5], countries_iso2=countries, max_per_topic=max_per)
                for prof in profs:
                    subj, email_body, gmail_url = draft_custom_professor_email(prof, profile, template=tpl)
                    prof.email_subject = subj
                    prof.email_body = email_body
                    prof.gmail_compose_url = gmail_url
                    prof.eml_path = str(export_eml_draft(prof, profile, DRAFTS_DIR))

                store = get_data_store()
                saved, new_cnt = store.upsert_professors(profs)
                auth.log_activity(user["id"], user["email"], "SEARCH_PROFESSORS", f"Topics: {', '.join(topics[:3])} ({len(saved)} matched)")
                self._send_json({"ok": True, "found": len(saved), "new_count": new_cnt, "warnings": errs, "state": build_app_state(user, expected_csrf)})
                return

            if path == "/api/find-jobs":
                raw_kws = body.get("keywords") or []
                kws = [k.strip() for k in raw_kws.split(",") if k.strip()] if isinstance(raw_kws, str) else [str(k).strip() for k in raw_kws if str(k).strip()]
                tracks = body.get("tracks") or []
                remote_only = bool(body.get("remote_only", False))

                job_items, job_errs = discover_jobs(keywords=kws[:5], tracks=tracks, remote_only=remote_only)
                store = get_data_store()
                saved_jobs, new_jobs = store.upsert_jobs(job_items)
                auth.log_activity(user["id"], user["email"], "SEARCH_JOBS", f"Query: {', '.join(kws[:3]) or 'All'} ({len(saved_jobs)} results)")
                self._send_json(
                    {
                        "ok": True,
                        "found": len(saved_jobs),
                        "new_count": new_jobs,
                        "results": [j.to_dict() for j in saved_jobs],
                        "warnings": job_errs,
                        "state": build_app_state(user, expected_csrf),
                    }
                )
                return

            if path == "/api/find-tasks":
                raw_kws = body.get("keywords") or []
                kws = [k.strip() for k in raw_kws.split(",") if k.strip()] if isinstance(raw_kws, str) else [str(k).strip() for k in raw_kws if str(k).strip()]
                cats = body.get("categories") or []
                task_items, task_errs = discover_tasks(keywords=kws[:5], categories=cats)
                store = get_data_store()
                saved_tasks, new_tasks = store.upsert_tasks(task_items)
                auth.log_activity(user["id"], user["email"], "SEARCH_TASKS", f"Query: {', '.join(kws[:3]) or 'All'} ({len(saved_tasks)} results)")
                self._send_json(
                    {
                        "ok": True,
                        "found": len(saved_tasks),
                        "new_count": new_tasks,
                        "results": [t.to_dict() for t in saved_tasks],
                        "warnings": task_errs,
                        "state": build_app_state(user, expected_csrf),
                    }
                )
                return

            if path == "/api/scan-all":
                profile = effective_user_profile(user)
                targets = profile.get("targets", {})
                sch_items, sch_errs = discover_scholarships(
                    fields=targets.get("fields") or ["engineering", "medical"],
                    degrees=targets.get("degrees") or ["bachelors", "masters", "phd", "medical_fellowship"],
                    check_live=True,
                    include_live_news=True,
                )
                profs, prof_errs = find_matching_professors(
                    topics=targets.get("research_topics") or ["biomedical AI", "robotics"],
                    countries_iso2=targets.get("countries_iso2") or [],
                    max_per_topic=6,
                )
                for prof in profs:
                    subj, email_body, gmail_url = draft_custom_professor_email(prof, profile)
                    prof.email_subject = subj
                    prof.email_body = email_body
                    prof.gmail_compose_url = gmail_url
                    prof.eml_path = str(export_eml_draft(prof, profile, DRAFTS_DIR))

                job_items, job_errs = discover_jobs()
                task_items, task_errs = discover_tasks()
                grant_items, grant_errs = discover_grants()
                conf_items, conf_errs = discover_conferences()

                store = get_data_store()
                s_saved, s_new = store.upsert_scholarships(sch_items)
                p_saved, p_new = store.upsert_professors(profs)
                j_saved, j_new = store.upsert_jobs(job_items)
                t_saved, t_new = store.upsert_tasks(task_items)
                g_saved, g_new = store.upsert_grants(grant_items)
                c_saved, c_new = store.upsert_conferences(conf_items)
                store.upsert_source_health(SOURCE_REGISTRY.snapshot_health_rows())
                auth.log_activity(user["id"], user["email"], "FULL_SCAN", f"{len(s_saved)} sch, {len(g_saved)} grants, {len(c_saved)} confs, {len(j_saved)} jobs, {len(t_saved)} tasks")
                self._send_json(
                    {
                        "ok": True,
                        "scholarships_found": len(s_saved),
                        "scholarships_new": s_new,
                        "professors_found": len(p_saved),
                        "professors_new": p_new,
                        "jobs_found": len(j_saved),
                        "jobs_new": j_new,
                        "tasks_found": len(t_saved),
                        "tasks_new": t_new,
                        "grants_found": len(g_saved),
                        "grants_new": g_new,
                        "conferences_found": len(c_saved),
                        "conferences_new": c_new,
                        "warnings": sch_errs + prof_errs + job_errs + task_errs + grant_errs + conf_errs,
                        "state": build_app_state(user, expected_csrf),
                    }
                )
                return

            if path == "/api/status":
                kind = body.get("kind", "")
                fingerprint = (body.get("fingerprint") or "").strip()
                status_val = (body.get("status") or "").strip()
                allowed_statuses = {"saved", "in_progress", "applied", "drafted", "emailed", "replied", "interview", "completed", "paid", "registered", "submitted"}
                if kind not in ("scholarship", "professor", "job", "task", "grant", "conference") or not fingerprint or status_val not in allowed_statuses:
                    self._send_json({"error": "Invalid status payload."}, status=400)
                    return
                store = get_data_store()
                table = {"scholarship": "scholarships", "professor": "professors", "job": "jobs", "task": "tasks", "grant": "grants", "conference": "conferences"}[kind]
                with store._connect() as conn:
                    conn.execute(f"UPDATE {table} SET status = ? WHERE fingerprint = ?", (status_val, fingerprint))
                store._invalidate_cache()
                auth.log_activity(user["id"], user["email"], "STATUS_UPDATE", f"{kind} -> {status_val}")
                self._send_json({"ok": True})
                return

            if path == "/api/update-email":
                fingerprint = (body.get("fingerprint") or "").strip()
                subject = (body.get("subject") or "")[:300]
                email_body = (body.get("body") or "")[:8000]
                tpl = (body.get("email_template") or "").strip().lower()
                if not fingerprint:
                    self._send_json({"error": "Missing fingerprint."}, status=400)
                    return
                profile = effective_user_profile(user)
                store = get_data_store()
                _, profs = store.load_all()
                target_prof = next((p for p in profs if p.fingerprint == fingerprint), None)
                if not target_prof:
                    self._send_json({"error": "Professor not found."}, status=404)
                    return
                if tpl in EMAIL_TEMPLATES and not email_body:
                    subject, email_body, gmail_url = draft_custom_professor_email(target_prof, profile, template=tpl)
                    target_prof.email_subject = subject
                    target_prof.email_body = email_body
                    target_prof.gmail_compose_url = gmail_url
                else:
                    target_prof.email_subject = subject
                    target_prof.email_body = email_body
                    ok_cite, _ = verify_email_citations(email_body, target_prof.recent_papers)
                    target_prof.citation_verified = ok_cite
                    gmail_params = urllib.parse.urlencode({"view": "cm", "fs": "1", "su": subject, "body": email_body})
                    target_prof.gmail_compose_url = f"https://mail.google.com/mail/?{gmail_params}"
                target_prof.eml_path = str(export_eml_draft(target_prof, profile, DRAFTS_DIR))
                store.upsert_professors([target_prof])
                self._send_json({"ok": True, "professor": target_prof.to_dict()})
                return

            if path == "/api/autofill":
                url = (body.get("url") or "").strip()
                parsed_target = urllib.parse.urlparse(url)
                if parsed_target.scheme not in ("http", "https") or not parsed_target.netloc:
                    self._send_json({"error": "Please enter a valid http(s):// portal URL."}, status=400)
                    return
                profile = effective_user_profile(user)
                snippet_path = REPORTS_DIR / "autofill_snippet.js"
                msg = launch_assisted_autofill(url, profile, snippet_path)
                auth.log_activity(user["id"], user["email"], "AUTOFILL_LAUNCH", url[:160])
                self._send_json({"ok": True, "message": msg})
                return

            self._send_json({"error": "Unknown API endpoint."}, status=404)
        except Exception:
            # Never leak Python stack traces or internal file paths to clients
            self._send_json({"error": "Internal server error."}, status=500)


def main() -> int:
    parser = argparse.ArgumentParser(description="Launch hardened UNIAPPLY° Web UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    auth = get_auth_store()
    data_store = get_data_store()
    # Pre-warm workspace snapshot cache in background so first page load is instant
    threading.Thread(target=data_store.load_workspace_snapshot, daemon=True).start()
    url = f"http://{args.host}:{args.port}"
    server = ThreadingHTTPServer((args.host, args.port), UniAppHandler)
    print(f"UNIAPPLY° Hardened Server running at: {url}", flush=True)
    print(f"Database : {data_store.backend_label}", flush=True)
    if auth.bootstrap_admin_password:
        print("=" * 68, flush=True)
        print("FIRST-TIME ADMIN CREDENTIALS (save securely & change after login!)", flush=True)
        print(f"  Admin Email   : {DEFAULT_ADMIN_EMAIL}", flush=True)
        print(f"  Admin Password: {auth.bootstrap_admin_password}", flush=True)
        print("=" * 68, flush=True)
    else:
        print(f"Admin Email: {DEFAULT_ADMIN_EMAIL} (use your configured password)", flush=True)
    print("Keep this window open while using the app. Press Ctrl+C to stop.", flush=True)

    if not args.no_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped cleanly.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
