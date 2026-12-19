"""Vercel Python Serverless Function entrypoint for UNIAPPLY°.

Exposes `handler` (subclass of `http.server.BaseHTTPRequestHandler`) directly to Vercel's
Python runtime, preserving all 19 OWASP security controls, Neon PostgreSQL SSL pooling,
gzip compression, CSRF validation, and all 24 REST endpoints.
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import UniAppHandler  # noqa: E402


class handler(UniAppHandler):
    """Vercel serverless HTTP request handler."""

    def do_HEAD(self) -> None:
        self.send_response(200)
        self._apply_security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
