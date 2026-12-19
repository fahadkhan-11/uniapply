"""High-speed dual-engine persistence (pooled Neon PostgreSQL + SQLite) with batched upserts.

Tables managed (100% Postgres + SQLite parity):
- scholarships, professors, jobs, tasks, grants
- source_health, ingestion_runs
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any

from uni_bot.db import DatabaseBackend
from uni_bot.models import ConferenceEvent, JobLead, ProfessorLead, ResearchGrant, Scholarship, TaskLead

_STORE_INIT_LOCK = threading.Lock()
_STORE_INIT_DONE: set[str] = set()

# Short-lived in-memory snapshot cache (invalidated immediately on any write/update/reset)
_SNAPSHOT_LOCK = threading.Lock()
_SNAPSHOT_CACHE: dict[
    str,
    tuple[float, tuple[list[Scholarship], list[ProfessorLead], list[JobLead], list[TaskLead], list[ResearchGrant], list[ConferenceEvent]]],
] = {}
_SNAPSHOT_TTL_SECONDS = 300.0


def _ensure_column(conn: Any, table: str, col: str, ddl_type: str) -> None:
    if conn.is_postgres:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {ddl_type}")
    else:
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_type}")


class UniversityBotStore:
    def __init__(self, db_path: Path, db_url: str = "") -> None:
        self.db_path = db_path
        self.backend = DatabaseBackend(db_path, db_url=db_url)
        self._cache_key = self.backend.db_url if self.backend.is_postgres else str(self.db_path.resolve())
        with _STORE_INIT_LOCK:
            if self.backend.is_postgres:
                if self._cache_key not in _STORE_INIT_DONE:
                    self._init_db()
                    _STORE_INIT_DONE.add(self._cache_key)
            else:
                if self._cache_key not in _STORE_INIT_DONE or not self.db_path.exists():
                    self._init_db()
                    _STORE_INIT_DONE.add(self._cache_key)

    @property
    def backend_label(self) -> str:
        return self.backend.label

    def _connect(self):
        return self.backend.connect()

    def _invalidate_cache(self) -> None:
        with _SNAPSHOT_LOCK:
            _SNAPSHOT_CACHE.pop(self._cache_key, None)

    def _init_db(self) -> None:
        with self._connect() as conn:
            # Fast startup path on Neon when all v2 tables & columns already exist
            if conn.is_postgres:
                chk = conn.execute(
                    "SELECT to_regclass('public.scholarships') AS s, to_regclass('public.professors') AS p, "
                    "to_regclass('public.jobs') AS j, to_regclass('public.tasks') AS t, "
                    "to_regclass('public.grants') AS g, to_regclass('public.conferences') AS c, "
                    "to_regclass('public.source_health') AS sh, to_regclass('public.ingestion_runs') AS ir"
                ).fetchone()
                if chk and all(chk[k] for k in ("s", "p", "j", "t", "g", "c", "sh", "ir")):
                    col_chk = conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'scholarships' AND column_name = 'deadline_at'"
                    ).fetchone()
                    if col_chk:
                        return

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scholarships (
                    fingerprint TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    provider TEXT,
                    country TEXT,
                    region TEXT,
                    fields_json TEXT,
                    degrees_json TEXT,
                    funding_type TEXT,
                    stipend_or_coverage TEXT,
                    deadline_info TEXT,
                    eligibility TEXT,
                    summary TEXT,
                    source_name TEXT,
                    published_at TEXT,
                    trust_score INTEGER,
                    is_live INTEGER,
                    http_status INTEGER,
                    status TEXT DEFAULT 'saved',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    deadline_at TEXT DEFAULT '',
                    funding_level TEXT DEFAULT 'fully_funded',
                    citizenship_notes TEXT DEFAULT 'Open globally',
                    verification_status TEXT DEFAULT 'verified_portal',
                    source_tier TEXT DEFAULT 'curated_portal'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS professors (
                    fingerprint TEXT PRIMARY KEY,
                    openalex_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    institution TEXT,
                    country_code TEXT,
                    country_name TEXT,
                    field_tag TEXT,
                    matched_topic TEXT,
                    works_count INTEGER DEFAULT 0,
                    cited_by_count INTEGER DEFAULT 0,
                    h_index INTEGER DEFAULT 0,
                    orcid TEXT,
                    faculty_search_url TEXT,
                    recent_papers_json TEXT,
                    email_subject TEXT,
                    email_body TEXT,
                    gmail_compose_url TEXT,
                    eml_path TEXT,
                    relevance_score INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'drafted',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    ror_id TEXT DEFAULT '',
                    open_access_count INTEGER DEFAULT 0,
                    coauthor_cluster_json TEXT DEFAULT '[]',
                    email_template TEXT DEFAULT 'phd',
                    followup_day7 TEXT DEFAULT '',
                    followup_day14 TEXT DEFAULT '',
                    citation_verified INTEGER DEFAULT 1
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    fingerprint TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    company TEXT,
                    source_name TEXT,
                    track TEXT,
                    location TEXT,
                    is_remote INTEGER DEFAULT 1,
                    visa_friendly INTEGER DEFAULT 0,
                    salary TEXT,
                    summary TEXT,
                    published_at TEXT,
                    match_score INTEGER DEFAULT 70,
                    status TEXT DEFAULT 'saved',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    discipline TEXT DEFAULT 'general_worldwide',
                    work_mode TEXT DEFAULT 'remote',
                    currency TEXT DEFAULT '',
                    source_tier TEXT DEFAULT 'aggregator'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    fingerprint TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    platform TEXT,
                    category TEXT,
                    payout TEXT,
                    location TEXT,
                    summary TEXT,
                    published_at TEXT,
                    is_verified_platform INTEGER DEFAULT 0,
                    match_score INTEGER DEFAULT 75,
                    status TEXT DEFAULT 'saved',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    discipline TEXT DEFAULT 'general_worldwide',
                    payout_model TEXT DEFAULT 'per_deliverable',
                    trust_note TEXT DEFAULT '',
                    source_tier TEXT DEFAULT 'aggregator'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS grants (
                    fingerprint TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    funder TEXT,
                    country TEXT,
                    region TEXT,
                    fields_json TEXT,
                    grant_type TEXT,
                    amount_info TEXT,
                    deadline_at TEXT,
                    eligibility TEXT,
                    summary TEXT,
                    source_name TEXT,
                    source_tier TEXT DEFAULT 'official_api',
                    published_at TEXT,
                    trust_score INTEGER DEFAULT 90,
                    status TEXT DEFAULT 'saved',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conferences (
                    fingerprint TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    organizer TEXT,
                    event_type TEXT DEFAULT 'conference',
                    format_mode TEXT DEFAULT 'hybrid',
                    city_country TEXT,
                    region TEXT,
                    fields_json TEXT,
                    start_date TEXT DEFAULT '',
                    cfp_deadline TEXT DEFAULT '',
                    funding_or_fee TEXT,
                    summary TEXT,
                    source_name TEXT,
                    source_tier TEXT DEFAULT 'curated_portal',
                    published_at TEXT,
                    trust_score INTEGER DEFAULT 90,
                    status TEXT DEFAULT 'saved',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS source_health (
                    source_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    url TEXT,
                    health_status TEXT DEFAULT 'unknown',
                    consecutive_failures INTEGER DEFAULT 0,
                    total_ok INTEGER DEFAULT 0,
                    total_fail INTEGER DEFAULT 0,
                    last_http_status INTEGER,
                    last_latency_ms INTEGER DEFAULT 0,
                    items_last_run INTEGER DEFAULT 0,
                    last_ok_at TEXT DEFAULT '',
                    last_error TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ingestion_runs (
                    run_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    progress_pct INTEGER DEFAULT 0,
                    items_found INTEGER DEFAULT 0,
                    new_items INTEGER DEFAULT 0,
                    errors_count INTEGER DEFAULT 0,
                    message TEXT DEFAULT '',
                    error TEXT DEFAULT '',
                    started_at TEXT NOT NULL,
                    finished_at TEXT DEFAULT ''
                )
                """
            )

            # Safe forward-compatible column migrations on pre-existing v1 DBs
            for col, ddl in (
                ("deadline_at", "TEXT DEFAULT ''"),
                ("funding_level", "TEXT DEFAULT 'fully_funded'"),
                ("citizenship_notes", "TEXT DEFAULT 'Open globally'"),
                ("verification_status", "TEXT DEFAULT 'verified_portal'"),
                ("source_tier", "TEXT DEFAULT 'curated_portal'"),
            ):
                _ensure_column(conn, "scholarships", col, ddl)
            for col, ddl in (
                ("ror_id", "TEXT DEFAULT ''"),
                ("open_access_count", "INTEGER DEFAULT 0"),
                ("coauthor_cluster_json", "TEXT DEFAULT '[]'"),
                ("email_template", "TEXT DEFAULT 'phd'"),
                ("followup_day7", "TEXT DEFAULT ''"),
                ("followup_day14", "TEXT DEFAULT ''"),
                ("citation_verified", "INTEGER DEFAULT 1"),
            ):
                _ensure_column(conn, "professors", col, ddl)
            for col, ddl in (
                ("discipline", "TEXT DEFAULT 'general_worldwide'"),
                ("work_mode", "TEXT DEFAULT 'remote'"),
                ("currency", "TEXT DEFAULT ''"),
                ("source_tier", "TEXT DEFAULT 'aggregator'"),
            ):
                _ensure_column(conn, "jobs", col, ddl)
            for col, ddl in (
                ("discipline", "TEXT DEFAULT 'general_worldwide'"),
                ("payout_model", "TEXT DEFAULT 'per_deliverable'"),
                ("trust_note", "TEXT DEFAULT ''"),
                ("source_tier", "TEXT DEFAULT 'aggregator'"),
            ):
                _ensure_column(conn, "tasks", col, ddl)

            # Performance indexes across all tables
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sch_rank ON scholarships (trust_score DESC, country ASC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_prof_rank ON professors (relevance_score DESC, h_index DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_rank ON jobs (match_score DESC, published_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_rank ON tasks (match_score DESC, published_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_grants_rank ON grants (trust_score DESC, published_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_conf_rank ON conferences (trust_score DESC, start_date DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_user ON ingestion_runs (user_id, started_at DESC)")

    def upsert_scholarships(self, items: list[Scholarship]) -> tuple[list[Scholarship], int]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        deduped: dict[str, Scholarship] = {}
        for s in items:
            fp = s.fingerprint
            if fp not in deduped or s.trust_score > deduped[fp].trust_score:
                deduped[fp] = s

        if not deduped:
            return [], 0

        new_count = 0
        saved: list[Scholarship] = []
        batch_rows: list[tuple] = []
        with self._connect() as conn:
            existing = {
                r["fingerprint"]: (r["status"] or "saved")
                for r in conn.execute("SELECT fingerprint, status FROM scholarships").fetchall()
            }
            for fp, s in deduped.items():
                if fp not in existing:
                    s.is_new = True
                    new_count += 1
                else:
                    s.is_new = False
                    s.status = existing[fp]
                batch_rows.append(
                    (
                        fp, s.title, s.url, s.provider, s.country, s.region,
                        json.dumps(s.fields), json.dumps(s.degrees), s.funding_type,
                        s.stipend_or_coverage, s.deadline_info, s.eligibility, s.summary,
                        s.source_name, s.published_at, s.trust_score,
                        None if s.is_live is None else (1 if s.is_live else 0),
                        s.http_status, s.status, now, now,
                        s.deadline_at, s.funding_level, s.citizenship_notes,
                        s.verification_status, s.source_tier,
                    )
                )
                saved.append(s)

            conn.executemany(
                """
                INSERT INTO scholarships (
                    fingerprint, title, url, provider, country, region,
                    fields_json, degrees_json, funding_type, stipend_or_coverage,
                    deadline_info, eligibility, summary, source_name, published_at,
                    trust_score, is_live, http_status, status, first_seen, last_seen,
                    deadline_at, funding_level, citizenship_notes, verification_status, source_tier
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    title = excluded.title,
                    fields_json = excluded.fields_json,
                    degrees_json = excluded.degrees_json,
                    stipend_or_coverage = excluded.stipend_or_coverage,
                    deadline_info = excluded.deadline_info,
                    deadline_at = excluded.deadline_at,
                    funding_level = excluded.funding_level,
                    citizenship_notes = excluded.citizenship_notes,
                    verification_status = excluded.verification_status,
                    source_tier = excluded.source_tier,
                    trust_score = excluded.trust_score,
                    is_live = excluded.is_live,
                    http_status = excluded.http_status,
                    last_seen = excluded.last_seen
                """,
                batch_rows,
            )

        self._invalidate_cache()
        saved.sort(key=lambda x: (x.trust_score, x.country), reverse=True)
        return saved, new_count

    def upsert_professors(self, items: list[ProfessorLead]) -> tuple[list[ProfessorLead], int]:
        if not items:
            return [], 0
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        new_count = 0
        saved: list[ProfessorLead] = []
        batch_rows: list[tuple] = []

        with self._connect() as conn:
            existing = {
                r["fingerprint"]: (r["status"] or "drafted")
                for r in conn.execute("SELECT fingerprint, status FROM professors").fetchall()
            }
            for p in items:
                fp = p.fingerprint
                if fp not in existing:
                    new_count += 1
                    existing[fp] = p.status
                else:
                    p.status = existing[fp]
                batch_rows.append(
                    (
                        fp, p.openalex_id, p.name, p.institution, p.country_code,
                        p.country_name, p.field_tag, p.matched_topic, p.works_count,
                        p.cited_by_count, p.h_index, p.orcid, p.faculty_search_url,
                        json.dumps(p.recent_papers), p.email_subject, p.email_body,
                        p.gmail_compose_url, p.eml_path, p.relevance_score, p.status,
                        now, now,
                        p.ror_id, p.open_access_count, json.dumps(p.coauthor_cluster),
                        p.email_template, p.followup_day7, p.followup_day14,
                        1 if p.citation_verified else 0,
                    )
                )
                saved.append(p)

            conn.executemany(
                """
                INSERT INTO professors (
                    fingerprint, openalex_id, name, institution, country_code,
                    country_name, field_tag, matched_topic, works_count,
                    cited_by_count, h_index, orcid, faculty_search_url,
                    recent_papers_json, email_subject, email_body,
                    gmail_compose_url, eml_path, relevance_score, status,
                    first_seen, last_seen,
                    ror_id, open_access_count, coauthor_cluster_json,
                    email_template, followup_day7, followup_day14, citation_verified
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    works_count = excluded.works_count,
                    cited_by_count = excluded.cited_by_count,
                    h_index = excluded.h_index,
                    recent_papers_json = excluded.recent_papers_json,
                    email_subject = excluded.email_subject,
                    email_body = excluded.email_body,
                    gmail_compose_url = excluded.gmail_compose_url,
                    eml_path = excluded.eml_path,
                    relevance_score = excluded.relevance_score,
                    ror_id = excluded.ror_id,
                    open_access_count = excluded.open_access_count,
                    coauthor_cluster_json = excluded.coauthor_cluster_json,
                    email_template = excluded.email_template,
                    followup_day7 = excluded.followup_day7,
                    followup_day14 = excluded.followup_day14,
                    citation_verified = excluded.citation_verified,
                    last_seen = excluded.last_seen
                """,
                batch_rows,
            )

        self._invalidate_cache()
        saved.sort(key=lambda x: (x.relevance_score, x.h_index), reverse=True)
        return saved, new_count

    def upsert_jobs(self, items: list[JobLead]) -> tuple[list[JobLead], int]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        deduped: dict[str, JobLead] = {}
        for j in items:
            fp = j.fingerprint
            if fp not in deduped or j.match_score > deduped[fp].match_score:
                deduped[fp] = j

        if not deduped:
            return [], 0

        new_count = 0
        saved: list[JobLead] = []
        batch_rows: list[tuple] = []
        with self._connect() as conn:
            existing = {
                r["fingerprint"]: (r["status"] or "saved")
                for r in conn.execute("SELECT fingerprint, status FROM jobs").fetchall()
            }
            for fp, j in deduped.items():
                if fp not in existing:
                    j.is_new = True
                    new_count += 1
                else:
                    j.is_new = False
                    j.status = existing[fp]
                batch_rows.append(
                    (
                        fp, j.title, j.url, j.company, j.source_name, j.track,
                        j.location, 1 if j.is_remote else 0, 1 if j.visa_friendly else 0,
                        j.salary, j.summary, j.published_at, j.match_score,
                        j.status, now, now,
                        j.discipline, j.work_mode, j.currency, j.source_tier,
                    )
                )
                saved.append(j)

            conn.executemany(
                """
                INSERT INTO jobs (
                    fingerprint, title, url, company, source_name, track,
                    location, is_remote, visa_friendly, salary, summary,
                    published_at, match_score, status, first_seen, last_seen,
                    discipline, work_mode, currency, source_tier
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    title = excluded.title,
                    salary = excluded.salary,
                    currency = excluded.currency,
                    discipline = excluded.discipline,
                    work_mode = excluded.work_mode,
                    source_tier = excluded.source_tier,
                    match_score = excluded.match_score,
                    last_seen = excluded.last_seen
                """,
                batch_rows,
            )

        self._invalidate_cache()
        saved.sort(key=lambda x: (x.match_score, x.published_at), reverse=True)
        return saved, new_count

    def _rows_to_jobs(self, rows: list) -> list[JobLead]:
        out: list[JobLead] = []
        for r in rows:
            d = dict(r)
            out.append(
                JobLead(
                    title=d["title"],
                    url=d["url"],
                    company=d.get("company") or "",
                    source_name=d.get("source_name") or "",
                    track=d.get("track") or "general",
                    location=d.get("location") or "Remote",
                    is_remote=bool(d.get("is_remote")),
                    visa_friendly=bool(d.get("visa_friendly")),
                    salary=d.get("salary") or "Not listed",
                    summary=d.get("summary") or "",
                    published_at=d.get("published_at") or "",
                    match_score=int(d.get("match_score") or 70),
                    status=d.get("status") or "saved",
                    is_new=(d.get("first_seen") == d.get("last_seen")),
                    discipline=d.get("discipline") or "general_worldwide",
                    work_mode=d.get("work_mode") or ("remote" if d.get("is_remote") else "on_site"),
                    currency=d.get("currency") or "",
                    source_tier=d.get("source_tier") or "aggregator",
                )
            )
        return out

    def load_jobs(self) -> list[JobLead]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY match_score DESC, published_at DESC LIMIT 360").fetchall()
        return self._rows_to_jobs(rows)

    def upsert_tasks(self, items: list[TaskLead]) -> tuple[list[TaskLead], int]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        deduped: dict[str, TaskLead] = {}
        for t in items:
            fp = t.fingerprint
            if fp not in deduped or t.match_score > deduped[fp].match_score:
                deduped[fp] = t

        if not deduped:
            return [], 0

        new_count = 0
        saved: list[TaskLead] = []
        batch_rows: list[tuple] = []
        with self._connect() as conn:
            existing = {
                r["fingerprint"]: (r["status"] or "saved")
                for r in conn.execute("SELECT fingerprint, status FROM tasks").fetchall()
            }
            for fp, t in deduped.items():
                if fp not in existing:
                    t.is_new = True
                    new_count += 1
                else:
                    t.is_new = False
                    t.status = existing[fp]
                batch_rows.append(
                    (
                        fp, t.title, t.url, t.platform, t.category, t.payout,
                        t.location, t.summary, t.published_at,
                        1 if t.is_verified_platform else 0, t.match_score,
                        t.status, now, now,
                        t.discipline, t.payout_model, t.trust_note, t.source_tier,
                    )
                )
                saved.append(t)

            conn.executemany(
                """
                INSERT INTO tasks (
                    fingerprint, title, url, platform, category, payout,
                    location, summary, published_at, is_verified_platform,
                    match_score, status, first_seen, last_seen,
                    discipline, payout_model, trust_note, source_tier
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    title = excluded.title,
                    payout = excluded.payout,
                    discipline = excluded.discipline,
                    payout_model = excluded.payout_model,
                    trust_note = excluded.trust_note,
                    source_tier = excluded.source_tier,
                    match_score = excluded.match_score,
                    last_seen = excluded.last_seen
                """,
                batch_rows,
            )

        self._invalidate_cache()
        saved.sort(key=lambda x: (x.match_score, x.published_at), reverse=True)
        return saved, new_count

    def _rows_to_tasks(self, rows: list) -> list[TaskLead]:
        out: list[TaskLead] = []
        for r in rows:
            d = dict(r)
            out.append(
                TaskLead(
                    title=d["title"],
                    url=d["url"],
                    platform=d.get("platform") or "",
                    category=d.get("category") or "freelance_gig",
                    payout=d.get("payout") or "Per-task",
                    location=d.get("location") or "Worldwide / Remote",
                    summary=d.get("summary") or "",
                    published_at=d.get("published_at") or "",
                    is_verified_platform=bool(d.get("is_verified_platform")),
                    match_score=int(d.get("match_score") or 75),
                    status=d.get("status") or "saved",
                    is_new=(d.get("first_seen") == d.get("last_seen")),
                    discipline=d.get("discipline") or "general_worldwide",
                    payout_model=d.get("payout_model") or "per_deliverable",
                    trust_note=d.get("trust_note") or "",
                    source_tier=d.get("source_tier") or "aggregator",
                )
            )
        return out

    def load_tasks(self) -> list[TaskLead]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tasks ORDER BY match_score DESC, published_at DESC LIMIT 360").fetchall()
        return self._rows_to_tasks(rows)

    def upsert_grants(self, items: list[ResearchGrant]) -> tuple[list[ResearchGrant], int]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        deduped: dict[str, ResearchGrant] = {}
        for g in items:
            fp = g.fingerprint
            if fp not in deduped or g.trust_score > deduped[fp].trust_score:
                deduped[fp] = g

        if not deduped:
            return [], 0

        new_count = 0
        saved: list[ResearchGrant] = []
        batch_rows: list[tuple] = []
        with self._connect() as conn:
            existing = {
                r["fingerprint"]: (r["status"] or "saved")
                for r in conn.execute("SELECT fingerprint, status FROM grants").fetchall()
            }
            for fp, g in deduped.items():
                if fp not in existing:
                    g.is_new = True
                    new_count += 1
                else:
                    g.is_new = False
                    g.status = existing[fp]
                batch_rows.append(
                    (
                        fp, g.title, g.url, g.funder, g.country, g.region,
                        json.dumps(g.fields), g.grant_type, g.amount_info,
                        g.deadline_at, g.eligibility, g.summary, g.source_name,
                        g.source_tier, g.published_at, g.trust_score, g.status,
                        now, now,
                    )
                )
                saved.append(g)

            conn.executemany(
                """
                INSERT INTO grants (
                    fingerprint, title, url, funder, country, region,
                    fields_json, grant_type, amount_info, deadline_at,
                    eligibility, summary, source_name, source_tier,
                    published_at, trust_score, status, first_seen, last_seen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    title = excluded.title,
                    amount_info = excluded.amount_info,
                    deadline_at = excluded.deadline_at,
                    trust_score = excluded.trust_score,
                    last_seen = excluded.last_seen
                """,
                batch_rows,
            )

        self._invalidate_cache()
        saved.sort(key=lambda x: (x.trust_score, x.published_at), reverse=True)
        return saved, new_count

    def _rows_to_grants(self, rows: list) -> list[ResearchGrant]:
        out: list[ResearchGrant] = []
        for r in rows:
            d = dict(r)
            out.append(
                ResearchGrant(
                    title=d["title"],
                    url=d["url"],
                    funder=d.get("funder") or "",
                    country=d.get("country") or "Global",
                    region=d.get("region") or "Global",
                    fields=json.loads(d.get("fields_json") or "[]"),
                    grant_type=d.get("grant_type") or "Research Grant",
                    amount_info=d.get("amount_info") or "",
                    deadline_at=d.get("deadline_at") or "",
                    eligibility=d.get("eligibility") or "",
                    summary=d.get("summary") or "",
                    source_name=d.get("source_name") or "",
                    source_tier=d.get("source_tier") or "official_api",
                    published_at=d.get("published_at") or "",
                    trust_score=int(d.get("trust_score") or 90),
                    status=d.get("status") or "saved",
                    is_new=(d.get("first_seen") == d.get("last_seen")),
                )
            )
        return out

    def load_grants(self) -> list[ResearchGrant]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM grants ORDER BY trust_score DESC, published_at DESC LIMIT 200").fetchall()
        return self._rows_to_grants(rows)

    def upsert_conferences(self, items: list[ConferenceEvent]) -> tuple[list[ConferenceEvent], int]:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        deduped: dict[str, ConferenceEvent] = {}
        for ev in items:
            fp = ev.fingerprint
            if fp not in deduped or ev.trust_score > deduped[fp].trust_score:
                deduped[fp] = ev

        if not deduped:
            return [], 0

        new_count = 0
        saved: list[ConferenceEvent] = []
        batch_rows: list[tuple] = []
        with self._connect() as conn:
            existing = {
                r["fingerprint"]: (r["status"] or "saved")
                for r in conn.execute("SELECT fingerprint, status FROM conferences").fetchall()
            }
            for fp, ev in deduped.items():
                if fp not in existing:
                    ev.is_new = True
                    new_count += 1
                else:
                    ev.is_new = False
                    ev.status = existing[fp]
                batch_rows.append(
                    (
                        fp, ev.title, ev.url, ev.organizer, ev.event_type, ev.format_mode,
                        ev.city_country, ev.region, json.dumps(ev.fields), ev.start_date,
                        ev.cfp_deadline, ev.funding_or_fee, ev.summary, ev.source_name,
                        ev.source_tier, ev.published_at, ev.trust_score, ev.status, now, now,
                    )
                )
                saved.append(ev)

            conn.executemany(
                """
                INSERT INTO conferences (
                    fingerprint, title, url, organizer, event_type, format_mode,
                    city_country, region, fields_json, start_date, cfp_deadline,
                    funding_or_fee, summary, source_name, source_tier, published_at,
                    trust_score, status, first_seen, last_seen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    title = excluded.title,
                    start_date = excluded.start_date,
                    cfp_deadline = excluded.cfp_deadline,
                    funding_or_fee = excluded.funding_or_fee,
                    trust_score = excluded.trust_score,
                    last_seen = excluded.last_seen
                """,
                batch_rows,
            )

        self._invalidate_cache()
        saved.sort(key=lambda x: (x.trust_score, x.start_date or x.published_at), reverse=True)
        return saved, new_count

    def _rows_to_conferences(self, rows: list) -> list[ConferenceEvent]:
        out: list[ConferenceEvent] = []
        for r in rows:
            d = dict(r)
            out.append(
                ConferenceEvent(
                    title=d["title"],
                    url=d["url"],
                    organizer=d.get("organizer") or "",
                    event_type=d.get("event_type") or "conference",
                    format_mode=d.get("format_mode") or "hybrid",
                    city_country=d.get("city_country") or "Global",
                    region=d.get("region") or "Global",
                    fields=json.loads(d.get("fields_json") or "[]"),
                    start_date=d.get("start_date") or "",
                    cfp_deadline=d.get("cfp_deadline") or "",
                    funding_or_fee=d.get("funding_or_fee") or "",
                    summary=d.get("summary") or "",
                    source_name=d.get("source_name") or "",
                    source_tier=d.get("source_tier") or "curated_portal",
                    published_at=d.get("published_at") or "",
                    trust_score=int(d.get("trust_score") or 90),
                    status=d.get("status") or "saved",
                    is_new=(d.get("first_seen") == d.get("last_seen")),
                )
            )
        return out

    def load_conferences(self) -> list[ConferenceEvent]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM conferences ORDER BY trust_score DESC, start_date DESC LIMIT 220").fetchall()
        return self._rows_to_conferences(rows)

    def upsert_source_health(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        batch = [
            (
                r["source_id"], r["name"], r["category"], r["tier"], r.get("url", ""),
                r.get("health_status", "unknown"), int(r.get("consecutive_failures", 0)),
                int(r.get("total_ok", 0)), int(r.get("total_fail", 0)),
                r.get("last_http_status"), int(r.get("last_latency_ms", 0)),
                int(r.get("items_last_run", 0)), r.get("last_ok_at", ""),
                (r.get("last_error") or "")[:240], r.get("updated_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
            for r in rows
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO source_health (
                    source_id, name, category, tier, url, health_status,
                    consecutive_failures, total_ok, total_fail, last_http_status,
                    last_latency_ms, items_last_run, last_ok_at, last_error, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    health_status = excluded.health_status,
                    consecutive_failures = excluded.consecutive_failures,
                    total_ok = excluded.total_ok,
                    total_fail = excluded.total_fail,
                    last_http_status = excluded.last_http_status,
                    last_latency_ms = excluded.last_latency_ms,
                    items_last_run = excluded.items_last_run,
                    last_ok_at = excluded.last_ok_at,
                    last_error = excluded.last_error,
                    updated_at = excluded.updated_at
                """,
                batch,
            )

    def load_source_health(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM source_health ORDER BY category ASC, name ASC").fetchall()
        return [dict(r) for r in rows]

    def save_ingestion_run(self, run: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ingestion_runs (
                    run_id, kind, user_id, status, progress_pct, items_found,
                    new_items, errors_count, message, error, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    progress_pct = excluded.progress_pct,
                    items_found = excluded.items_found,
                    new_items = excluded.new_items,
                    errors_count = excluded.errors_count,
                    message = excluded.message,
                    error = excluded.error,
                    finished_at = excluded.finished_at
                """,
                (
                    run["run_id"], run["kind"], int(run["user_id"]), run["status"],
                    int(run.get("progress_pct", 0)), int(run.get("items_found", 0)),
                    int(run.get("new_items", 0)), int(run.get("errors_count", 0)),
                    (run.get("message") or "")[:300], (run.get("error") or "")[:300],
                    run["started_at"], run.get("finished_at") or "",
                ),
            )

    def load_ingestion_runs(self, *, user_id: int | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if user_id is not None:
                rows = conn.execute(
                    "SELECT * FROM ingestion_runs WHERE user_id = ? ORDER BY started_at DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ingestion_runs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def update_status(self, kind: str, query_text: str, new_status: str) -> int:
        if kind == "scholarship":
            table, col = "scholarships", "title"
        elif kind == "job":
            table, col = "jobs", "title"
        elif kind == "task":
            table, col = "tasks", "title"
        elif kind == "grant":
            table, col = "grants", "title"
        elif kind == "conference":
            table, col = "conferences", "title"
        else:
            table, col = "professors", "name"
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE {table} SET status = ? WHERE lower({col}) LIKE ? OR fingerprint = ?",
                (new_status, f"%{query_text.lower()}%", query_text),
            )
            updated = cur.rowcount
        if updated:
            self._invalidate_cache()
        return updated

    def _rows_to_scholarships(self, rows: list) -> list[Scholarship]:
        out: list[Scholarship] = []
        for r in rows:
            d = dict(r)
            out.append(
                Scholarship(
                    title=d["title"],
                    url=d["url"],
                    provider=d.get("provider") or "",
                    country=d.get("country") or "",
                    region=d.get("region") or "",
                    fields=json.loads(d.get("fields_json") or "[]"),
                    degrees=json.loads(d.get("degrees_json") or "[]"),
                    funding_type=d.get("funding_type") or "Scholarship",
                    stipend_or_coverage=d.get("stipend_or_coverage") or "",
                    deadline_info=d.get("deadline_info") or "",
                    eligibility=d.get("eligibility") or "",
                    summary=d.get("summary") or "",
                    source_name=d.get("source_name") or "",
                    published_at=d.get("published_at") or "",
                    trust_score=int(d.get("trust_score") or 80),
                    is_live=None if d.get("is_live") is None else bool(d.get("is_live")),
                    http_status=d.get("http_status"),
                    status=d.get("status") or "saved",
                    is_new=(d.get("first_seen") == d.get("last_seen")),
                    deadline_at=d.get("deadline_at") or "",
                    funding_level=d.get("funding_level") or "fully_funded",
                    citizenship_notes=d.get("citizenship_notes") or "Open globally",
                    verification_status=d.get("verification_status") or "verified_portal",
                    source_tier=d.get("source_tier") or "curated_portal",
                )
            )
        return out

    def _rows_to_professors(self, rows: list) -> list[ProfessorLead]:
        out: list[ProfessorLead] = []
        for r in rows:
            d = dict(r)
            out.append(
                ProfessorLead(
                    openalex_id=d["openalex_id"],
                    name=d["name"],
                    institution=d.get("institution") or "",
                    country_code=d.get("country_code") or "",
                    country_name=d.get("country_name") or "",
                    field_tag=d.get("field_tag") or "engineering",
                    matched_topic=d.get("matched_topic") or "",
                    works_count=int(d.get("works_count") or 0),
                    cited_by_count=int(d.get("cited_by_count") or 0),
                    h_index=int(d.get("h_index") or 0),
                    orcid=d.get("orcid") or "",
                    faculty_search_url=d.get("faculty_search_url") or "",
                    recent_papers=json.loads(d.get("recent_papers_json") or "[]"),
                    email_subject=d.get("email_subject") or "",
                    email_body=d.get("email_body") or "",
                    gmail_compose_url=d.get("gmail_compose_url") or "",
                    eml_path=d.get("eml_path") or "",
                    relevance_score=int(d.get("relevance_score") or 0),
                    status=d.get("status") or "drafted",
                    ror_id=d.get("ror_id") or "",
                    open_access_count=int(d.get("open_access_count") or 0),
                    coauthor_cluster=json.loads(d.get("coauthor_cluster_json") or "[]"),
                    email_template=d.get("email_template") or "phd",
                    followup_day7=d.get("followup_day7") or "",
                    followup_day14=d.get("followup_day14") or "",
                    citation_verified=bool(d.get("citation_verified", 1)),
                )
            )
        return out

    def load_all(self) -> tuple[list[Scholarship], list[ProfessorLead]]:
        with self._connect() as conn:
            s_rows = conn.execute("SELECT * FROM scholarships ORDER BY trust_score DESC, country ASC").fetchall()
            p_rows = conn.execute("SELECT * FROM professors ORDER BY relevance_score DESC, h_index DESC").fetchall()
        return self._rows_to_scholarships(s_rows), self._rows_to_professors(p_rows)

    def load_full_workspace(
        self,
    ) -> tuple[list[Scholarship], list[ProfessorLead], list[JobLead], list[TaskLead], list[ResearchGrant], list[ConferenceEvent]]:
        """Load all 6 workspace catalogs in 1 pipelined round-trip with invalidation-backed cache."""
        now = time.monotonic()
        with _SNAPSHOT_LOCK:
            cached = _SNAPSHOT_CACHE.get(self._cache_key)
            if cached and (now - cached[0]) < _SNAPSHOT_TTL_SECONDS:
                return cached[1]

        with self._connect() as conn:
            if conn.is_postgres:
                with conn._conn.pipeline():
                    c_s = conn.execute("SELECT * FROM scholarships ORDER BY trust_score DESC, country ASC")
                    c_p = conn.execute("SELECT * FROM professors ORDER BY relevance_score DESC, h_index DESC")
                    c_j = conn.execute("SELECT * FROM jobs ORDER BY match_score DESC, published_at DESC LIMIT 360")
                    c_t = conn.execute("SELECT * FROM tasks ORDER BY match_score DESC, published_at DESC LIMIT 360")
                    c_g = conn.execute("SELECT * FROM grants ORDER BY trust_score DESC, published_at DESC LIMIT 200")
                    c_c = conn.execute("SELECT * FROM conferences ORDER BY trust_score DESC, start_date DESC LIMIT 220")
                    s_rows, p_rows, j_rows, t_rows, g_rows, c_rows = (
                        c_s.fetchall(), c_p.fetchall(), c_j.fetchall(), c_t.fetchall(), c_g.fetchall(), c_c.fetchall()
                    )
            else:
                s_rows = conn.execute("SELECT * FROM scholarships ORDER BY trust_score DESC, country ASC").fetchall()
                p_rows = conn.execute("SELECT * FROM professors ORDER BY relevance_score DESC, h_index DESC").fetchall()
                j_rows = conn.execute("SELECT * FROM jobs ORDER BY match_score DESC, published_at DESC LIMIT 360").fetchall()
                t_rows = conn.execute("SELECT * FROM tasks ORDER BY match_score DESC, published_at DESC LIMIT 360").fetchall()
                g_rows = conn.execute("SELECT * FROM grants ORDER BY trust_score DESC, published_at DESC LIMIT 200").fetchall()
                c_rows = conn.execute("SELECT * FROM conferences ORDER BY trust_score DESC, start_date DESC LIMIT 220").fetchall()

        bundle = (
            self._rows_to_scholarships(s_rows),
            self._rows_to_professors(p_rows),
            self._rows_to_jobs(j_rows),
            self._rows_to_tasks(t_rows),
            self._rows_to_grants(g_rows),
            self._rows_to_conferences(c_rows),
        )
        with _SNAPSHOT_LOCK:
            _SNAPSHOT_CACHE[self._cache_key] = (now, bundle)
        return bundle

    def load_workspace_snapshot(self) -> tuple[list[Scholarship], list[ProfessorLead], list[JobLead], list[TaskLead]]:
        """Backward-compatible 4-tuple wrapper around load_full_workspace()."""
        s, p, j, t, _, _ = self.load_full_workspace()
        return s, p, j, t

    def reset(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM scholarships")
            conn.execute("DELETE FROM professors")
            conn.execute("DELETE FROM jobs")
            conn.execute("DELETE FROM tasks")
            conn.execute("DELETE FROM grants")
            conn.execute("DELETE FROM conferences")
        self._invalidate_cache()
