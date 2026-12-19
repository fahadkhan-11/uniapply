"""Vercel Python Serverless Function entrypoint for UNIAPPLY°.

Exposes `handler` (subclass of `http.server.BaseHTTPRequestHandler`) directly to Vercel's
Python runtime, preserving all 19 OWASP security controls, Neon PostgreSQL SSL pooling,
gzip compression, CSRF validation, and all 24 REST endpoints.
"""

from __future__ import annotations

from pathlib import Path
import sys
import urllib.parse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import UniAppHandler  # noqa: E402


class handler(UniAppHandler):
    """Vercel serverless HTTP request handler with clean rewrite-path restoration."""

    def _restore_vercel_path(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        vp = ""
        kept_qs: list[tuple[str, str]] = []
        for k, v in qs:
            if k == "__vp" and not vp:
                vp = v
            else:
                kept_qs.append((k, v))

        if vp:
            clean_path = "/" + vp.lstrip("/")
        elif parsed.path in ("/api/index.py", "/api/index"):
            # Fallback to Vercel forwarded path headers or root `/`
            hdr_path = (
                self.headers.get("x-invoke-path")
                or self.headers.get("x-matched-path")
                or self.headers.get("x-vercel-original-path")
                or "/"
            ).strip()
            clean_path = "/" if hdr_path in ("/api/index.py", "/api/index", "") else hdr_path
        else:
            clean_path = parsed.path or "/"

        new_query = urllib.parse.urlencode(kept_qs)
        self.path = f"{clean_path}?{new_query}" if new_query else clean_path

    def do_GET(self) -> None:
        self._restore_vercel_path()
        super().do_GET()

    def do_POST(self) -> None:
        self._restore_vercel_path()
        super().do_POST()

    def do_HEAD(self) -> None:
        self._restore_vercel_path()
        self.send_response(200)
        self._apply_security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
