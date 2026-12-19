"""Zero-dependency HTTP client with gzip, retries, and live reachability checks."""

from __future__ import annotations

from datetime import datetime, timezone
import email.utils
import gzip
import html
import json
import re
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from uni_bot.config import REQUEST_TIMEOUT, USER_AGENT


def _ssl_ctx() -> ssl.SSLContext:
    return ssl.create_default_context()


def fetch_raw(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = REQUEST_TIMEOUT,
    retries: int = 1,
) -> tuple[int, str, str]:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,application/xml,application/rss+xml,text/html,*/*;q=0.8",
        "Accept-Encoding": "gzip",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if headers:
        req_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
                status = getattr(resp, "status", 200)
                final_url = resp.geturl()
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                charset = resp.headers.get_content_charset() or "utf-8"
                return status, final_url, raw.decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < retries:
                time.sleep(1.2)
                continue
            return exc.code, exc.geturl() or url, ""
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(0.6)
    raise RuntimeError(f"Failed fetching {url}: {last_err}")


def fetch_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = REQUEST_TIMEOUT,
) -> Any:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    status, _, body = fetch_raw(url, headers=hdrs, timeout=timeout)
    if status >= 400 or not body.strip():
        raise RuntimeError(f"HTTP {status} from {url}")
    return json.loads(body)


def check_url_live(url: str, timeout: int = 9) -> tuple[bool, int | None]:
    req_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    }
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
            status = getattr(resp, "status", 200)
            resp.read(4096)
            return (200 <= status < 400), status
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 405, 429):
            return True, exc.code
        return False, exc.code
    except Exception:  # noqa: BLE001
        return False, None


def strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_date_iso(value: Any) -> str:
    """Convert Unix epoch, ISO-8601, or RFC-2822 RSS date into clean YYYY-MM-DD."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        if ts > 1_000_000_000:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        return ""
    s = str(value).strip()
    if not s:
        return ""
    if s.isdigit():
        return normalize_date_iso(int(s))
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return ""
