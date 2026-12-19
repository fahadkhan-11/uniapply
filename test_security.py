"""16-Point OWASP & Anti-Abuse Automated Security Test Suite for UNIAPPLY°."""

from __future__ import annotations

import base64
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import urllib.error
import urllib.request

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import app as web_app
from uni_bot.auth import AuthStore, DEFAULT_ADMIN_EMAIL


def _req(url: str, *, method: str = "GET", body: dict | bytes | None = None, headers: dict | None = None):
    hdrs = dict(headers or {})
    data = None
    if isinstance(body, dict):
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        data = body
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read()
            return resp.status, dict(resp.headers), raw
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def run_security_suite() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        orig_db = web_app.DB_PATH
        orig_uploads = web_app.UPLOADS_DIR
        web_app.DB_PATH = tmp_path / "sec_test.db"
        web_app.UPLOADS_DIR = tmp_path / "uploads"
        web_app.LOGIN_LIMITER._buckets.clear()

        auth = AuthStore(web_app.DB_PATH)
        admin_pw = auth.bootstrap_admin_password
        assert admin_pw and len(admin_pw) >= 12, "Expected strong auto-generated admin password"

        srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.UniAppHandler)
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        try:
            # 1. OWASP HTTP Security Headers + Server Fingerprinting Hidden
            st, hdrs, raw_html = _req(f"{base}/")
            assert st == 200
            low_hdrs = {k.lower(): v for k, v in hdrs.items()}
            assert low_hdrs.get("x-content-type-options") == "nosniff"
            assert low_hdrs.get("x-frame-options") == "DENY"
            assert low_hdrs.get("referrer-policy") == "no-referrer"
            assert "frame-ancestors 'none'" in low_hdrs.get("content-security-policy", "")
            assert "no-store" in low_hdrs.get("cache-control", "")
            assert "python" not in low_hdrs.get("server", "").lower()

            # 2. Zero Hardcoded Passwords / Secrets / HTML Comments in Served Frontend
            html_txt = raw_html.decode("utf-8")
            assert "Admin@1234" not in html_txt
            assert "fillDefaultAdmin" not in html_txt
            assert admin_pw not in html_txt
            assert "<!--" not in html_txt

            # 3. Unauthenticated Access Strictly Blocked (Zero Data Leak)
            st, _, raw = _req(f"{base}/api/state")
            assert st == 200
            st_json = json.loads(raw.decode())
            assert st_json["authenticated"] is False and st_json["current_user"] is None
            assert "profile" not in st_json and "jobs" not in st_json and "scholarships" not in st_json

            for ep in ("/api/profile", "/api/cv-match-jobs", "/api/find-jobs", "/api/find-tasks", "/api/status", "/api/update-email", "/api/autofill"):
                st, _, _ = _req(f"{base}{ep}", method="POST", body={})
                assert st == 401, f"Expected 401 on unauthenticated POST {ep}, got {st}"
            st, _, _ = _req(f"{base}/api/download-eml?file=test.eml")
            assert st == 401

            # 4. Public Self-Registration Blocked (403)
            st, _, _ = _req(f"{base}/api/auth/register", method="POST", body={"full_name": "Attacker", "email": "x@x.com", "password": "Password1!"})
            assert st == 403

            # 5. SQL Injection Login Bypass Blocked (401)
            st, _, _ = _req(f"{base}/api/auth/login", method="POST", body={"email": "' OR '1'='1' --", "password": "x"})
            assert st == 401

            # 6. Cross-Origin POST Attack Blocked (403)
            st, _, _ = _req(
                f"{base}/api/auth/login",
                method="POST",
                body={"email": DEFAULT_ADMIN_EMAIL, "password": admin_pw},
                headers={"Origin": "https://evil-attacker.example"},
            )
            assert st == 403

            # 7. Brute-Force Rate Limiting Enforced (429)
            web_app.LOGIN_LIMITER._buckets.clear()
            for _ in range(5):
                st, _, _ = _req(f"{base}/api/auth/login", method="POST", body={"email": "victim@test.com", "password": "WrongPassword1"})
                assert st == 401
            st, _, _ = _req(f"{base}/api/auth/login", method="POST", body={"email": "victim@test.com", "password": "WrongPassword1"})
            assert st == 429, f"Expected 429 rate limit, got {st}"
            web_app.LOGIN_LIMITER._buckets.clear()

            # 8. Admin Login + Strong Password Enforcement + Admin-Only User Creation
            st, _, raw = _req(f"{base}/api/auth/login", method="POST", body={"email": DEFAULT_ADMIN_EMAIL, "password": admin_pw})
            assert st == 200
            adm_login = json.loads(raw.decode())
            adm_tok, adm_csrf = adm_login["token"], adm_login["csrf_token"]
            adm_hdrs = {"X-Session-Token": adm_tok, "X-CSRF-Token": adm_csrf}

            # Reject weak password
            st, _, _ = _req(f"{base}/api/admin/create-user", method="POST", body={"full_name": "Ali Khan", "email": "ali@test.com", "password": "weak"}, headers=adm_hdrs)
            assert st == 400

            # Create Ali & Zara cleanly
            st, _, _ = _req(f"{base}/api/admin/create-user", method="POST", body={"full_name": "Ali Khan", "email": "ali@test.com", "password": "AliPassword1"}, headers=adm_hdrs)
            assert st == 200
            st, _, _ = _req(f"{base}/api/admin/create-user", method="POST", body={"full_name": "Zara Malik", "email": "zara@test.com", "password": "ZaraPassword1"}, headers=adm_hdrs)
            assert st == 200

            # Sign in as Ali
            st, _, raw = _req(f"{base}/api/auth/login", method="POST", body={"email": "ali@test.com", "password": "AliPassword1"})
            assert st == 200
            ali_login = json.loads(raw.decode())
            ali_tok, ali_csrf = ali_login["token"], ali_login["csrf_token"]
            ali_hdrs = {"X-Session-Token": ali_tok, "X-CSRF-Token": ali_csrf}

            # 9. Privilege Escalation Blocked for Regular User (403)
            st, _, _ = _req(f"{base}/api/admin/overview", headers={"X-Session-Token": ali_tok})
            assert st == 403
            st, _, _ = _req(f"{base}/api/admin/create-user", method="POST", body={"full_name": "Hack", "email": "h@h.com", "password": "HackPassword1"}, headers=ali_hdrs)
            assert st == 403
            st, _, _ = _req(f"{base}/api/admin/user-action", method="POST", body={"user_id": 1, "action": "suspend"}, headers=ali_hdrs)
            assert st == 403

            # 10. CSRF Protection Enforced (403 without valid X-CSRF-Token)
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={"personal": {"first_name": "Ali", "last_name": "Khan", "email": "ali@test.com"}}, headers={"X-Session-Token": ali_tok})
            assert st == 403
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={"personal": {"first_name": "Ali", "last_name": "Khan", "email": "ali@test.com"}}, headers={"X-Session-Token": ali_tok, "X-CSRF-Token": "forged-token"})
            assert st == 403

            # 11. Single-Identity Profile Email & Name Lock (403)
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={"personal": {"first_name": "Ali", "last_name": "Khan", "email": "other@gmail.com"}}, headers=ali_hdrs)
            assert st == 403
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={"personal": {"first_name": "Imran", "last_name": "Shah", "email": "ali@test.com"}}, headers=ali_hdrs)
            assert st == 403
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={"personal": {"first_name": "Ali", "last_name": "Khan", "email": "ali@test.com"}}, headers=ali_hdrs)
            assert st == 200

            # 12. CV File Signature Validation + Ownership Lock
            fake_exe_b64 = base64.b64encode(b"MZ\x90\x00fake-executable-payload").decode()
            st, _, _ = _req(f"{base}/api/cv-match-jobs", method="POST", body={"filename": "malware.pdf", "content_base64": fake_exe_b64}, headers=ali_hdrs)
            assert st == 400, f"Expected 400 for disguised .exe as .pdf, got {st}"

            st, _, _ = _req(f"{base}/api/cv-match-jobs", method="POST", body={"cv_text": "Ali Khan - Contact: stranger@gmail.com - Python React Engineer"}, headers=ali_hdrs)
            assert st == 403

            st, _, _ = _req(f"{base}/api/cv-match-jobs", method="POST", body={"cv_text": "Bilal Tariq - Social Media Manager - Instagram TikTok Meta Ads"}, headers=ali_hdrs)
            assert st == 403

            # 13. Path Traversal Blocked on /api/download-eml
            for bad in ("../../profile.json", "..\\..\\app.py", "etc/passwd", "evil.txt"):
                st, _, _ = _req(f"{base}/api/download-eml?file={bad}", headers={"X-Session-Token": ali_tok})
                assert st in (400, 404), f"Traversal payload {bad} returned {st}"

            # 14. Oversized Payload DoS Blocked (413)
            huge_body = b'{"x":"' + (b"A" * (300 * 1024)) + b'"}'
            st, _, _ = _req(f"{base}/api/profile", method="POST", body=huge_body, headers=ali_hdrs)
            assert st == 413, f"Expected 413 for oversized JSON, got {st}"

            # 15. Password Change Rotates & Revokes Old Sessions
            st, _, raw = _req(
                f"{base}/api/auth/change-password",
                method="POST",
                body={"current_password": "AliPassword1", "new_password": "AliNewStrong2"},
                headers=ali_hdrs,
            )
            assert st == 200
            new_ali = json.loads(raw.decode())
            # Old token MUST now be rejected
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={}, headers=ali_hdrs)
            assert st == 401
            # New rotated token works
            st, _, raw_st = _req(f"{base}/api/state", headers={"X-Session-Token": new_ali["token"]})
            assert st == 200 and json.loads(raw_st.decode())["authenticated"] is True

            # 16. Admin Suspend Revokes User Session & Audit Log Captures Violations
            st, _, raw = _req(f"{base}/api/admin/overview", headers={"X-Session-Token": adm_tok})
            assert st == 200
            ov = json.loads(raw.decode())
            assert ov["summary"]["total_violations"] >= 4
            ali_row = next(u for u in ov["users"] if u["email"] == "ali@test.com")
            st, _, _ = _req(f"{base}/api/admin/user-action", method="POST", body={"user_id": ali_row["id"], "action": "suspend"}, headers=adm_hdrs)
            assert st == 200
            st, _, _ = _req(f"{base}/api/profile", method="POST", body={}, headers={"X-Session-Token": new_ali["token"], "X-CSRF-Token": new_ali["csrf_token"]})
            assert st == 401

            # 17. Unauthenticated Access Blocked (401) on New Endpoints
            for ep in ("/api/sources/health", "/api/jobs/runs", "/api/jobs/run/run_0123456789abcdef"):
                st, _, _ = _req(f"{base}{ep}")
                assert st == 401, f"Expected 401 on unauth GET {ep}, got {st}"
            for ep in ("/api/scan-grants", "/api/scan-conferences", "/api/jobs/run"):
                st, _, _ = _req(f"{base}{ep}", method="POST", body={})
                assert st == 401, f"Expected 401 on unauth POST {ep}, got {st}"

            # 18. RBAC on /api/sources/health + CSRF on New POST Routes
            st, _, _ = _req(
                f"{base}/api/admin/create-user",
                method="POST",
                body={"full_name": "Sara Noor", "email": "sara@test.com", "password": "SaraPassword1"},
                headers=adm_hdrs,
            )
            assert st == 200
            st, _, raw = _req(f"{base}/api/auth/login", method="POST", body={"email": "sara@test.com", "password": "SaraPassword1"})
            assert st == 200
            sara_login = json.loads(raw.decode())
            sara_tok, sara_csrf = sara_login["token"], sara_login["csrf_token"]
            sara_hdrs = {"X-Session-Token": sara_tok, "X-CSRF-Token": sara_csrf}

            # Regular user gets aggregate health only (no internal per-source URL list)
            st, _, raw = _req(f"{base}/api/sources/health", headers={"X-Session-Token": sara_tok})
            assert st == 200
            sara_sh = json.loads(raw.decode())
            assert "sources" not in sara_sh and sara_sh["total_sources"] >= 180
            # Admin gets full source list
            st, _, raw = _req(f"{base}/api/sources/health", headers={"X-Session-Token": adm_tok})
            assert st == 200 and "sources" in json.loads(raw.decode())

            # CSRF enforced on /api/scan-grants, /api/scan-conferences and /api/jobs/run
            st, _, _ = _req(f"{base}/api/scan-grants", method="POST", body={"include_live_apis": False}, headers={"X-Session-Token": sara_tok})
            assert st == 403
            st, _, _ = _req(f"{base}/api/scan-conferences", method="POST", body={"include_live": False}, headers={"X-Session-Token": sara_tok})
            assert st == 403
            st, _, _ = _req(f"{base}/api/jobs/run", method="POST", body={"kind": "grants", "include_live": False}, headers={"X-Session-Token": sara_tok})
            assert st == 403

            # 19. Strict IDOR Protection on Async Ingestion Runs (403 cross-user)
            st, _, raw = _req(f"{base}/api/jobs/run", method="POST", body={"kind": "grants", "include_live": False}, headers=adm_hdrs)
            assert st == 202
            adm_run_id = json.loads(raw.decode())["run_id"]
            # Regular user Sara tries to read Admin's run_id -> MUST be blocked (403)
            st, _, _ = _req(f"{base}/api/jobs/run/{adm_run_id}", headers={"X-Session-Token": sara_tok})
            assert st == 403, f"Expected 403 IDOR block on cross-user run, got {st}"
            # Owner (Admin) can read it cleanly
            st, _, _ = _req(f"{base}/api/jobs/run/{adm_run_id}", headers={"X-Session-Token": adm_tok})
            assert st == 200
            # Malformed run_id rejected (400)
            st, _, _ = _req(f"{base}/api/jobs/run/../../etc/passwd", headers={"X-Session-Token": sara_tok})
            assert st == 400

            print("ALL 19 OWASP, RBAC, IDOR & ANTI-ABUSE SECURITY TESTS PASSED!")
        finally:
            srv.shutdown()
            srv.server_close()
            web_app.DB_PATH = orig_db
            web_app.UPLOADS_DIR = orig_uploads
            web_app.LOGIN_LIMITER._buckets.clear()


if __name__ == "__main__":
    run_security_suite()
