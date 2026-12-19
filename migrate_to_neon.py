#!/usr/bin/env python3
"""Connect, verify, initialize, and migrate UNIAPPLY° data to Neon PostgreSQL.

Usage:
  1. Put your Neon connection string in `.env`:
       DATABASE_URL=postgresql://neondb_owner:...@ep-...neon.tech/neondb?sslmode=require
     OR pass it via --url "postgresql://..." (with --save-env to write `.env` securely)
  2. Run:
       python migrate_to_neon.py
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from uni_bot.auth import AuthStore
from uni_bot.db import (
    DatabaseBackend,
    get_configured_database_url,
    mask_database_url,
    normalize_postgres_url,
    test_postgres_connection,
)
from uni_bot.storage import UniversityBotStore

SQLITE_DB = BASE_DIR / "data" / "university_bot.db"
ENV_PATH = BASE_DIR / ".env"


def _write_env_database_url(db_url: str) -> None:
    norm = normalize_postgres_url(db_url)
    lines: list[str] = []
    replaced = False
    if ENV_PATH.is_file():
        for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if raw.strip().startswith("DATABASE_URL="):
                lines.append(f"DATABASE_URL={norm}")
                replaced = True
            else:
                lines.append(raw)
    if not replaced:
        lines.append(f"DATABASE_URL={norm}")
    ENV_PATH.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def migrate_sqlite_to_neon(db_url: str, sqlite_path: Path = SQLITE_DB) -> tuple[dict[str, int], str]:
    """Initialize Neon schema and copy all existing local SQLite rows safely (idempotent)."""
    # Initialize all 7 tables on Neon first (defer admin bootstrap until after copying existing users)
    auth_store = AuthStore(sqlite_path, db_url=db_url, bootstrap_admin=False)
    UniversityBotStore(sqlite_path, db_url=db_url)

    counts: dict[str, int] = {
        "users": 0,
        "activity_logs": 0,
        "scholarships": 0,
        "professors": 0,
        "jobs": 0,
        "tasks": 0,
        "grants": 0,
        "conferences": 0,
        "source_health": 0,
        "ingestion_runs": 0,
    }
    if not sqlite_path.is_file():
        pw = auth_store._ensure_default_admin()
        return counts, pw

    pg = DatabaseBackend(sqlite_path, db_url=db_url)
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    try:
        tables_present = {
            r["name"] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        with pg.connect() as dst:
            if "users" in tables_present:
                rows = src.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
                for r in rows:
                    cur = dst.execute(
                        """
                        INSERT INTO users (
                            id, full_name, email, password_hash, role, is_active,
                            profile_json, cv_filename, cv_path, cv_sha256, cv_analysis_json,
                            created_at, last_active_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (email) DO NOTHING
                        """,
                        (
                            r["id"], r["full_name"], r["email"], r["password_hash"], r["role"],
                            r["is_active"], r["profile_json"], r["cv_filename"], r["cv_path"],
                            r["cv_sha256"], r["cv_analysis_json"], r["created_at"], r["last_active_at"],
                        ),
                    )
                    counts["users"] += max(0, cur.rowcount or 0)
                dst.execute(
                    "SELECT setval(pg_get_serial_sequence('users', 'id'), COALESCE((SELECT MAX(id) FROM users), 1), true)"
                )

            if "activity_logs" in tables_present:
                rows = src.execute("SELECT * FROM activity_logs ORDER BY id ASC").fetchall()
                for r in rows:
                    cur = dst.execute(
                        """
                        INSERT INTO activity_logs (
                            id, user_id, user_email, action, detail, is_violation, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (id) DO NOTHING
                        """,
                        (
                            r["id"], r["user_id"], r["user_email"], r["action"],
                            r["detail"], r["is_violation"], r["created_at"],
                        ),
                    )
                    counts["activity_logs"] += max(0, cur.rowcount or 0)
                dst.execute(
                    "SELECT setval(pg_get_serial_sequence('activity_logs', 'id'), COALESCE((SELECT MAX(id) FROM activity_logs), 1), true)"
                )

            if "scholarships" in tables_present:
                rows = src.execute("SELECT * FROM scholarships").fetchall()
                for r in rows:
                    d = dict(r)
                    cur = dst.execute(
                        """
                        INSERT INTO scholarships (
                            fingerprint, title, url, provider, country, region,
                            fields_json, degrees_json, funding_type, stipend_or_coverage,
                            deadline_info, eligibility, summary, source_name, published_at,
                            trust_score, is_live, http_status, status, first_seen, last_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (fingerprint) DO NOTHING
                        """,
                        (
                            d["fingerprint"], d["title"], d["url"], d.get("provider"), d.get("country"),
                            d.get("region"), d.get("fields_json"), d.get("degrees_json"), d.get("funding_type"),
                            d.get("stipend_or_coverage"), d.get("deadline_info"), d.get("eligibility"),
                            d.get("summary"), d.get("source_name"), d.get("published_at"),
                            d.get("trust_score", 85), d.get("is_live"), d.get("http_status"),
                            d.get("status", "saved"), d["first_seen"], d["last_seen"],
                        ),
                    )
                    counts["scholarships"] += max(0, cur.rowcount or 0)

            if "professors" in tables_present:
                rows = src.execute("SELECT * FROM professors").fetchall()
                for r in rows:
                    d = dict(r)
                    cur = dst.execute(
                        """
                        INSERT INTO professors (
                            fingerprint, openalex_id, name, institution, country_code,
                            country_name, field_tag, matched_topic, works_count,
                            cited_by_count, h_index, orcid, faculty_search_url,
                            recent_papers_json, email_subject, email_body,
                            gmail_compose_url, eml_path, relevance_score, status,
                            first_seen, last_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (fingerprint) DO NOTHING
                        """,
                        (
                            d["fingerprint"], d["openalex_id"], d["name"], d.get("institution"),
                            d.get("country_code"), d.get("country_name"), d.get("field_tag"),
                            d.get("matched_topic"), d.get("works_count", 0), d.get("cited_by_count", 0),
                            d.get("h_index", 0), d.get("orcid"), d.get("faculty_search_url"),
                            d.get("recent_papers_json"), d.get("email_subject"), d.get("email_body"),
                            d.get("gmail_compose_url"), d.get("eml_path"), d.get("relevance_score", 0),
                            d.get("status", "drafted"), d["first_seen"], d["last_seen"],
                        ),
                    )
                    counts["professors"] += max(0, cur.rowcount or 0)

            if "jobs" in tables_present:
                rows = src.execute("SELECT * FROM jobs").fetchall()
                for r in rows:
                    d = dict(r)
                    cur = dst.execute(
                        """
                        INSERT INTO jobs (
                            fingerprint, title, url, company, source_name, track,
                            location, is_remote, visa_friendly, salary, summary,
                            published_at, match_score, status, first_seen, last_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (fingerprint) DO NOTHING
                        """,
                        (
                            d["fingerprint"], d["title"], d["url"], d.get("company"), d.get("source_name"),
                            d.get("track"), d.get("location"), d.get("is_remote", 1), d.get("visa_friendly", 0),
                            d.get("salary"), d.get("summary"), d.get("published_at"),
                            d.get("match_score", 70), d.get("status", "saved"), d["first_seen"], d["last_seen"],
                        ),
                    )
                    counts["jobs"] += max(0, cur.rowcount or 0)

            if "tasks" in tables_present:
                rows = src.execute("SELECT * FROM tasks").fetchall()
                for r in rows:
                    d = dict(r)
                    cur = dst.execute(
                        """
                        INSERT INTO tasks (
                            fingerprint, title, url, platform, category, payout,
                            location, summary, published_at, is_verified_platform,
                            match_score, status, first_seen, last_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (fingerprint) DO NOTHING
                        """,
                        (
                            d["fingerprint"], d["title"], d["url"], d.get("platform"), d.get("category"),
                            d.get("payout"), d.get("location"), d.get("summary"), d.get("published_at"),
                            d.get("is_verified_platform", 0), d.get("match_score", 75), d.get("status", "saved"),
                            d["first_seen"], d["last_seen"],
                        ),
                    )
                    counts["tasks"] += max(0, cur.rowcount or 0)

            if "grants" in tables_present:
                rows = src.execute("SELECT * FROM grants").fetchall()
                for r in rows:
                    d = dict(r)
                    cur = dst.execute(
                        """
                        INSERT INTO grants (
                            fingerprint, title, url, funder, country, region,
                            fields_json, grant_type, amount_info, deadline_at,
                            eligibility, summary, source_name, source_tier,
                            published_at, trust_score, status, first_seen, last_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (fingerprint) DO NOTHING
                        """,
                        (
                            d["fingerprint"], d["title"], d["url"], d.get("funder"), d.get("country"),
                            d.get("region"), d.get("fields_json"), d.get("grant_type"), d.get("amount_info"),
                            d.get("deadline_at"), d.get("eligibility"), d.get("summary"), d.get("source_name"),
                            d.get("source_tier", "official_api"), d.get("published_at"), d.get("trust_score", 90),
                            d.get("status", "saved"), d["first_seen"], d["last_seen"],
                        ),
                    )
                    counts["grants"] += max(0, cur.rowcount or 0)

            if "conferences" in tables_present:
                rows = src.execute("SELECT * FROM conferences").fetchall()
                for r in rows:
                    d = dict(r)
                    cur = dst.execute(
                        """
                        INSERT INTO conferences (
                            fingerprint, title, url, organizer, event_type, format_mode,
                            city_country, region, fields_json, start_date, cfp_deadline,
                            funding_or_fee, summary, source_name, source_tier, published_at,
                            trust_score, status, first_seen, last_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (fingerprint) DO NOTHING
                        """,
                        (
                            d["fingerprint"], d["title"], d["url"], d.get("organizer"),
                            d.get("event_type", "conference"), d.get("format_mode", "hybrid"),
                            d.get("city_country"), d.get("region"), d.get("fields_json"),
                            d.get("start_date", ""), d.get("cfp_deadline", ""),
                            d.get("funding_or_fee"), d.get("summary"), d.get("source_name"),
                            d.get("source_tier", "curated_portal"), d.get("published_at"),
                            d.get("trust_score", 90), d.get("status", "saved"),
                            d["first_seen"], d["last_seen"],
                        ),
                    )
                    counts["conferences"] += max(0, cur.rowcount or 0)
    finally:
        src.close()
    pw = auth_store._ensure_default_admin()
    return counts, pw


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify & migrate UNIAPPLY° database to Neon PostgreSQL.")
    parser.add_argument("--url", default="", help="Neon PostgreSQL connection string (postgresql://...)")
    parser.add_argument("--save-env", action="store_true", help="Save the verified DATABASE_URL into .env")
    parser.add_argument("--check-only", action="store_true", help="Only verify connectivity without migrating rows")
    args = parser.parse_args()

    db_url = (args.url or "").strip() or get_configured_database_url(ENV_PATH)
    if not db_url:
        print("ERROR: No Neon PostgreSQL DATABASE_URL found.")
        print("Add DATABASE_URL=postgresql://... to .env OR run:")
        print('  python migrate_to_neon.py --url "postgresql://..." --save-env')
        return 1

    print(f"Testing connection to: {mask_database_url(db_url)} ...")
    info = test_postgres_connection(db_url)
    if not info.get("ok"):
        print(f"CONNECTION FAILED: {info.get('error')}")
        return 1

    print(f"CONNECTED! Database={info['database']} | User={info['user']} | SSL={info['ssl']}")
    print(f"Server   : {info['version']}")

    if args.save_env and args.url:
        _write_env_database_url(db_url)
        print(f"Saved DATABASE_URL securely to: {ENV_PATH}")

    if args.check_only:
        return 0

    counts, bootstrap_pw = migrate_sqlite_to_neon(db_url)
    print("Schema initialized on Neon PostgreSQL! Migrated rows:")
    for table, cnt in counts.items():
        print(f"  - {table:15s}: {cnt} new row(s)")
    if bootstrap_pw:
        print("=" * 68)
        print("FRESH NEON ADMIN CREDENTIALS (save securely & change after login!):")
        print(f"  Admin Password: {bootstrap_pw}")
        print("=" * 68)
    print("Done! Restart UNIAPPLY° (Launch_App.bat) to run live on Neon PostgreSQL.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
