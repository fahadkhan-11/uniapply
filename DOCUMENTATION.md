# UNIAPPLY° — Complete System & Architecture Documentation

> **UNIAPPLY°** is an all-in-one, security-hardened web platform for discovering **worldwide scholarships** (Engineering & Medical), **research professors** with paper-specific email drafts, **all-field worldwide jobs & internships** (38+ live boards), and **all-field paid task-based work** (22+ live feeds + 24 global platforms) — backed by **Neon PostgreSQL (SSL)**, **CV-powered remote job matching**, **strict single-identity enforcement**, and an **Admin Portal**.

---

## Table of Contents
1. [High-Level Architecture](#1-high-level-architecture)
2. [Complete Project Directory & File Guide](#2-complete-project-directory--file-guide)
3. [How the Frontend Works (`web/index.html`)](#3-how-the-frontend-works-webindexhtml)
4. [Core Discovery Engines (How Data Is Extracted)](#4-core-discovery-engines-how-data-is-extracted)
5. [CV Parser, Pre-Apply Gate & Remote Job Matcher](#5-cv-parser-pre-apply-gate--remote-job-matcher)
6. [Multi-User Authentication, Single-Identity Lock & Admin Portal](#6-multi-user-authentication-single-identity-lock--admin-portal)
7. [Security Architecture (16 OWASP & Anti-Abuse Controls)](#7-security-architecture-16-owasp--anti-abuse-controls)
8. [Database Architecture (Neon PostgreSQL + SQLite Fallback)](#8-database-architecture-neon-postgresql--sqlite-fallback)
9. [Performance Optimizations (Fast Neon Loading)](#9-performance-optimizations-fast-neon-loading)
10. [Complete REST API Reference](#10-complete-rest-api-reference)
11. [Anti-Reverse-Engineering & Protected Build (`dist/protected/`)](#11-anti-reverse-engineering--protected-build-distprotected)
12. [Automated Test Suites (`test_uni_bot.py` & `test_security.py`)](#12-automated-test-suites-test_uni_botpy--test_securitypy)
13. [Operations, Launchers & Troubleshooting](#13-operations-launchers--troubleshooting)

---

## 1. High-Level Architecture

```mermaid
flowchart TD
    U["User / Admin Browser (localhost:8765)"] -->|"HTTPS/HTTP + Gzip + HttpOnly Cookie + X-CSRF-Token"| S["app.py (ThreadingHTTPServer + Security Middleware)"]

    S -->|"Auth, Sessions, RBAC, Single-Identity Lock"| A["uni_bot/auth.py (AuthStore)"]
    S -->|"Scholarships, Professors, Jobs, Tasks CRUD"| ST["uni_bot/storage.py (UniversityBotStore)"]
    S -->|"PDF/DOCX/TXT Extraction & Skill Scoring"| CV["uni_bot/cv_parser.py"]
    S -->|"Bookmarklet & Assisted Form Auto-Fill"| FF["uni_bot/form_filler.py"]
    S -->|"Custom Paper-Specific Emails (.eml + Gmail)"| EM["uni_bot/email_writer.py"]

    S -->|"Live Parallel Fetch (ThreadPoolExecutor)"| ENG["Discovery Engines"]
    ENG --> SC["uni_bot/scholarships.py (49+ Curated & Live Awards)"]
    ENG --> PR["uni_bot/professors.py (OpenAlex Research API)"]
    ENG --> JB["uni_bot/jobs.py (38+ All-Field Global Boards)"]
    ENG --> TK["uni_bot/tasks.py (22+ Live Task Sites + 24 Platforms)"]

    A --> DB["uni_bot/db.py (Pooled Neon PostgreSQL / SQLite)"]
    ST --> DB
    DB -->|"SSL Pooled + Pipelined Queries"| NEON[("Neon PostgreSQL 18.7 Cloud DB")]
    DB -.->|"Fallback / Isolated Tests"| SQLITE[("data/university_bot.db")]
```

### Request Lifecycle (Step-by-Step)
1. **Browser loads `/`**: `app.py` serves cached, minified, gzip-compressed `web/index.min.html` with strict OWASP HTTP headers (`CSP`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`).
2. **Authentication Gate**: Browser calls `GET /api/state`. If unauthenticated, the server returns `authenticated: false` with **zero private data**, and the UI locks behind the invite-only **Sign In** modal.
3. **Login & Session Binding**: User submits email + password to `POST /api/auth/login`. The server checks the sliding-window brute-force limiter, verifies PBKDF2-SHA256 (200k iterations), issues a 24-hour `HttpOnly; SameSite=Lax` session cookie **and** a bound per-session `X-CSRF-Token`, and returns the full workspace state in one response.
4. **Every Subsequent Action**:
   - `GET` routes verify the session (via a 15s invalidation-backed cache + 1-query Neon fast path).
   - `POST` routes verify: **Origin header** → **Body size limit** → **Session token** → **CSRF token** → **Role (`admin` vs `user`)** → **Own-Identity Policy**.
5. **Live Discovery & Batched Storage**: Clicking any search runs all external APIs/RSS feeds concurrently via `ThreadPoolExecutor`, deduplicates & ranks results, saves them to Neon PostgreSQL in **2 pipelined round-trips**, invalidates the snapshot cache, and returns fresh JSON.

---

## 2. Complete Project Directory & File Guide

| Path | Role & What It Does |
| :--- | :--- |
| `app.py` | Main hardened HTTP server, security headers, CSRF/Origin/rate-limit middleware, gzip compression, and all 20 REST API endpoints. |
| `bot.py` | Optional CLI runner (`--scan-all`, `--scan-scholarships`, `--find-professors`, `--setup-profile`, `--autofill`). |
| `uni_bot/db.py` | Dual-engine database layer: `.env` loader, `SimplePGPool` persistent Neon SSL pool, `?` → `%s` safe query translator, `executemany()` batching, credential masking, and SQLite fallback. |
| `uni_bot/auth.py` | Multi-user authentication, PBKDF2-SHA256 (200k iters), password strength validation, `LoginRateLimiter`, expiring sessions + CSRF tokens, single-identity profile/CV ownership checks, magic-byte file validator, and Admin Portal audit logs. |
| `uni_bot/storage.py` | Persistence for `scholarships`, `professors`, `jobs`, and `tasks` with PostgreSQL indexes, batched `executemany()` upserts, pipelined `load_workspace_snapshot()`, and invalidation-backed caching. |
| `uni_bot/scholarships.py` | Discovers, verifies live URLs, and scores worldwide Engineering & Medical scholarships from curated official portals + RSS feeds. |
| `uni_bot/config.py` | Curated database of official international scholarships (DAAD, Chevening, Erasmus Mundus, MEXT, Fulbright, Gates Cambridge, Rhodes, ETH, Swiss Excellence, CSC, GKS, Vanier, Australia Awards, etc.) and country mappings. |
| `uni_bot/professors.py` | Queries OpenAlex API to find active university researchers by topic, country, h-index, and recent publications. |
| `uni_bot/email_writer.py` | Generates tailored, paper-specific research outreach emails + Gmail one-click compose links + downloadable `.eml` drafts. |
| `uni_bot/jobs.py` | Polls **38+ live global job sites** (The Muse, UN/ReliefWeb, RemoteOK, Remotive, Jobicy, Himalayas, Arbeitnow, We Work Remotely, Working Nomads, Nature/Science Careers, 14 Greenhouse/Ashby direct company APIs, etc.) across **every profession in the world**. |
| `uni_bot/tasks.py` | Polls **22+ live task/bounty/freelance feeds** (Freelancer.com global firehose + contests, Bugcrowd, Devpost, GitHub bounties, HN, JSON/RSS gig boards) + **24 verified global platforms** across **every field**. |
| `uni_bot/cv_parser.py` | Zero-dependency PDF, DOCX, TXT, and MD text extractor + skill/role analyzer + CV-to-remote-job matcher. |
| `uni_bot/form_filler.py` | Safe human-in-the-loop application portal Auto-Filler: generates a drag-and-drop browser bookmarklet + optional Playwright launcher (stops before final submit & never bypasses CAPTCHAs). |
| `uni_bot/http_client.py` | Resilient stdlib HTTP client with retries, timeouts, HTML tag stripping, and ISO date normalization (`YYYY-MM-DD`). |
| `uni_bot/models.py` | Dataclasses (`Scholarship`, `ProfessorLead`, `JobLead`, `TaskLead`) with deterministic SHA-256 fingerprints and `.to_dict()` serializers. |
| `uni_bot/reporter.py` | Exports standalone Markdown (`reports/latest_report.md`) and HTML (`reports/dashboard.html`) summaries. |
| `web/index.html` | Full Travelo-inspired cobalt single-page UI with 3D Canvas Earth globe, floating search bar, date-range filters, pre-apply CV modal, Account Security password change, and Admin Portal. |
| `web/index.min.html` | Comment-stripped, whitespace-minified production UI generated by `build_protected.py` and served automatically by `app.py`. |
| `migrate_to_neon.py` | CLI utility that tests live Neon SSL connectivity, initializes all 7 PostgreSQL tables, migrates local SQLite rows idempotently, and resets PostgreSQL `BIGSERIAL` sequences. |
| `build_protected.py` | Compiles `app.py` and `uni_bot/*.py` into stripped `optimize=2` `.pyc` bytecode inside `dist/protected/` (0 raw `.py` files) + minified `web/index.min.html`. |
| `test_uni_bot.py` | End-to-end functional test suite covering scholarships, professors, jobs, tasks, CV parsing, DB adapter, and live REST APIs. |
| `test_security.py` | Automated **16-point OWASP & anti-abuse security test suite**. |
| `.env` / `.env.example` | Environment configuration (`DATABASE_URL`, `UNI_ADMIN_EMAIL`). `.env` is excluded from Git via `.gitignore`. |
| `Launch_App.bat` / `.ps1` | Windows one-click launchers that cleanly stop any stale process on port `8765`, find Python 3.14, and start `app.py`. |

---

## 3. How the Frontend Works (`web/index.html`)

The entire UI is a zero-build, single-page application styled with a deep cobalt glassmorphic design:
- **Interactive 3D Canvas Globe (`globeCanvas`)**: Drawn live on HTML5 Canvas with animated ocean shading, Bezier-smoothed continents, rotating destination pins (`DE`, `GB`, `US`, `CA`, `AU`, `JP`, `KR`, `CN`, `SE`, `CH`), drag-to-spin, and click-to-filter.
- **Floating Search Bar**: Unified search across Scholarships, Professors, Jobs, and Tasks.
- **Date Filtering on Every Category**: Every section (`Scholarships`, `Professors`, `Jobs`, `Tasks`) supports preset date pills (**Any Date**, **Today 24h**, **Last 7 Days**, **Last 30 Days**) AND custom **From → To** calendar date pickers.
- **7 Dedicated Views**:
  1. **Explore (Hero & Dashboard)**: KPIs, onboarding checklist, global search, quick scan trigger.
  2. **Scholarships**: Filter by field (Engineering / Medical), degree, region, country, status, and date.
  3. **Professors & Emails**: View matched professors, recent papers, inline-editable email subject/body, one-click Gmail compose, and `.eml` download.
  4. **Worldwide Jobs (Any Field)**: Upload/paste CV banner, search ANY profession globally, filter by 11 industry tracks, work mode (Remote / Visa-Friendly), status, and date.
  5. **Worldwide Tasks (Any Field)**: Search ANY paid task/gig/bounty globally, filter by 7 categories, status, and date, copy tailored pitches.
  6. **Form Auto-Fill & My Profile**: Drag-and-drop browser bookmarklet, assisted URL launcher, full profile editor (locked email/name for regular users), and **Account Security → Change Password**.
  7. **Admin Portal** *(visible to `role === "admin"` only)*: Create invite-only users, view all registered users & CV status, suspend/reactivate accounts, reset a user's CV, and monitor real-time Security Violations & Activity Logs.

---

## 4. Core Discovery Engines (How Data Is Extracted)

### A. Worldwide Scholarships (`uni_bot/scholarships.py` + `uni_bot/config.py`)
- Combines **49+ curated official Engineering & Medical scholarship portals** across Europe, North America, Asia & Middle East, and Australia/NZ with live RSS discovery.
- Optionally verifies HTTP reachability (`is_live`, `http_status`) and ranks by `trust_score`.

### B. Professor Research Matcher & Custom Emails (`uni_bot/professors.py` + `uni_bot/email_writer.py`)
- Queries the free **OpenAlex Scholarly Graph API** using the user's research topics and target country ISO2 codes.
- Extracts each professor's institution, `h_index`, `cited_by_count`, ORCID, and recent paper titles.
- Automatically drafts a **custom, paper-specific outreach email** citing the professor's real publications alongside the user's GPA, degree, and research interests, plus a Gmail compose URL and downloadable `.eml` file (`drafts/emails/`).

### C. All-Field Worldwide Job Finder (`uni_bot/jobs.py` — 38+ Live Sources)
No field or profession is excluded — users can search **any job in the world**:
- **All-Industry Global APIs**: The Muse (Accounting, Education, Legal, Healthcare, Hospitality, HR, Sales, Retail, Operations, Engineering, Marketing), UN / ReliefWeb Global (150+ countries, all sectors), Himalayas Live Search (`?q=`), Arbeitnow.
- **Global Remote Boards**: RemoteOK, Remotive, Jobicy, Himalayas, We Work Remotely, Working Nomads, Jobspresso, Real Work From Anywhere, NoDesk, Authentic Jobs, CryptocurrencyJobs.
- **Science, Medical & Tech Boards**: Nature Careers, Science Careers (AAAS), Landing.jobs, RemoteFirstJobs, RemoteWorkHub, BerlinStartupJobs, Python.org Jobs, WordPress Jobs, GolangProjects.
- **14 Direct Official Company APIs (Greenhouse & Ashby)**: GitLab, Wikimedia, Reddit, Discord, Cloudflare, Duolingo, Figma, Coinbase, Airbnb, Stripe, Anthropic, Linear, Notion, ElevenLabs.
- **Smart Synonym Expansion**: Searching e.g. `accountant`, `social media manager`, `teacher`, `customer support`, `lawyer`, `logistics`, or `nurse` matches exact titles first and related openings below (up to **320** ranked live jobs per search).

### D. All-Field Worldwide Task-Based Work (`uni_bot/tasks.py` — 22+ Live Feeds + 24 Global Platforms)
- **Live Feeds**: Freelancer.com **unfiltered global project firehose** + direct keyword search, Freelancer.com Guaranteed Contests, Bugcrowd Bug Bounties, Devpost Cash-Prize Challenges, GitHub/Algora Bounties, Hacker News Freelance threads, 7 JSON gig boards, and 10 RSS gig sites.
- **24 Verified Global Platforms**: Upwork, Fiverr, PeoplePerHour, Guru, Preply (Tutoring), ProZ (Translation), Rev (Transcription), TaskRabbit (Local tasks), Time Etc (Virtual Assistant), Superteam Earn, Algora, Outlier AI, DataAnnotation, Mercor, uTest, UserTesting, Prolific, CrowdGen, Contra, Alignerr, Mindrift, Clickworker, Testbirds, Respondent.
- Covers **every skill**: Virtual Assistant, Translation, Tutoring, Accounting, Excel/Data Entry, Legal, Architecture/CAD, Writing/Voice-over, Social Media, Design, Coding Bounties, AI Micro-Tasks, and QA Testing (up to **320** ranked tasks).

---

## 5. CV Parser, Pre-Apply Gate & Remote Job Matcher

Implemented in `uni_bot/cv_parser.py` (100% Python stdlib — zero external PDF/DOCX libraries):
- **File Extraction**:
  - **PDF**: Decompresses `FlateDecode` streams via `zlib` and parses PDF text operators (`Tj`, `TJ`) cleanly.
  - **DOCX**: Unzips `word/document.xml` via `zipfile` and extracts XML text nodes.
  - **TXT / MD**: UTF-8 / Latin-1 fallback text reading.
- **Skill & Role Detection**: Identifies technical, marketing, design, medical, business, finance, language, and operations skills + inferred job roles + years of experience.
- **Pre-Apply CV Modal**: When a user clicks **Apply on Portal** or **Auto-Fill Portal** on a job without a saved CV, the UI prompts them to upload or paste their CV first, runs strict ownership verification, saves it to their isolated profile, and automatically scores & surfaces their best-matching remote jobs.

---

## 6. Multi-User Authentication, Single-Identity Lock & Admin Portal

### Invite-Only Access Model
- **Public self-registration is permanently disabled** (`POST /api/auth/register` always returns `403 Forbidden` and logs a `PUBLIC_SIGNUP_BLOCKED` security violation).
- **Only an Administrator** (`role = 'admin'`) can create new user accounts from **Admin Portal → Add New User** (`POST /api/admin/create-user`).

### Strict Single-Identity Policy (Per-User Lock)
Every regular user (`role = 'user'`) is locked to **their own identity only**:
1. **Email Lock**: Profile email is locked to their registered account email. Attempting to save another person's email returns `403 Forbidden` and logs `PROFILE_IDENTITY_VIOLATION`.
2. **Name Lock**: Submitted profile name must share tokens with the user's registered full name; submitting another person's name returns `403 Forbidden`.
3. **CV Ownership Lock**:
   - **Email Check**: If an uploaded CV contains a different email address without the user's registered email → **Rejected (`403`)**.
   - **Name Check**: If the user's registered name does not appear inside the CV → **Rejected (`403`)**.
   - **Duplicate SHA-256 Lock**: Every uploaded CV is SHA-256 hashed. If another user already registered that exact file hash → **Rejected (`403`)**.
   - Every rejected attempt is recorded in `activity_logs` with `is_violation = 1` and immediately appears in the **Admin Portal**.

### Admin Portal Capabilities
- View live summary metrics: Total Users, Active Users, Users with Verified CV, Security Violations, and masked Database Backend (`Neon PostgreSQL (SSL Pooled)`).
- Create new users (enforcing strong passwords).
- **Suspend / Activate** any user (suspending immediately deletes all their active DB sessions and clears the session cache so they are logged out instantly).
- **Reset CV** for a user so they can upload a refreshed version of their own resume.
- Inspect **Security Violations** and **Recent Activity Logs** in real time.

---

## 7. Security Architecture (16 OWASP & Anti-Abuse Controls)

Every control below is enforced server-side and continuously verified by `test_security.py`:

| # | Control | Implementation |
| :---: | :--- | :--- |
| 1 | **OWASP HTTP Headers** | `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cache-Control: no-store`, masked `Server: UNIAPPLY`. |
| 2 | **Zero Client Secrets** | No hardcoded admin passwords or quick-fill credentials anywhere in `web/index.html` or `web/index.min.html`. |
| 3 | **Strict Auth Gate (`401`)** | Every data, search, upload, download, and mutation endpoint rejects unauthenticated requests; `/api/state` returns zero user/job data when signed out. |
| 4 | **Invite-Only Guard (`403`)** | `POST /api/auth/register` is permanently blocked and audited. |
| 5 | **SQL Injection Immunity** | 100% parameterized queries across both PostgreSQL (`%s`) and SQLite (`?`). |
| 6 | **Cross-Origin Block (`403`)** | All `POST` requests validate the `Origin` header against allowed hosts. |
| 7 | **Brute-Force Rate Limit (`429`)** | `LoginRateLimiter` blocks after 5 failed attempts in 5 minutes per IP & per email. |
| 8 | **Strong Password Hashing** | Salted **PBKDF2-SHA256 (200,000 iterations)** with constant-time `hmac.compare_digest` + password complexity rules (8+ chars, upper, lower, digit). |
| 9 | **Role-Based Access Control** | Regular users receive `403` on all `/api/admin/*` endpoints. |
| 10 | **Per-Session CSRF (`403`)** | Every authenticated `POST` requires a valid `X-CSRF-Token` bound to the user's session. |
| 11 | **Single-Identity Profile Lock** | Regular users cannot spoof another person's email or name (`403` + audit log). |
| 12 | **CV Signature & Ownership** | Magic-byte validation (`%PDF-`, `PK\x03\x04`, binary/EXE rejection → `400`), 6 MB cap, plus email/name/SHA-256 ownership lock (`403`). |
| 13 | **Path Traversal Guard** | `/api/download-eml` strips filenames and enforces `target.resolve().is_relative_to(DRAFTS_DIR.resolve())`. |
| 14 | **Payload DoS Protection (`413`)** | Strict request body caps: `256 KB` for JSON routes, `9 MB` for base64 CV uploads. |
| 15 | **Session TTL & Rotation** | 24h expiring `HttpOnly; SameSite=Lax` cookies; changing password immediately revokes all old sessions and rotates session + CSRF tokens. |
| 16 | **Error Masking & Audit Trail** | Unhandled errors return generic `500 Internal server error.` (zero stack traces or paths leaked); all security events are logged in `activity_logs`. |

---

## 8. Database Architecture (Neon PostgreSQL + SQLite Fallback)

`uni_bot/db.py` transparently runs the exact same codebase against **Neon PostgreSQL 18.7 (SSL)** when `DATABASE_URL` is configured in `.env`, or **local SQLite** (`data/university_bot.db`) when offline or running isolated tests.

### Database Schema (7 Tables)

```mermaid
erDiagram
    users ||--o{ sessions : "has active"
    users ||--o{ activity_logs : "generates"

    users {
        BIGSERIAL id PK
        TEXT full_name
        TEXT email UK
        TEXT password_hash
        TEXT role
        INTEGER is_active
        TEXT profile_json
        TEXT cv_filename
        TEXT cv_path
        TEXT cv_sha256
        TEXT cv_analysis_json
        TEXT created_at
        TEXT last_active_at
    }
    sessions {
        TEXT token PK
        TEXT csrf_token
        INTEGER user_id FK
        TEXT created_at
        TEXT last_seen_at
        TEXT expires_at
    }
    activity_logs {
        BIGSERIAL id PK
        INTEGER user_id
        TEXT user_email
        TEXT action
        TEXT detail
        INTEGER is_violation
        TEXT created_at
    }
    scholarships {
        TEXT fingerprint PK
        TEXT title
        TEXT url
        TEXT country
        TEXT region
        INTEGER trust_score
        TEXT published_at
        TEXT status
    }
    professors {
        TEXT fingerprint PK
        TEXT openalex_id
        TEXT name
        TEXT institution
        INTEGER h_index
        INTEGER relevance_score
        TEXT status
    }
    jobs {
        TEXT fingerprint PK
        TEXT title
        TEXT url
        TEXT company
        TEXT track
        INTEGER is_remote
        INTEGER match_score
        TEXT published_at
        TEXT status
    }
    tasks {
        TEXT fingerprint PK
        TEXT title
        TEXT url
        TEXT platform
        TEXT category
        TEXT payout
        INTEGER match_score
        TEXT published_at
        TEXT status
    }
```

### Environment Configuration (`.env`)
```env
DATABASE_URL=postgresql://neondb_owner:YOUR_PASSWORD@ep-xxxx-pooler.region.aws.neon.tech/neondb?sslmode=require
UNI_ADMIN_EMAIL=admin@uniapply.local
```
- `normalize_postgres_url()` automatically upgrades `postgres://` → `postgresql://` and enforces `sslmode=require` on cloud hosts.
- `prepare_threshold=None` ensures full compatibility with Neon's PgBouncer `-pooler` endpoints.
- `migrate_to_neon.py` safely initializes all tables, copies local SQLite rows idempotently (`ON CONFLICT DO NOTHING`), and synchronizes PostgreSQL `BIGSERIAL` sequences.

---

## 9. Performance Optimizations (Fast Neon Loading)

To keep remote Neon PostgreSQL (Frankfurt `eu-central-1`) fast and snappy:
1. **Persistent SSL Connection Pool (`SimplePGPool`)**: Reuses live TLS connections with TCP keepalives instead of opening a fresh TCP + TLS handshake per request (automatically reconnects if Neon suspends an idle socket).
2. **Batched Pipelined Upserts (`executemany`)**: Saving 260–320 jobs or tasks runs in **2 round-trips** (1 bulk `SELECT` + 1 pipelined `executemany`) instead of 500+ individual round-trips.
3. **Pipelined Single-Trip Reads (`with conn._conn.pipeline()`)**: Both `load_workspace_snapshot()` (4 tables) and `get_admin_overview()` (3 queries) fly in 1 single network round-trip.
4. **Invalidation-Backed Caching**:
   - Workspace snapshot cached for 5 minutes (`0.01 ms` reads), immediately invalidated on every search, status change, or reset, and pre-warmed asynchronously on server boot.
   - Session verification cached for 15 seconds (and throttled `last_seen_at` writes to once/60s), immediately invalidated on logout, password change, profile/CV edit, or admin suspend.
5. **Database Indexes & Fast Startup Check**: Indexes created on all 7 tables (`idx_sch_rank`, `idx_prof_rank`, `idx_jobs_rank`, `idx_tasks_rank`, `idx_sessions_user`, `idx_logs_user`, `idx_logs_viol_id`), plus `to_regclass()` fast schema existence checks.
6. **Gzip HTTP Compression & Cached HTML**: Automatically compresses responses >= 1 KB (shrinking `/api/state` and `index.min.html` by ~75–90%).

---

## 10. Complete REST API Reference

| Method | Endpoint | Auth / Role | CSRF | Purpose |
| :---: | :--- | :--- | :---: | :--- |
| `GET` | `/` | Public | No | Serves cached, gzipped, minified UI (`web/index.min.html`). |
| `GET` | `/api/auth/me` | Optional | No | Returns current user session status (`authenticated`, `user`, `csrf_token`). |
| `GET` | `/api/state` | Required* | No | Returns full workspace state when signed in; zero data when signed out. |
| `GET` | `/api/admin/overview` | Admin | No | Returns user directory, DB status, security violations, and audit logs. |
| `GET` | `/api/download-eml?file=...` | User | No | Safely downloads a generated `.eml` professor email draft (traversal-protected). |
| `POST` | `/api/auth/register` | **Blocked** | — | Permanently returns `403` (invite-only policy). |
| `POST` | `/api/auth/login` | Public | No | Authenticates user (rate-limited), sets `HttpOnly` cookie, returns CSRF token & state. |
| `POST` | `/api/auth/logout` | User | Yes | Deletes session token, invalidates cache, clears cookie. |
| `POST` | `/api/auth/change-password` | User | Yes | Updates password, revokes all old sessions, issues rotated session + CSRF tokens. |
| `POST` | `/api/admin/create-user` | Admin | Yes | Creates a new invite-only user account with strong-password enforcement. |
| `POST` | `/api/admin/user-action` | Admin | Yes | `suspend`, `activate`, or `reset_cv` for a target user. |
| `POST` | `/api/profile` | User | Yes | Saves user's isolated profile (enforces own email & name lock). |
| `POST` | `/api/cv-match-jobs` | User | Yes | Validates file magic bytes + CV ownership, parses skills, matches remote jobs. |
| `POST` | `/api/scan-scholarships` | User | Yes | Scans Engineering & Medical scholarships globally and saves to DB. |
| `POST` | `/api/find-professors` | User | Yes | Queries OpenAlex for matching professors and generates custom email drafts. |
| `POST` | `/api/find-jobs` | User | Yes | Polls 38+ worldwide all-field job boards for any keyword and saves to DB. |
| `POST` | `/api/find-tasks` | User | Yes | Polls 22+ live task sites + 24 global platforms for any skill and saves to DB. |
| `POST` | `/api/scan-all` | User | Yes | Runs Scholarships + Professors + Jobs + Tasks in one action. |
| `POST` | `/api/status` | User | Yes | Updates tracking status (`saved`, `in_progress`, `applied`, `emailed`, `paid`, etc.). |
| `POST` | `/api/update-email` | User | Yes | Saves edited professor email subject/body and regenerates `.eml` & Gmail URL. |
| `POST` | `/api/autofill` | User | Yes | Launches safe human-in-the-loop assisted portal Auto-Filler. |

---

## 11. Anti-Reverse-Engineering & Protected Build (`dist/protected/`)

Running `build_protected.py` produces a clean release bundle:
```powershell
& "C:\Users\fahad\AppData\Local\Python\pythoncore-3.14-64\python.exe" .\build_protected.py
```
- **Frontend Minification**: Strips HTML/CSS/JS comments and whitespace from `web/index.html` → `web/index.min.html`.
- **Stripped Bytecode (`optimize=2`)**: Compiles `app.py` and all `uni_bot/*.py` modules into `.pyc` files inside `dist/protected/` (docstrings and asserts stripped, **0 raw `.py` files**), with `dist/protected/Launch_Protected.bat`.
- **Security Transparency**: Browser HTML/CSS/JS can always be inspected via DevTools, so minification raises the bar while **100% of real security is enforced server-side**. For native x64 binary distribution without `.pyc` files, compile with Nuitka:
  ```powershell
  pip install nuitka
  python -m nuitka --onefile --include-data-dir=web=web app.py
  ```

---

## 12. Automated Test Suites (`test_uni_bot.py` & `test_security.py`)

Both test suites run in complete isolation against temporary SQLite databases (they **never** touch your live Neon database):

```powershell
# 1. Core functional, CV, DB adapter, and REST API tests
& "C:\Users\fahad\AppData\Local\Python\pythoncore-3.14-64\python.exe" .\test_uni_bot.py

# 2. Full 16-point OWASP & anti-abuse security suite
& "C:\Users\fahad\AppData\Local\Python\pythoncore-3.14-64\python.exe" .\test_security.py
```

---

## 13. Operations, Launchers & Troubleshooting

### Running Locally
From `c:\Users\fahad\Desktop\antigravity\apply-for-universities\`:
```powershell
.\Launch_App.ps1
```
*(or double-click `Launch_App.bat` — automatically frees port `8765`, connects to Neon PostgreSQL via `.env`, pre-warms the cache, and opens `http://127.0.0.1:8765`).*

### Migrating / Checking Neon PostgreSQL
```powershell
& "C:\Users\fahad\AppData\Local\Python\pythoncore-3.14-64\python.exe" .\migrate_to_neon.py
```

### Common Issues & Fixes
| Issue | Cause & Fix |
| :--- | :--- |
| `.\apply-for-universities\Launch_App.ps1 is not recognized` | You are already inside `apply-for-universities\`. Run `.\Launch_App.ps1` directly. |
| `ERROR: No Neon PostgreSQL DATABASE_URL found` | Ensure `.env` has `DATABASE_URL=postgresql://...` (with the `DATABASE_URL=` prefix on the same line). |
| `python` opens Microsoft Store / fails | WindowsApps stub is shadowing Python. Always use `Launch_App.ps1` / `Launch_App.bat` or `"C:\Users\fahad\AppData\Local\Python\pythoncore-3.14-64\python.exe"`. |
| Forgot / rotating Admin Password | Sign in as admin → **My Profile → Account Security (Change Password)** to update it directly in Neon PostgreSQL and revoke all older sessions. |
| Ready to deploy on **Vercel**? | Add a Vercel Python serverless entrypoint (`api/index.py`, `vercel.json`, `requirements.txt`), set `DATABASE_URL` in Vercel Project Settings → Environment Variables, and enable HTTPS `Secure` cookies + your `.vercel.app` domain in `_ALLOWED_ORIGINS_RE`. |
