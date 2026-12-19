#!/usr/bin/env python3
"""Apply-for-Universities Bot — Worldwide Engineering & Medical Scholarships,
OpenAlex Professor Research Matcher + Custom Email Writer, and Safe Form Auto-Filler.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from uni_bot.email_writer import (
    draft_custom_professor_email,
    export_eml_draft,
    send_or_save_eml_safe,
)
from uni_bot.form_filler import launch_assisted_autofill
from uni_bot.jobs import discover_jobs
from uni_bot.professors import find_matching_professors
from uni_bot.reporter import generate_dashboard_html, generate_markdown_report
from uni_bot.scholarships import discover_scholarships
from uni_bot.storage import UniversityBotStore

PROFILE_PATH = BASE_DIR / "profile.json"
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
DRAFTS_DIR = BASE_DIR / "drafts" / "emails"
DB_PATH = DATA_DIR / "university_bot.db"
DASHBOARD_HTML = REPORTS_DIR / "dashboard.html"
REPORT_MD = REPORTS_DIR / "latest_report.md"


def _safe_print(text: str) -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", errors="replace").decode("ascii"), flush=True)


def load_profile(path: Path = PROFILE_PATH) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Profile not found at {path}. Run: bot.py setup-profile")
    return json.loads(path.read_text(encoding="utf-8"))


def _rebuild_reports(store: UniversityBotStore, profile: dict) -> tuple[Path, Path]:
    scholarships, professors = store.load_all()
    stats = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    html_out = generate_dashboard_html(
        scholarships, professors, profile, stats=stats, output_path=DASHBOARD_HTML
    )
    md_out = generate_markdown_report(
        scholarships, professors, stats=stats, output_path=REPORT_MD
    )
    return html_out, md_out


def cmd_scan(args: argparse.Namespace) -> int:
    profile = load_profile()
    targets = profile.get("targets", {})
    fields = args.fields or targets.get("fields") or ["engineering", "medical"]
    degrees = args.degrees or targets.get("degrees") or ["bachelors", "masters", "phd", "medical_fellowship"]
    regions = args.regions or []
    topics = args.topics or targets.get("research_topics") or ["biomedical AI", "robotics"]
    countries = args.countries or targets.get("countries_iso2") or []

    _safe_print("=== Apply-for-Universities Bot (Full Worldwide Scan) ===")
    _safe_print(f"[1/4] Scanning Engineering & Medical scholarships ({', '.join(fields)})...")
    scholarships, sch_errs = discover_scholarships(
        fields=fields,
        degrees=degrees,
        regions=regions,
        check_live=not args.no_live_check,
        include_live_news=True,
    )
    _safe_print(f"      Found {len(scholarships)} verified & live scholarships.")

    _safe_print(f"[2/4] Finding matching professors & recent papers via OpenAlex ({len(topics)} topics)...")
    professors, prof_errs = find_matching_professors(
        topics=topics,
        countries_iso2=countries,
        max_per_topic=args.max_profs_per_topic,
    )
    _safe_print(f"      Matched {len(professors)} active professors with recent publications.")

    _safe_print("[3/4] Writing custom research emails & exporting .eml drafts...")
    for prof in professors:
        subj, body, gmail_url = draft_custom_professor_email(prof, profile)
        prof.email_subject = subj
        prof.email_body = body
        prof.gmail_compose_url = gmail_url
        eml_file = export_eml_draft(prof, profile, DRAFTS_DIR)
        prof.eml_path = str(eml_file)

    store = UniversityBotStore(DB_PATH)
    saved_sch, new_sch = store.upsert_scholarships(scholarships)
    saved_prof, new_prof = store.upsert_professors(professors)

    _safe_print("[4/4] Building 3-tab HTML Command Center & Markdown Digest...")
    html_out, md_out = _rebuild_reports(store, profile)

    _safe_print("")
    _safe_print(f"Scholarships saved: {len(saved_sch)} ({new_sch} new)")
    _safe_print(f"Professors matched: {len(saved_prof)} ({new_prof} new) — .eml drafts in {DRAFTS_DIR}")
    _safe_print("-" * 80)
    for idx, p in enumerate(saved_prof[:6], start=1):
        paper = p.recent_papers[0]["title"][:75] if p.recent_papers else ""
        _safe_print(f" {idx}. Prof. {p.name} ({p.institution}, {p.country_name}) | h-index: {p.h_index}")
        if paper:
            _safe_print(f"    Paper: {paper}")
    _safe_print("-" * 80)
    _safe_print(f"Interactive Dashboard: {html_out}")
    _safe_print(f"Markdown Report      : {md_out}")

    all_errs = sch_errs + prof_errs
    if all_errs:
        _safe_print(f"Non-fatal warnings ({len(all_errs)}): {all_errs[0]}")

    if args.open:
        webbrowser.open(html_out.as_uri())
    return 0


def cmd_scholarships(args: argparse.Namespace) -> int:
    profile = load_profile()
    items, errs = discover_scholarships(
        fields=args.fields,
        degrees=args.degrees,
        regions=args.regions,
        check_live=not args.no_live_check,
        include_live_news=True,
    )
    store = UniversityBotStore(DB_PATH)
    saved, new_cnt = store.upsert_scholarships(items)
    html_out, _ = _rebuild_reports(store, profile)
    _safe_print(f"Found {len(saved)} scholarships ({new_cnt} new). Dashboard updated: {html_out}")
    for idx, s in enumerate(saved[:12], start=1):
        _safe_print(f"{idx:2d}. [{s.country}] {s.title} ({', '.join(s.fields)})")
        _safe_print(f"    {s.url}")
    if errs:
        _safe_print(f"Warnings: {len(errs)}")
    if args.open:
        webbrowser.open(html_out.as_uri())
    return 0


def cmd_professors(args: argparse.Namespace) -> int:
    profile = load_profile()
    topics = args.topics or profile.get("targets", {}).get("research_topics") or ["machine learning"]
    countries = args.countries or profile.get("targets", {}).get("countries_iso2") or []

    profs, errs = find_matching_professors(
        topics=topics,
        countries_iso2=countries,
        max_per_topic=args.max_per_topic,
    )
    for prof in profs:
        subj, body, gmail_url = draft_custom_professor_email(prof, profile)
        prof.email_subject = subj
        prof.email_body = body
        prof.gmail_compose_url = gmail_url
        prof.eml_path = str(export_eml_draft(prof, profile, DRAFTS_DIR))

    store = UniversityBotStore(DB_PATH)
    saved, new_cnt = store.upsert_professors(profs)
    html_out, _ = _rebuild_reports(store, profile)
    _safe_print(f"Matched {len(saved)} professors ({new_cnt} new). .eml drafts saved in {DRAFTS_DIR}")
    for idx, p in enumerate(saved[:10], start=1):
        _safe_print(f"{idx:2d}. Prof. {p.name} — {p.institution} ({p.country_name}) [h={p.h_index}]")
        _safe_print(f"    Subject: {p.email_subject}")
        _safe_print(f"    Draft  : {p.eml_path}")
    if errs:
        _safe_print(f"Warnings: {errs}")
    if args.open:
        webbrowser.open(html_out.as_uri())
    return 0


def cmd_jobs(args: argparse.Namespace) -> int:
    items, errs = discover_jobs(
        keywords=args.keywords,
        tracks=args.tracks,
        remote_only=args.remote_only,
    )
    store = UniversityBotStore(DB_PATH)
    saved, new_cnt = store.upsert_jobs(items)
    _safe_print(f"Found {len(saved)} live jobs ({new_cnt} new).")
    for idx, j in enumerate(saved[:12], start=1):
        _safe_print(f"{idx:2d}. [{j.track.upper():10s} | {j.location}] {j.title} — {j.company} ({j.salary})")
        _safe_print(f"    {j.url}")
    if errs:
        _safe_print(f"Warnings: {errs}")
    return 0


def cmd_autofill(args: argparse.Namespace) -> int:
    profile = load_profile()
    snippet_path = REPORTS_DIR / "autofill_snippet.js"
    msg = launch_assisted_autofill(args.url, profile, snippet_path)
    _safe_print(msg)
    return 0


def cmd_send_email(args: argparse.Namespace) -> int:
    profile = load_profile()
    eml_path = Path(args.eml)
    if not eml_path.is_file():
        _safe_print(f"Draft file not found: {eml_path}")
        return 1

    _safe_print("=== Email Preview ===")
    _safe_print(eml_path.read_text(encoding="utf-8", errors="replace")[:1500])
    _safe_print("=====================")
    _safe_print(f"Mode     : {args.mode.upper()}")
    _safe_print(f"Recipient: {args.to or '(draft without recipient)'}")

    if not args.confirm:
        _safe_print("\nDRY RUN ONLY (nothing sent). Add --confirm to actually save to Drafts or send.")
        return 0

    result = send_or_save_eml_safe(eml_path, args.to, profile, mode=args.mode)
    _safe_print(result)
    return 0


def cmd_setup_profile(_: argparse.Namespace) -> int:
    profile = load_profile() if PROFILE_PATH.exists() else {}
    p = profile.setdefault("personal", {})
    a = profile.setdefault("academics", {})
    t = profile.setdefault("targets", {})
    r = profile.setdefault("research_profile", {})
    d = profile.setdefault("documents", {})

    def ask(label: str, current: str) -> str:
        val = input(f"{label} [{current}]: ").strip()
        return val if val else current

    _safe_print("=== Interactive Student Profile Setup (Press Enter to keep current value) ===")
    p["first_name"] = ask("First Name", p.get("first_name", ""))
    p["last_name"] = ask("Last Name", p.get("last_name", ""))
    p["email"] = ask("Email", p.get("email", ""))
    p["phone"] = ask("Phone", p.get("phone", ""))
    p["nationality"] = ask("Nationality", p.get("nationality", ""))
    p["country_of_residence"] = ask("Country of Residence", p.get("country_of_residence", ""))
    a["current_degree"] = ask("Current/Completed Degree", a.get("current_degree", ""))
    a["university"] = ask("Current University", a.get("university", ""))
    a["gpa"] = ask("GPA", a.get("gpa", ""))
    a["english_score"] = ask("IELTS/TOEFL Score", a.get("english_score", ""))
    topics_raw = ask("Research Topics (comma-separated)", ", ".join(t.get("research_topics") or []))
    t["research_topics"] = [x.strip() for x in topics_raw.split(",") if x.strip()]
    r["key_skills"] = ask("Key Skills", r.get("key_skills", ""))
    r["notable_project"] = ask("Notable Research Project", r.get("notable_project", ""))
    d["cv_path"] = ask("Full path to CV PDF (optional)", d.get("cv_path", ""))

    PROFILE_PATH.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    _safe_print(f"\nSaved updated profile to: {PROFILE_PATH}")
    return 0


def cmd_track(args: argparse.Namespace) -> int:
    store = UniversityBotStore(DB_PATH)
    updated = store.update_status(args.kind, args.name, args.status)
    _safe_print(f"Updated {updated} {args.kind}(s) matching '{args.name}' -> status='{args.status}'.")
    if updated and PROFILE_PATH.exists():
        _rebuild_reports(store, load_profile())
    return 0


def cmd_reset(_: argparse.Namespace) -> int:
    UniversityBotStore(DB_PATH).reset()
    _safe_print("Cleared local university bot database.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bot.py",
        description="Worldwide Engineering & Medical Scholarship, Professor Email & Safe Form-Autofill Bot.",
    )
    sub = parser.add_subparsers(dest="command")

    p_scan = sub.add_parser("scan", help="Full scan: scholarships + matching professors + custom emails + dashboard")
    p_scan.add_argument("--fields", nargs="+", choices=["engineering", "medical"])
    p_scan.add_argument("--degrees", nargs="+", choices=["bachelors", "masters", "phd", "medical_fellowship"])
    p_scan.add_argument("--regions", nargs="+")
    p_scan.add_argument("--topics", nargs="+", help="Research topics for OpenAlex professor search")
    p_scan.add_argument("--countries", nargs="+", help="ISO-2 country codes e.g. DE GB US CA AU JP")
    p_scan.add_argument("--max-profs-per-topic", type=int, default=6)
    p_scan.add_argument("--no-live-check", action="store_true")
    p_scan.add_argument("--open", action="store_true", help="Open HTML dashboard in browser")
    p_scan.set_defaults(func=cmd_scan)

    p_sch = sub.add_parser("scholarships", help="Search Engineering & Medical scholarships only")
    p_sch.add_argument("--fields", nargs="+", choices=["engineering", "medical"])
    p_sch.add_argument("--degrees", nargs="+", choices=["bachelors", "masters", "phd", "medical_fellowship"])
    p_sch.add_argument("--regions", nargs="+")
    p_sch.add_argument("--no-live-check", action="store_true")
    p_sch.add_argument("--open", action="store_true")
    p_sch.set_defaults(func=cmd_scholarships)

    p_prof = sub.add_parser("professors", help="Find professors with matching research & draft custom emails")
    p_prof.add_argument("--topics", nargs="+", required=True, help='One or more topics e.g. "cardiac MRI" "robotics"')
    p_prof.add_argument("--countries", nargs="+", help="ISO-2 country codes e.g. DE GB US CA AU JP")
    p_prof.add_argument("--max-per-topic", type=int, default=8)
    p_prof.add_argument("--open", action="store_true")
    p_prof.set_defaults(func=cmd_professors)

    p_jobs = sub.add_parser("jobs", help="Search live Engineering, Medical, Research & Internship jobs")
    p_jobs.add_argument("--keywords", nargs="+", help="Optional keywords e.g. python biomedical clinical")
    p_jobs.add_argument("--tracks", nargs="+", choices=["engineering", "medical", "research", "internship"])
    p_jobs.add_argument("--remote-only", action="store_true")
    p_jobs.set_defaults(func=cmd_jobs)

    p_auto = sub.add_parser("autofill", help="Safely autofill an application form URL from profile.json (never auto-submits)")
    p_auto.add_argument("url", help="University or scholarship application portal URL")
    p_auto.set_defaults(func=cmd_autofill)

    p_send = sub.add_parser("send-email", help="Preview, save to Gmail Drafts, or send a drafted .eml file")
    p_send.add_argument("eml", help="Path to drafted .eml file")
    p_send.add_argument("--to", default="", help="Verified official professor email address")
    p_send.add_argument("--mode", choices=["draft", "send"], default="draft")
    p_send.add_argument("--confirm", action="store_true", help="Required to execute (otherwise dry-run preview)")
    p_send.set_defaults(func=cmd_send_email)

    p_prof_setup = sub.add_parser("setup-profile", help="Interactive wizard to fill your profile.json")
    p_prof_setup.set_defaults(func=cmd_setup_profile)

    p_track = sub.add_parser("track", help="Update application/outreach status in tracker")
    p_track.add_argument("kind", choices=["scholarship", "professor"])
    p_track.add_argument("name", help="Substring of scholarship title or professor name")
    p_track.add_argument("status", choices=["saved", "in_progress", "applied", "drafted", "emailed", "replied", "accepted"])
    p_track.set_defaults(func=cmd_track)

    p_reset = sub.add_parser("reset", help="Clear local SQLite history")
    p_reset.set_defaults(func=cmd_reset)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw = sys.argv[1:] if argv is None else argv
    if not raw or raw[0].startswith("-"):
        if "-h" not in raw and "--help" not in raw:
            raw = ["scan"] + raw
    args = parser.parse_args(raw)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
