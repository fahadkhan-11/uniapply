"""Declarative Source Registry, Circuit Breakers, Per-Host Rate Limiters, ETag Cache & Async Ingestion Queue.

Guarantees:
- Every external source has declarative metadata (tier, auth_mode, fields, regions, url)
- Per-domain concurrency semaphores & minimum spacing prevent upstream 429 bans
- Automatic circuit breaker quarantines dead/failing endpoints with exponential cooldown
- Conditional HTTP caching (ETag / Last-Modified -> 304 Not Modified) avoids redundant bandwidth
- Bounded background IngestionQueue supports non-blocking async scan runs with incremental polling
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
import json
import secrets
import ssl
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from uni_bot.config import REQUEST_TIMEOUT, USER_AGENT


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class SourceDescriptor:
    source_id: str
    name: str
    category: str  # "jobs" | "tasks" | "scholarships" | "grants" | "professors"
    tier: str      # "official_api" | "rss_atom" | "curated_portal" | "aggregator"
    url: str
    auth_mode: str = "public_no_auth"
    fields: tuple[str, ...] = ("all_fields",)
    regions: tuple[str, ...] = ("Global",)
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "name": self.name,
            "category": self.category,
            "tier": self.tier,
            "url": self.url,
            "auth_mode": self.auth_mode,
            "fields": list(self.fields),
            "regions": list(self.regions),
            "enabled": self.enabled,
        }


@dataclass
class SourceHealthState:
    source_id: str
    name: str
    category: str
    tier: str
    url: str
    health_status: str = "unknown"  # "healthy" | "degraded" | "quarantined" | "unknown"
    consecutive_failures: int = 0
    total_ok: int = 0
    total_fail: int = 0
    last_http_status: int | None = None
    last_latency_ms: int = 0
    items_last_run: int = 0
    last_ok_at: str = ""
    last_error: str = ""
    quarantine_until: float = 0.0
    updated_at: str = field(default_factory=_utc_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "name": self.name,
            "category": self.category,
            "tier": self.tier,
            "url": self.url,
            "health_status": self.health_status,
            "consecutive_failures": self.consecutive_failures,
            "total_ok": self.total_ok,
            "total_fail": self.total_fail,
            "last_http_status": self.last_http_status,
            "last_latency_ms": self.last_latency_ms,
            "items_last_run": self.items_last_run,
            "last_ok_at": self.last_ok_at,
            "last_error": self.last_error[:200],
            "updated_at": self.updated_at,
        }


class DomainRateLimiter:
    """Thread-safe per-host semaphore & gentle pacing so parallel crawlers never hammer a single host."""

    def __init__(self, max_per_host: int = 3, min_interval_sec: float = 0.12) -> None:
        self._max_per_host = max_per_host
        self._min_interval = min_interval_sec
        self._lock = threading.Lock()
        self._sems: dict[str, threading.Semaphore] = {}
        self._last_hit: dict[str, float] = {}

    def _host_for(self, url: str) -> str:
        return (urllib.parse.urlsplit(url).hostname or "default").lower()

    def acquire(self, url: str) -> str:
        host = self._host_for(url)
        with self._lock:
            sem = self._sems.get(host)
            if sem is None:
                sem = threading.Semaphore(self._max_per_host)
                self._sems[host] = sem
        sem.acquire()
        with self._lock:
            now = time.monotonic()
            prev = self._last_hit.get(host, 0.0)
            wait = self._min_interval - (now - prev)
            if wait > 0:
                self._last_hit[host] = now + wait
            else:
                self._last_hit[host] = now
        if wait > 0:
            time.sleep(min(wait, 0.5))
        return host

    def release(self, host: str) -> None:
        with self._lock:
            sem = self._sems.get(host)
        if sem is not None:
            sem.release()


class ConditionalHTTPCache:
    """In-memory ETag / Last-Modified HTTP cache honoring 304 Not Modified responses."""

    def __init__(self, max_entries: int = 400, fresh_ttl_sec: float = 90.0) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {}
        self._max_entries = max_entries
        self._fresh_ttl = fresh_ttl_sec

    def get_fresh(self, url: str) -> tuple[int, str, str] | None:
        now = time.monotonic()
        with self._lock:
            ent = self._entries.get(url)
            if ent and (now - ent["stored_at"]) < self._fresh_ttl:
                return ent["status"], ent["final_url"], ent["body"]
        return None

    def get_validators(self, url: str) -> dict[str, str]:
        with self._lock:
            ent = self._entries.get(url)
            if not ent:
                return {}
            hdrs: dict[str, str] = {}
            if ent.get("etag"):
                hdrs["If-None-Match"] = ent["etag"]
            if ent.get("last_modified"):
                hdrs["If-Modified-Since"] = ent["last_modified"]
            return hdrs

    def refresh_timestamp(self, url: str) -> tuple[int, str, str] | None:
        with self._lock:
            ent = self._entries.get(url)
            if not ent:
                return None
            ent["stored_at"] = time.monotonic()
            return ent["status"], ent["final_url"], ent["body"]

    def put(self, url: str, status: int, final_url: str, body: str, etag: str = "", last_modified: str = "") -> None:
        with self._lock:
            if len(self._entries) >= self._max_entries:
                oldest = min(self._entries.items(), key=lambda kv: kv[1]["stored_at"])[0]
                self._entries.pop(oldest, None)
            self._entries[url] = {
                "status": status,
                "final_url": final_url,
                "body": body,
                "etag": etag,
                "last_modified": last_modified,
                "stored_at": time.monotonic(),
            }

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class SourceRegistry:
    """Central registry of all external discovery sources with circuit breaker & health telemetry."""

    def __init__(self, fail_threshold: int = 3, quarantine_seconds: float = 600.0) -> None:
        self._lock = threading.Lock()
        self._descriptors: dict[str, SourceDescriptor] = {}
        self._health: dict[str, SourceHealthState] = {}
        self.fail_threshold = fail_threshold
        self.quarantine_seconds = quarantine_seconds
        self.rate_limiter = DomainRateLimiter(max_per_host=3, min_interval_sec=0.08)
        self.http_cache = ConditionalHTTPCache()

    def register(self, desc: SourceDescriptor) -> None:
        with self._lock:
            self._descriptors[desc.source_id] = desc
            if desc.source_id not in self._health:
                self._health[desc.source_id] = SourceHealthState(
                    source_id=desc.source_id,
                    name=desc.name,
                    category=desc.category,
                    tier=desc.tier,
                    url=desc.url,
                )

    def register_many(self, items: list[SourceDescriptor]) -> None:
        for d in items:
            self.register(d)

    def list_sources(self, category: str = "") -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for sid, d in self._descriptors.items():
                if category and d.category != category:
                    continue
                row = d.to_dict()
                st = self._health.get(sid)
                if st:
                    row.update(
                        {
                            "health_status": st.health_status,
                            "consecutive_failures": st.consecutive_failures,
                            "total_ok": st.total_ok,
                            "total_fail": st.total_fail,
                            "last_latency_ms": st.last_latency_ms,
                            "items_last_run": st.items_last_run,
                            "last_ok_at": st.last_ok_at,
                            "last_error": st.last_error[:160],
                        }
                    )
                out.append(row)
            return out

    def count_by_category(self) -> dict[str, int]:
        with self._lock:
            counts: dict[str, int] = {}
            for d in self._descriptors.values():
                counts[d.category] = counts.get(d.category, 0) + 1
            return counts

    def is_available(self, source_id: str) -> bool:
        now = time.monotonic()
        with self._lock:
            d = self._descriptors.get(source_id)
            if d and not d.enabled:
                return False
            st = self._health.get(source_id)
            if not st:
                return True
            if st.health_status == "quarantined":
                if now >= st.quarantine_until:
                    # Half-open retry probe allowed after cooldown
                    st.health_status = "degraded"
                    return True
                return False
            return True

    def record_success(self, source_id: str, items_count: int, latency_ms: int, http_status: int = 200) -> None:
        now_iso = _utc_iso()
        with self._lock:
            st = self._health.get(source_id)
            if not st:
                return
            st.consecutive_failures = 0
            st.total_ok += 1
            st.health_status = "healthy"
            st.last_http_status = http_status
            st.last_latency_ms = max(0, int(latency_ms))
            st.items_last_run = int(items_count)
            st.last_ok_at = now_iso
            st.last_error = ""
            st.quarantine_until = 0.0
            st.updated_at = now_iso

    def record_failure(self, source_id: str, error_msg: str, latency_ms: int = 0, http_status: int | None = None) -> None:
        now_iso = _utc_iso()
        with self._lock:
            st = self._health.get(source_id)
            if not st:
                return
            st.consecutive_failures += 1
            st.total_fail += 1
            st.last_http_status = http_status
            st.last_latency_ms = max(0, int(latency_ms))
            st.last_error = str(error_msg)[:240]
            st.updated_at = now_iso
            if st.consecutive_failures >= self.fail_threshold:
                st.health_status = "quarantined"
                # Exponential backoff capped at 30 minutes
                mult = min(3, st.consecutive_failures - self.fail_threshold + 1)
                st.quarantine_until = time.monotonic() + (self.quarantine_seconds * mult)
            else:
                st.health_status = "degraded"

    def health_summary(self) -> dict[str, Any]:
        sources = self.list_sources()
        by_status = {"healthy": 0, "degraded": 0, "quarantined": 0, "unknown": 0}
        by_category: dict[str, int] = {}
        by_tier: dict[str, int] = {}
        for s in sources:
            st = s.get("health_status", "unknown")
            by_status[st] = by_status.get(st, 0) + 1
            cat = s["category"]
            by_category[cat] = by_category.get(cat, 0) + 1
            t = s["tier"]
            by_tier[t] = by_tier.get(t, 0) + 1
        return {
            "total_sources": len(sources),
            "by_status": by_status,
            "by_category": by_category,
            "by_tier": by_tier,
            "sources": sources,
        }

    def snapshot_health_rows(self) -> list[dict[str, Any]]:
        with self._lock:
            return [st.to_dict() for st in self._health.values()]

    def reset_circuit(self, source_id: str) -> None:
        with self._lock:
            st = self._health.get(source_id)
            if st:
                st.consecutive_failures = 0
                st.health_status = "unknown"
                st.quarantine_until = 0.0
                st.last_error = ""

    def run_source(self, source_id: str, fn: Callable[[], list[Any]]) -> tuple[list[Any], str]:
        """Execute a source fetcher guarded by the circuit breaker & health tracker."""
        if not self.is_available(source_id):
            return [], f"{source_id}: skipped (quarantined by circuit breaker)"
        t0 = time.perf_counter()
        try:
            items = fn()
            ms = int((time.perf_counter() - t0) * 1000)
            self.record_success(source_id, len(items), ms)
            return items, ""
        except Exception as exc:  # noqa: BLE001
            ms = int((time.perf_counter() - t0) * 1000)
            self.record_failure(source_id, str(exc), ms)
            return [], f"{source_id}: {exc}"


# Global singleton registry shared by all engines
SOURCE_REGISTRY = SourceRegistry()


def fetch_cached_raw(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = REQUEST_TIMEOUT,
    use_cache: bool = True,
) -> tuple[int, str, str]:
    """Rate-limited GET with ETag / Last-Modified conditional caching (304 Not Modified)."""
    if use_cache:
        fresh = SOURCE_REGISTRY.http_cache.get_fresh(url)
        if fresh is not None:
            return fresh

    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,application/xml,application/rss+xml,text/html,*/*;q=0.8",
        "Accept-Encoding": "gzip",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if use_cache:
        req_headers.update(SOURCE_REGISTRY.http_cache.get_validators(url))
    if headers:
        req_headers.update(headers)

    host = SOURCE_REGISTRY.rate_limiter.acquire(url)
    try:
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as resp:
                status = getattr(resp, "status", 200)
                final_url = resp.geturl()
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                charset = resp.headers.get_content_charset() or "utf-8"
                body = raw.decode(charset, errors="replace")
                if use_cache and 200 <= status < 300:
                    SOURCE_REGISTRY.http_cache.put(
                        url,
                        status,
                        final_url,
                        body,
                        etag=resp.headers.get("ETag") or "",
                        last_modified=resp.headers.get("Last-Modified") or "",
                    )
                return status, final_url, body
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and use_cache:
                cached = SOURCE_REGISTRY.http_cache.refresh_timestamp(url)
                if cached is not None:
                    return cached
            return exc.code, exc.geturl() or url, ""
    finally:
        SOURCE_REGISTRY.rate_limiter.release(host)


def fetch_cached_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = REQUEST_TIMEOUT,
    use_cache: bool = True,
) -> Any:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    status, _, body = fetch_cached_raw(url, headers=hdrs, timeout=timeout, use_cache=use_cache)
    if status >= 400 or not body.strip():
        raise RuntimeError(f"HTTP {status} from {url}")
    return json.loads(body)


class IngestionQueue:
    """Bounded background worker queue for non-blocking multi-source discovery runs."""

    def __init__(self, max_workers: int = 3, max_history: int = 100) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="uniapply-ingest")
        self._lock = threading.Lock()
        self._runs: dict[str, dict[str, Any]] = {}
        self._max_history = max_history

    def submit(
        self,
        *,
        kind: str,
        user_id: int,
        worker_fn: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]],
        on_persist: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        run_id = f"run_{secrets.token_hex(8)}"
        now = _utc_iso()
        record: dict[str, Any] = {
            "run_id": run_id,
            "kind": kind,
            "user_id": int(user_id),
            "status": "queued",  # queued | running | completed | failed
            "progress_pct": 0,
            "message": f"Queued {kind} scan...",
            "items_found": 0,
            "new_items": 0,
            "errors_count": 0,
            "result": None,
            "error": "",
            "started_at": now,
            "finished_at": "",
        }
        with self._lock:
            if len(self._runs) >= self._max_history:
                oldest = min(self._runs.items(), key=lambda kv: kv[1]["started_at"])[0]
                self._runs.pop(oldest, None)
            self._runs[run_id] = record

        def _update(patch: dict[str, Any]) -> None:
            with self._lock:
                rec = self._runs.get(run_id)
                if rec:
                    rec.update(patch)

        def _runner() -> None:
            _update({"status": "running", "progress_pct": 10, "message": f"Scanning {kind} sources..."})
            try:
                res = worker_fn(_update)
                _update(
                    {
                        "status": "completed",
                        "progress_pct": 100,
                        "items_found": int(res.get("total", res.get("items_found", 0))),
                        "new_items": int(res.get("new", res.get("new_items", 0))),
                        "errors_count": len(res.get("errors") or []),
                        "message": f"Completed {kind} scan.",
                        "result": res,
                        "finished_at": _utc_iso(),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                _update(
                    {
                        "status": "failed",
                        "progress_pct": 100,
                        "error": str(exc)[:300],
                        "message": f"{kind} scan failed.",
                        "finished_at": _utc_iso(),
                    }
                )
            if on_persist:
                try:
                    snap = self.get_run(run_id)
                    if snap:
                        on_persist(snap)
                except Exception:
                    pass

        self._pool.submit(_runner)
        return dict(record)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._runs.get(run_id)
            return dict(rec) if rec else None

    def list_runs(self, *, user_id: int | None = None, limit: int = 25) -> list[dict[str, Any]]:
        with self._lock:
            rows = list(self._runs.values())
        if user_id is not None:
            rows = [r for r in rows if r.get("user_id") == user_id]
        rows.sort(key=lambda r: r.get("started_at", ""), reverse=True)
        return [
            {k: v for k, v in r.items() if k != "result"}
            for r in rows[:limit]
        ]


INGESTION_QUEUE = IngestionQueue()
