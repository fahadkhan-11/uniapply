"""Unified Database Layer supporting Neon PostgreSQL (pooled psycopg3 + SSL) and local SQLite.

Performance & security guarantees:
- Thread-safe persistent connection pool for Neon PostgreSQL (eliminates per-request TLS handshakes)
- Automatic reconnect on stale/idle-closed Neon connections
- Batched `executemany()` using psycopg3 pipelining (1 round-trip for hundreds of upserts)
- Loads environment variables from `.env` automatically (without overriding existing env vars)
- Enforces SSL (`sslmode=require`) and masks all credentials in logs & diagnostics
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import queue
import sqlite3
import threading
import time
from typing import Any, Iterator, Sequence
import urllib.parse

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - optional when running SQLite-only
    psycopg = None
    dict_row = None

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = BASE_DIR / ".env"

_POOL_LOCK = threading.Lock()
_PG_POOLS: dict[str, "SimplePGPool"] = {}


class DBIntegrityError(Exception):
    """Engine-independent unique/foreign-key constraint violation."""


def load_dotenv(env_path: Path | None = None) -> dict[str, str]:
    """Load KEY=VALUE pairs from `.env` into os.environ (never overwriting existing env vars)."""
    path = env_path or DEFAULT_ENV_PATH
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            loaded[key] = val
            if key not in os.environ or not os.environ[key].strip():
                os.environ[key] = val
    return loaded


def get_configured_database_url(env_path: Path | None = None) -> str:
    """Return configured PostgreSQL/Neon DATABASE_URL if present, else empty string."""
    load_dotenv(env_path)
    for var in ("DATABASE_URL", "NEON_DATABASE_URL", "POSTGRES_URL"):
        val = (os.environ.get(var) or "").strip()
        if val.startswith(("postgresql://", "postgres://")):
            return val
    return ""


def normalize_postgres_url(url: str) -> str:
    """Normalize `postgres://` -> `postgresql://` and ensure `sslmode=require` for Neon/cloud hosts."""
    clean = (url or "").strip()
    if clean.startswith("postgres://"):
        clean = "postgresql://" + clean[len("postgres://") :]
    parsed = urllib.parse.urlsplit(clean)
    query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    host = (parsed.hostname or "").lower()
    if "sslmode" not in query and host not in ("localhost", "127.0.0.1", "::1"):
        query["sslmode"] = "require"
    new_query = urllib.parse.urlencode(query)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment))


def mask_database_url(url: str) -> str:
    """Return safe display string without username/password (e.g. `ep-xyz.neon.tech/neondb`)."""
    if not url:
        return "Local SQLite"
    try:
        p = urllib.parse.urlsplit(url)
        host = p.hostname or "postgres"
        db = (p.path or "/").lstrip("/") or "postgres"
        return f"{host}/{db}"
    except Exception:
        return "PostgreSQL"


def _translate_qmarks_to_pg(sql: str) -> str:
    """Safely replace SQL `?` parameter placeholders with `%s`, ignoring single-quoted literals."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        elif ch == "%" and not in_single:
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class SimplePGPool:
    """Lightweight thread-safe persistent connection pool for Neon PostgreSQL (zero extra deps)."""

    def __init__(self, db_url: str, max_size: int = 8, max_idle_seconds: float = 240.0) -> None:
        self.db_url = db_url
        self.max_size = max_size
        self.max_idle_seconds = max_idle_seconds
        self._idle: queue.LifoQueue[tuple[Any, float]] = queue.LifoQueue(maxsize=max_size)

    def _open_new(self) -> Any:
        return psycopg.connect(
            self.db_url,
            row_factory=dict_row,
            connect_timeout=10,
            prepare_threshold=None,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )

    def acquire(self) -> Any:
        now = time.monotonic()
        while True:
            try:
                conn, last_used = self._idle.get_nowait()
            except queue.Empty:
                return self._open_new()
            # Discard closed, broken, or long-idle connections (Neon auto-suspends idle sockets)
            if conn.closed or conn.broken or (now - last_used) > self.max_idle_seconds:
                try:
                    conn.close()
                except Exception:
                    pass
                continue
            return conn

    def release(self, conn: Any, *, broken: bool = False) -> None:
        if broken or conn.closed or conn.broken:
            try:
                conn.close()
            except Exception:
                pass
            return
        try:
            self._idle.put_nowait((conn, time.monotonic()))
        except queue.Full:
            try:
                conn.close()
            except Exception:
                pass

    def warm_up(self) -> None:
        conn = self.acquire()
        self.release(conn)


def _get_pg_pool(db_url: str) -> SimplePGPool:
    with _POOL_LOCK:
        pool = _PG_POOLS.get(db_url)
        if pool is None:
            pool = SimplePGPool(db_url)
            _PG_POOLS[db_url] = pool
        return pool


class DBConnection:
    """Thin unified wrapper around a SQLite or PostgreSQL connection."""

    def __init__(self, raw_conn: Any, is_postgres: bool) -> None:
        self._conn = raw_conn
        self.is_postgres = is_postgres

    def execute(self, sql: str, params: tuple | list = ()) -> Any:
        try:
            if self.is_postgres:
                pg_sql = _translate_qmarks_to_pg(sql)
                return self._conn.execute(pg_sql, params or None)
            return self._conn.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            raise DBIntegrityError(str(exc)) from exc
        except Exception as exc:
            if psycopg is not None and isinstance(exc, psycopg.IntegrityError):
                raise DBIntegrityError(str(exc)) from exc
            raise

    def executemany(self, sql: str, seq_of_params: Sequence[tuple | list]) -> None:
        """Batch-execute a statement (uses fast psycopg3 pipelining on PostgreSQL!)."""
        if not seq_of_params:
            return
        try:
            if self.is_postgres:
                pg_sql = _translate_qmarks_to_pg(sql)
                with self._conn.cursor() as cur:
                    cur.executemany(pg_sql, seq_of_params)
            else:
                self._conn.executemany(sql, seq_of_params)
        except sqlite3.IntegrityError as exc:
            raise DBIntegrityError(str(exc)) from exc
        except Exception as exc:
            if psycopg is not None and isinstance(exc, psycopg.IntegrityError):
                raise DBIntegrityError(str(exc)) from exc
            raise


class DatabaseBackend:
    """Manages connections to either pooled Neon PostgreSQL (when `db_url` is set) or SQLite."""

    def __init__(self, db_path: Path, db_url: str = "") -> None:
        self.db_path = db_path
        self.db_url = normalize_postgres_url(db_url) if db_url else ""
        self.is_postgres = bool(self.db_url)
        if self.is_postgres:
            if psycopg is None:
                raise RuntimeError(
                    "Neon PostgreSQL DATABASE_URL is configured, but 'psycopg' is not installed. "
                    "Install it with: pip install \"psycopg[binary]\""
                )
            self._pool = _get_pg_pool(self.db_url)
        else:
            self._pool = None
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def label(self) -> str:
        if self.is_postgres:
            host = mask_database_url(self.db_url)
            tag = "Neon PostgreSQL (SSL Pooled)" if "neon.tech" in host.lower() else "PostgreSQL (SSL Pooled)"
            return f"{tag} — {host}"
        return f"Local SQLite — {self.db_path.name}"

    @contextmanager
    def connect(self) -> Iterator[DBConnection]:
        if self.is_postgres:
            assert self._pool is not None
            raw = self._pool.acquire()
            # Quick check if server closed idle pooled socket; reconnect seamlessly once
            try:
                tx = raw.transaction()
                tx.__enter__()
            except Exception:
                self._pool.release(raw, broken=True)
                raw = self._pool._open_new()
                tx = raw.transaction()
                tx.__enter__()

            broken = False
            try:
                yield DBConnection(raw, is_postgres=True)
            except BaseException as exc:
                if psycopg is not None and isinstance(exc, psycopg.OperationalError):
                    broken = True
                tx.__exit__(type(exc), exc, exc.__traceback__)
                raise
            else:
                tx.__exit__(None, None, None)
            finally:
                self._pool.release(raw, broken=broken)
        else:
            raw = sqlite3.connect(self.db_path)
            raw.row_factory = sqlite3.Row
            try:
                with raw:
                    yield DBConnection(raw, is_postgres=False)
            finally:
                raw.close()


def test_postgres_connection(db_url: str) -> dict[str, Any]:
    """Verify live Neon PostgreSQL connectivity, SSL status, and server version."""
    if psycopg is None:
        return {"ok": False, "error": "psycopg is not installed. Run: pip install \"psycopg[binary]\""}
    norm_url = normalize_postgres_url(db_url)
    try:
        with psycopg.connect(norm_url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None) as conn:
            row = conn.execute("SELECT current_database() AS db, current_user AS usr, version() AS ver").fetchone()
            return {
                "ok": True,
                "host": mask_database_url(norm_url),
                "database": row["db"],
                "user": row["usr"],
                "version": (row["ver"] or "").split(",")[0],
                "ssl": "sslmode=require" in norm_url or "sslmode=verify" in norm_url,
            }
    except Exception as exc:
        return {"ok": False, "host": mask_database_url(norm_url), "error": str(exc)}
