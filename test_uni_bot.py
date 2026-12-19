"""Unit tests for scholarships, custom professor email writer, safe autofiller, and SQLite tracker."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from uni_bot.auth import (
    AuthStore,
    DEFAULT_ADMIN_EMAIL,
    validate_cv_ownership,
    validate_profile_identity,
)
from uni_bot.cv_parser import analyze_cv_text, extract_cv_text, score_jobs_against_cv
from uni_bot.email_writer import draft_custom_professor_email, export_eml_draft
from uni_bot.form_filler import build_bookmarklet_href, generate_autofill_js
from uni_bot.http_client import normalize_date_iso
from uni_bot.jobs import _classify_track
from uni_bot.models import JobLead, ProfessorLead, TaskLead
from uni_bot.scholarships import discover_scholarships
from uni_bot.storage import UniversityBotStore
from uni_bot.tasks import _classify_task_category


def run_tests() -> None:
    profile = json.loads((BASE_DIR / "profile.json").read_text(encoding="utf-8"))

    # 1. Curated Engineering & Medical scholarships offline filter test
    med_only, _ = discover_scholarships(
        fields=["medical"],
        degrees=["medical_fellowship"],
        check_live=False,
        include_live_news=False,
    )
    assert len(med_only) >= 5, f"Expected >=5 medical fellowships, got {len(med_only)}"
    assert all("medical" in s.fields for s in med_only)

    eng_bach, _ = discover_scholarships(
        fields=["engineering"],
        degrees=["bachelors"],
        check_live=False,
        include_live_news=False,
    )
    assert len(eng_bach) >= 5, f"Expected >=5 engineering bachelor scholarships, got {len(eng_bach)}"

    # 2. Custom professor email drafting references exact paper + institution + exports .eml
    prof = ProfessorLead(
        openalex_id="https://openalex.org/A123456789",
        name="Elena Rostova",
        institution="ETH Zurich",
        country_code="CH",
        country_name="Switzerland",
        field_tag="biomedical",
        matched_topic="biomedical AI medical imaging",
        h_index=34,
        cited_by_count=4200,
        recent_papers=[
            {
                "title": "Foundation Models for Multi-Modal Cardiac MRI Segmentation",
                "year": 2026,
                "venue": "Nature Biomedical Engineering",
                "doi_url": "https://doi.org/10.1000/test",
                "cited_by": 48,
            }
        ],
    )
    subj, body, gmail_url = draft_custom_professor_email(prof, profile)
    prof.email_subject = subj
    prof.email_body = body
    prof.gmail_compose_url = gmail_url

    assert "Rostova" in body
    assert "ETH Zurich" in body
    assert "Foundation Models for Multi-Modal Cardiac MRI Segmentation" in body
    assert "Nature Biomedical Engineering" in body
    assert gmail_url.startswith("https://mail.google.com/mail/?")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        # Test .eml export with a dummy CV PDF attachment
        dummy_cv = tmp_path / "Student_CV.pdf"
        dummy_cv.write_bytes(b"%PDF-1.4 dummy cv")
        profile_with_cv = json.loads(json.dumps(profile))
        profile_with_cv["documents"]["cv_path"] = str(dummy_cv)

        eml_file = export_eml_draft(prof, profile_with_cv, tmp_path / "drafts")
        assert eml_file.is_file()
        eml_text = eml_file.read_text(encoding="utf-8", errors="ignore")
        assert "Student_CV.pdf" in eml_text
        assert "X-Unsent: 1" in eml_text

        # 3. Safe autofill JS & bookmarklet must NEVER click submit
        js = generate_autofill_js(profile)
        bm = build_bookmarklet_href(profile)
        assert bm.startswith("javascript:")
        assert ".submit()" not in js
        assert "click()" not in js
        assert profile["personal"]["email"] in js

        # 4. SQLite persistence & status tracking
        store = UniversityBotStore(tmp_path / "test.db")
        s_saved, s_new = store.upsert_scholarships(med_only[:3])
        p_saved, p_new = store.upsert_professors([prof])
        assert len(s_saved) == 3 and s_new == 3
        assert len(p_saved) == 1 and p_new == 1
        assert store.update_status("professor", "Rostova", "emailed") == 1

        # 4b. Jobs classifier & SQLite persistence
        assert _classify_track("Biomedical Clinical Research Engineer", "") == "medical"
        assert _classify_track("Senior Full Stack Python Engineer", "") == "engineering"
        assert _classify_track("Social Media Manager", "") == "marketing"
        assert _classify_track("Senior UI/UX Product Designer", "") == "design"
        assert _classify_track("AI Research Assistant (Remote)", "") == "research"
        assert _classify_track("Software Engineering Summer Intern", "") == "internship"

        sample_job = JobLead(
            title="Biomedical AI Engineer",
            url="https://example.com/jobs/biomed-ai",
            company="MedTech Labs",
            source_name="RemoteOK",
            track="medical",
            location="Worldwide / Remote",
            salary="$110,000/yr",
        )
        j_saved, j_new = store.upsert_jobs([sample_job])
        assert len(j_saved) == 1 and j_new == 1
        assert store.update_status("job", "Biomedical", "applied") == 1
        assert store.load_jobs()[0].status == "applied"

        # 4c. CV Parser (DOCX + TXT) & Remote Job Skill Matching
        import io as _io
        import zipfile as _zf

        docx_buf = _io.BytesIO()
        with _zf.ZipFile(docx_buf, "w") as z:
            z.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Jane Doe - Social Media Manager | Instagram, TikTok, Meta Ads, Copywriting, Canva, Digital Marketing. Email: jane@testmail.org</w:t></w:r></w:p></w:body>'
                '</w:document>',
            )
        docx_text = extract_cv_text("jane_cv.docx", docx_buf.getvalue())
        analysis = analyze_cv_text(docx_text)
        assert "social media manager" in analysis["inferred_roles"], f"Roles: {analysis['inferred_roles']}"
        assert "instagram" in analysis["skills"] and "tiktok" in analysis["skills"]
        assert analysis["extracted_contact"]["email"] == "jane@testmail.org"

        sm_job = JobLead(
            title="Remote Social Media Manager",
            url="https://example.com/jobs/smm",
            company="BrandStudio",
            source_name="Remotive",
            track="marketing",
            location="Worldwide / Remote",
            is_remote=True,
            summary="Manage Instagram, TikTok, Meta Ads and Canva campaigns remotely.",
        )
        ranked = score_jobs_against_cv([sm_job, sample_job], analysis)
        assert ranked[0]["title"] == "Remote Social Media Manager"
        assert len(ranked[0]["cv_matched_skills"]) >= 3

        # 4d. Task-based work classifier, ISO date parser & SQLite persistence
        assert normalize_date_iso("Fri, 18 Dec 2026 14:22:00 GMT") == "2026-12-18"
        assert normalize_date_iso("2026-12-19T08:00:00Z") == "2026-12-19"
        assert _classify_task_category("GitHub Bounty: Fix OAuth", "Algora") == "coding_bounty"
        assert _classify_task_category("App QA Tester", "bug report") == "qa_testing"
        assert _classify_task_category("Social Media Content Task", "TikTok") == "content_social"
        t_lead = TaskLead(
            title="Fix React Component Bounty ($250)",
            url="https://example.com/tasks/bounty-1",
            platform="Algora",
            category="coding_bounty",
            payout="$250",
        )
        t_saved, t_new = store.upsert_tasks([t_lead])
        assert len(t_saved) == 1 and t_new == 1
        assert store.update_status("task", "React Component", "paid") == 1
        assert store.load_tasks()[0].status == "paid"

        # 4f. Neon PostgreSQL DB Adapter Unit Verification (URL normalization, masking, SQL translation, .env)
        from uni_bot.db import _translate_qmarks_to_pg, load_dotenv, mask_database_url, normalize_postgres_url

        norm = normalize_postgres_url("postgres://neondb_owner:SuperSecret123@ep-demo-pooler.us-east-2.aws.neon.tech/neondb")
        assert norm.startswith("postgresql://") and "sslmode=require" in norm
        masked = mask_database_url(norm)
        assert "SuperSecret123" not in masked and "ep-demo-pooler.us-east-2.aws.neon.tech/neondb" == masked
        pg_sql = _translate_qmarks_to_pg("SELECT * FROM users WHERE email = ? AND note != 'why?' AND role = ?")
        assert pg_sql == "SELECT * FROM users WHERE email = %s AND note != 'why?' AND role = %s"
        fake_env = tmp_path / ".env.test"
        fake_env.write_text('TEST_NEON_KEY="hello_world"\n', encoding="utf-8")
        loaded = load_dotenv(fake_env)
        assert loaded.get("TEST_NEON_KEY") == "hello_world"

        # 4e. Multi-User Auth, Strict Single-Identity Policy & Admin Portal Security Tests
        auth_store = AuthStore(tmp_path / "auth_test.db")
        admin_pw = auth_store.bootstrap_admin_password
        u_ali, err = auth_store.register_user("Ali Khan", "ali@example.com", "SecretPass1")
        assert u_ali and not err
        u_zara, err2 = auth_store.register_user("Zara Malik", "zara@example.com", "SecretPass2")
        assert u_zara and not err2

        # Block another person's email in profile
        ok, reason = validate_profile_identity(u_ali, {"personal": {"first_name": "Ali", "last_name": "Khan", "email": "someoneelse@gmail.com"}})
        assert not ok and "does not match" in reason

        # Block another person's name in profile
        ok, reason = validate_profile_identity(u_ali, {"personal": {"first_name": "Bilal", "last_name": "Ahmed", "email": "ali@example.com"}})
        assert not ok and "does not match" in reason

        # Allow Ali's own email & name
        ok, _ = validate_profile_identity(u_ali, {"personal": {"first_name": "Ali", "last_name": "Khan", "email": "ali@example.com"}})
        assert ok

        # Block CV containing someone else's email
        ok, reason = validate_cv_ownership(u_ali, "Ali Khan - Contact: otherperson@gmail.com - Python Developer", "hash1", None)
        assert not ok and "different email" in reason

        # Block CV belonging to another person (name missing)
        ok, reason = validate_cv_ownership(u_ali, "Sara Tariq - Social Media Manager - Instagram, TikTok", "hash2", None)
        assert not ok and "was not found" in reason

        # Accept Ali's own CV
        ok, _ = validate_cv_ownership(u_ali, "Ali Khan - ali@example.com - Social Media Manager & Python", "hash_ali", None)
        assert ok

        # Block Zara from uploading Ali's duplicate CV hash
        ok, reason = validate_cv_ownership(u_zara, "Zara Malik - zara@example.com", "hash_ali", u_ali["id"])
        assert not ok and "another user" in reason

        # Admin login & overview check
        admin_u, a_err = auth_store.authenticate(DEFAULT_ADMIN_EMAIL, admin_pw)
        assert admin_u and admin_u["role"] == "admin" and not a_err
        auth_store.log_activity(u_ali["id"], u_ali["email"], "CV_OWNERSHIP_VIOLATION", "Blocked test CV", is_violation=True)
        overview = auth_store.get_admin_overview()
        assert overview["summary"]["total_users"] >= 3
        assert overview["summary"]["total_violations"] >= 1

    # 5. Live local Web UI & Hardened Auth REST API verification
    from http.server import ThreadingHTTPServer
    import threading
    import urllib.error
    import urllib.request
    import app as web_app

    with tempfile.TemporaryDirectory() as tmp2:
        orig_db = web_app.DB_PATH
        web_app.DB_PATH = Path(tmp2) / "web_test.db"
        web_app.LOGIN_LIMITER._buckets.clear()
        web_auth = AuthStore(web_app.DB_PATH)
        web_admin_pw = web_auth.bootstrap_admin_password

        srv = ThreadingHTTPServer(("127.0.0.1", 0), web_app.UniAppHandler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                body = resp.read().decode("utf-8")
                assert resp.status == 200
                assert "uniapply" in body.lower() and "globeCanvas" in body and "floating-search" in body
                assert "view-profile" in body and "view-jobs" in body and "view-tasks" in body and "view-admin" in body
                assert "cvApplyModal" in body and "authModal" in body
                assert "schDateFrom" in body and "profDateFrom" in body and "jobDateFrom" in body and "taskDateFrom" in body

            # Public self-registration MUST be blocked (HTTP 403)
            reg_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/auth/register",
                data=json.dumps({"full_name": "Random Guest", "email": "guest@example.com", "password": "Password123"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(reg_req, timeout=5)
                raise AssertionError("Expected 403 for public self-registration")
            except urllib.error.HTTPError as e:
                assert e.code == 403

            # Admin login via HTTP API -> /api/admin/overview returns HTTP 200
            login_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/auth/login",
                data=json.dumps({"email": DEFAULT_ADMIN_EMAIL, "password": web_admin_pw}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(login_req, timeout=5) as resp:
                login_data = json.loads(resp.read().decode("utf-8"))
                assert login_data["ok"] is True and login_data["user"]["role"] == "admin"
                admin_token = login_data["token"]
                admin_csrf = login_data["csrf_token"]

            admin_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/admin/overview",
                headers={"X-Session-Token": admin_token},
                method="GET",
            )
            with urllib.request.urlopen(admin_req, timeout=5) as resp:
                adm_data = json.loads(resp.read().decode("utf-8"))
                assert adm_data["ok"] is True and adm_data["summary"]["total_users"] >= 1

            state_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/state",
                headers={"X-Session-Token": admin_token},
                method="GET",
            )
            with urllib.request.urlopen(state_req, timeout=5) as resp:
                state = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200 and state["authenticated"] is True
                assert state["bookmarklet_href"].startswith("javascript:")
                assert "scholarships" in state and "professors" in state and "jobs" in state and "tasks" in state and "grants" in state and "has_cv" in state
                assert len(state["faculties"]) == 10 and len(state["disciplines"]) == 15
                assert admin_csrf == state["csrf_token"]

            # 6. Universal Taxonomy, Circuit Breaker, ETag Cache, Grants, Citation Grounding & Non-Tech CV Tests
            from uni_bot.taxonomy import (
                ACADEMIC_FACULTIES,
                WORK_DISCIPLINES,
                classify_faculties,
                classify_work_discipline,
                expand_multilingual_query,
                normalize_funding_type,
                normalize_salary_currency,
                normalize_work_mode,
                parse_deadline_iso,
            )
            from uni_bot.sources import ConditionalHTTPCache, SourceDescriptor, SourceRegistry, SOURCE_REGISTRY
            from uni_bot.grants import discover_grants
            from uni_bot.email_writer import verify_email_citations
            from uni_bot.cv_parser import score_grants_against_profile, score_scholarships_against_profile, score_tasks_against_cv

            assert len(ACADEMIC_FACULTIES) == 10 and len(WORK_DISCIPLINES) == 15
            assert "scholarship" in expand_multilingual_query(["stipendium"])
            assert "accountant" in expand_multilingual_query(["comptable"])
            assert "law_policy" in classify_faculties("Master of Laws LLM Public Policy Scholarship")
            disc, ui_tr = classify_work_discipline("Senior Chartered Accountant (IFRS & Tax)")
            assert disc == "accounting_finance" and ui_tr == "business_finance"
            sal_fmt, cur = normalize_salary_currency("€55,000 - €75,000/yr")
            assert cur == "EUR" and "55,000" in sal_fmt
            assert normalize_work_mode("Berlin (Hybrid)") == "hybrid"
            assert normalize_funding_type("Fully Funded Tuition + Stipend") == "fully_funded"
            assert parse_deadline_iso("Apply by 15 October 2026") == "2026-10-15"

            # Source Registry scale verification (100+ jobs, 70+ tasks)
            src_counts = SOURCE_REGISTRY.count_by_category()
            assert src_counts.get("jobs", 0) >= 100, f"Expected >=100 job sources, got {src_counts}"
            assert src_counts.get("tasks", 0) >= 70, f"Expected >=70 task feeds, got {src_counts}"

            # Circuit breaker quarantine & reset verification
            reg_test = SourceRegistry(fail_threshold=2, quarantine_seconds=60.0)
            reg_test.register(SourceDescriptor("test_dead", "Dead Source", "jobs", "rss_atom", "https://dead.invalid"))
            assert reg_test.is_available("test_dead") is True
            reg_test.record_failure("test_dead", "timeout 1")
            assert reg_test.is_available("test_dead") is True
            reg_test.record_failure("test_dead", "timeout 2")
            assert reg_test.is_available("test_dead") is False  # quarantined!
            items_q, err_q = reg_test.run_source("test_dead", lambda: ["should_not_run"])
            assert items_q == [] and "quarantined" in err_q
            reg_test.reset_circuit("test_dead")
            assert reg_test.is_available("test_dead") is True

            # Conditional ETag cache verification
            hc = ConditionalHTTPCache(fresh_ttl_sec=60.0)
            hc.put("https://example.com/feed.json", 200, "https://example.com/feed.json", '{"ok":1}', etag='"abc"', last_modified="Mon, 01 Jan 2026 00:00:00 GMT")
            assert hc.get_validators("https://example.com/feed.json")["If-None-Match"] == '"abc"'
            assert hc.get_fresh("https://example.com/feed.json")[2] == '{"ok":1}'

            # Non-tech CV parsing (Accountant / Legal) & explainable match breakdowns
            acc_cv = analyze_cv_text("Fatima Noor - fatima@example.com - ACCA Accountant with IFRS, QuickBooks, Audit, Taxation, Financial Modeling & Excel")
            assert "ifrs" in acc_cv["skills"] and "acca" in acc_cv["skills"] and "accountant" in acc_cv["inferred_roles"]
            curated_grants, _ = discover_grants(include_live_apis=False)
            assert len(curated_grants) >= 20
            scored_grants = score_grants_against_profile(curated_grants[:5], state["profile"], acc_cv)
            assert "match_breakdown" in scored_grants[0]
            scored_sch = score_scholarships_against_profile(state["scholarships"], state["profile"], acc_cv)
            assert isinstance(scored_sch, list)
            scored_t = score_tasks_against_cv(state["tasks"], acc_cv)
            assert isinstance(scored_t, list)

            # Citation grounding check catches fabricated quotes & passes verified OpenAlex titles
            ok_c, bad_c = verify_email_citations('I loved your paper "Verified Real Paper Title 2025".', [{"title": "Verified Real Paper Title 2025"}])
            assert ok_c and not bad_c
            ok_fake, bad_fake = verify_email_citations('I loved your paper "Hallucinated Fake Paper Title 2025".', [{"title": "Verified Real Paper Title 2025"}])
            assert not ok_fake and len(bad_fake) == 1

            # New REST endpoints: POST /api/scan-grants, GET /api/sources/health, POST /api/jobs/run + GET /api/jobs/run/<id>
            g_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/scan-grants",
                data=json.dumps({"include_live_apis": False}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Session-Token": admin_token, "X-CSRF-Token": admin_csrf},
                method="POST",
            )
            with urllib.request.urlopen(g_req, timeout=5) as resp:
                g_data = json.loads(resp.read().decode("utf-8"))
                assert g_data["ok"] is True and g_data["found"] >= 20

            h_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/sources/health",
                headers={"X-Session-Token": admin_token},
                method="GET",
            )
            with urllib.request.urlopen(h_req, timeout=5) as resp:
                h_data = json.loads(resp.read().decode("utf-8"))
                assert h_data["ok"] is True and h_data["total_sources"] >= 180 and "sources" in h_data

            run_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/jobs/run",
                data=json.dumps({"kind": "grants", "include_live": False}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Session-Token": admin_token, "X-CSRF-Token": admin_csrf},
                method="POST",
            )
            with urllib.request.urlopen(run_req, timeout=5) as resp:
                assert resp.status == 202
                r_data = json.loads(resp.read().decode("utf-8"))
                run_id = r_data["run_id"]
                assert run_id.startswith("run_")

            # Poll async run until completed
            import time as _time
            done_run = None
            for _ in range(30):
                p_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/jobs/run/{run_id}",
                    headers={"X-Session-Token": admin_token},
                    method="GET",
                )
                with urllib.request.urlopen(p_req, timeout=5) as resp:
                    done_run = json.loads(resp.read().decode("utf-8"))["run"]
                    if done_run["status"] in ("completed", "failed"):
                        break
                _time.sleep(0.1)
            assert done_run and done_run["status"] == "completed" and done_run["items_found"] >= 20

            # Conferences & Seminars endpoint + DB persistence + Match Breakdown check
            c_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/scan-conferences",
                data=json.dumps({"include_live": False}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Session-Token": admin_token, "X-CSRF-Token": admin_csrf},
                method="POST",
            )
            with urllib.request.urlopen(c_req, timeout=5) as resp:
                c_data = json.loads(resp.read().decode("utf-8"))
                assert c_data["ok"] is True and c_data["found"] >= 25
                assert len(c_data["state"]["conferences"]) >= 25
                assert "match_breakdown" in c_data["state"]["conferences"][0]
        finally:
            srv.shutdown()
            srv.server_close()
            web_app.DB_PATH = orig_db
            web_app.LOGIN_LIMITER._buckets.clear()

    print("ALL UNIVERSITY BOT & WEB UI TESTS PASSED!")


if __name__ == "__main__":
    run_tests()
