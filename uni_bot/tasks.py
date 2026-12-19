"""Live Task-Based Work, Paid Contests, Bounties, Freelance Projects & Micro-Tasks Engine.

Extracts live paid task-based opportunities from 22+ real-time websites & APIs:
1.  Freelancer.com Live Active Projects API (multi-category fixed & hourly tasks)
2.  Freelancer.com Live Guaranteed Contests API (design, logo, social media, writing)
3.  Bugcrowd Live Bug Bounty Engagements JSON
4.  Devpost Open Cash-Prize Challenges API
5.  GitHub Official Bounties, Algora `/bounty` & `label:reward` Issues
6.  Hacker News Direct Freelance & Project Client Requests
7.  RemoteOK Freelance / Contract / Social / Design Gigs
8.  Remotive Freelance / Writing / Marketing Gigs
9.  Jobicy Contract & Freelance Tasks
10. Himalayas Contract & Remote Tasks
11. Working Nomads Contract & Content Gigs
12. We Work Remotely Gigs (All, Marketing, Design)
13. Real Work From Anywhere Worldwide Tasks
14. RemoteFirstJobs Contract Gigs
15. Jobspresso Freelance & Content Gigs
16. RemoteWorkHub Remote Gigs
17. NoDesk Remote Gigs
18. Authentic Jobs Creative & Design Gigs
19. CryptocurrencyJobs Bounties, Community & Dev Tasks
20. WordPress Official Jobs & Freelance Projects
21. BerlinStartupJobs Working Student & Freelance Tasks
22. Arbeitnow & Landing.jobs EU Contract / Part-Time Tasks
+ 16 Verified Global Task-Based Platforms (Superteam Earn, Algora, Outlier, DataAnnotation, Mercor, uTest, UserTesting, Prolific, CrowdGen, Contra, Alignerr, Mindrift, Clickworker, Testbirds, Respondent, Upwork).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import re
import urllib.parse
import xml.etree.ElementTree as ET

from uni_bot.http_client import fetch_json, fetch_raw, normalize_date_iso, strip_html
from uni_bot.models import TaskLead
from uni_bot.sources import (
    SOURCE_REGISTRY,
    SourceDescriptor,
    fetch_cached_json,
    fetch_cached_raw,
)
from uni_bot.taxonomy import classify_work_discipline, expand_multilingual_query

_MONEY_RE = re.compile(
    r"(\$\s?\d[\d,]*(?:\.\d+)?\s?(?:k|K)?(?:\s?[-–]\s?\$?\d[\d,]*(?:\.\d+)?\s?(?:k|K)?)?(?:\s?/\s?(?:hr|hour|task|test|project|mo|month))?)",
    re.IGNORECASE,
)

_SCAM_OR_NOISE_RE = re.compile(
    r"\b(bot[- ]?trap|micro[- ]?treasury|micro[- ]?usdc|benchmark\s+arena|unpaid|equity\s+only|"
    r"commission\s+only|whatsapp\s+task|telegram\s+only|upfront\s+fee|for\s+hire|willing\s+to\s+relocate\s*:)\b",
    re.IGNORECASE,
)

_TASK_GIG_SIGNALS = (
    "freelance", "contract", "contractor", "part-time", "part time", "project-based",
    "gig", "bounty", "reviewer", "annotator", "evaluator", "tester", "rater",
    "copywriter", "content creator", "social media", "video editor", "designer",
    "consultant", "hourly", "per task", "short-term", "working student", "werkstudent",
    "writer", "community", "marketing", "qa", "editor", "wordpress",
    "assistant", "virtual assistant", "translation", "translator", "tutor", "teaching",
    "accounting", "bookkeeping", "data entry", "excel", "voice", "audio", "transcription",
    "legal", "architecture", "cad", "3d", "research", "admin", "support", "sales",
    "finance", "coaching", "photography", "music", "fixed", "deliverable", "remote",
)

# 16 Legitimate, verified global task-based & per-deliverable work platforms
VERIFIED_TASK_PLATFORMS: list[dict] = [
    {
        "title": "Superteam Earn — Paid Content, Social Media, Design & Dev Bounties",
        "url": "https://earn.superteam.fun/",
        "platform": "Superteam Earn",
        "category": "content_social",
        "payout": "$100–$3,000+ per task/bounty",
        "location": "Worldwide / Remote",
        "summary": "Open global bounty board paying per completed task across social media threads, video editing, UI/UX design, marketing campaigns, and web dev.",
    },
    {
        "title": "Algora Bounties — Paid Open-Source Coding & AI Feature Tasks",
        "url": "https://algora.io/bounties",
        "platform": "Algora",
        "category": "coding_bounty",
        "payout": "$100–$10,000+ per merged PR",
        "location": "Worldwide / Remote",
        "summary": "Pick any open coding/AI/frontend task, submit a pull request, and get paid directly per merged deliverable — no long interviews required.",
    },
    {
        "title": "Outlier AI — Paid Remote AI Training, Coding, Writing & Medical Tasks",
        "url": "https://outlier.ai/",
        "platform": "Outlier AI (Scale)",
        "category": "ai_microtask",
        "payout": "$15–$50+/hr (paid per task/hour)",
        "location": "Worldwide / Remote",
        "summary": "Flexible task-based work training and evaluating AI models across writing, social content, software engineering, math, and medical/healthcare domains.",
    },
    {
        "title": "DataAnnotation.tech — Paid Per-Task AI Evaluation, Coding & Content",
        "url": "https://www.dataannotation.tech/",
        "platform": "DataAnnotation",
        "category": "ai_microtask",
        "payout": "$20–$45+/hr (flexible tasks)",
        "location": "Remote (check country availability)",
        "summary": "Work on your own schedule rating AI responses, writing prompts, fact-checking, or solving coding/STEM tasks.",
    },
    {
        "title": "Mercor — Short-Term Remote Expert & AI Evaluation Contracts",
        "url": "https://mercor.com/",
        "platform": "Mercor",
        "category": "ai_microtask",
        "payout": "$30–$120+/hr (project & task-based)",
        "location": "Worldwide / Remote",
        "summary": "High-paying flexible remote project tasks for engineers, medical doctors/researchers, marketers, and domain specialists.",
    },
    {
        "title": "uTest (Applause) — Paid Per-Bug & App QA Testing Tasks",
        "url": "https://www.utest.com/",
        "platform": "uTest",
        "category": "qa_testing",
        "payout": "$10–$100+ per test cycle & valid bug",
        "location": "Worldwide / Remote",
        "summary": "Test real websites, mobile apps, and payment flows from home and get paid per completed test case and bug report.",
    },
    {
        "title": "UserTesting — Paid Website & App UX Feedback Tasks",
        "url": "https://www.usertesting.com/get-paid-to-test",
        "platform": "UserTesting",
        "category": "qa_testing",
        "payout": "$10 per 15-min test · $30–$60 live interviews",
        "location": "Global / Remote",
        "summary": "Record short screen + voice feedback while testing websites and apps — paid per completed test via PayPal.",
    },
    {
        "title": "Prolific — Paid Academic & Research Micro-Tasks",
        "url": "https://www.prolific.com/participants",
        "platform": "Prolific",
        "category": "ai_microtask",
        "payout": "$8–$20+/hr equivalent per study",
        "location": "Remote (35+ countries)",
        "summary": "Transparent, fair-pay academic studies, AI comparison tasks, and short research questionnaires from top universities.",
    },
    {
        "title": "CrowdGen (Appen) — Global Remote AI Data & Search Evaluation Tasks",
        "url": "https://crowdgen.com/",
        "platform": "CrowdGen / Appen",
        "category": "ai_microtask",
        "payout": "Per-task / hourly project rates",
        "location": "Worldwide / Remote (170+ countries)",
        "summary": "Flexible micro-tasks including social media ad rating, search relevance evaluation, transcription, and multilingual AI datasets.",
    },
    {
        "title": "Contra — Commission-Free Freelance Projects & Tasks",
        "url": "https://contra.com/discover/jobs",
        "platform": "Contra",
        "category": "freelance_gig",
        "payout": "Keep 100% of project payout (0% freelancer fees)",
        "location": "Worldwide / Remote",
        "summary": "Direct project-based tasks for social media managers, designers, video editors, marketers, and web/AI engineers.",
    },
    {
        "title": "Alignerr — High-Paying AI Training Tasks (Coding, Medical, Writing)",
        "url": "https://www.alignerr.com/",
        "platform": "Alignerr (Labelbox)",
        "category": "ai_microtask",
        "payout": "$25–$60+/hr per task/deliverable",
        "location": "Worldwide / Remote",
        "summary": "Flexible task-based work creating evaluation rubrics, code reviews, medical/scientific answers, and content for frontier AI models.",
    },
    {
        "title": "Mindrift (Toloka) — Remote AI Writing, Fact-Checking & STEM Tasks",
        "url": "https://mindrift.ai/",
        "platform": "Mindrift",
        "category": "ai_microtask",
        "payout": "Paid per approved task / project",
        "location": "Worldwide / Remote",
        "summary": "Global freelance AI tutor platform paying per completed writing, domain-expert, and editing task.",
    },
    {
        "title": "Clickworker — Worldwide Micro-Tasks, Writing & AI Data Collection",
        "url": "https://www.clickworker.com/clickworker/",
        "platform": "Clickworker",
        "category": "ai_microtask",
        "payout": "Per completed micro-task (PayPal / Payoneer)",
        "location": "Worldwide / Remote",
        "summary": "No-barrier global micro-task platform for text creation, categorization, web research, and short AI data jobs.",
    },
    {
        "title": "Testbirds — Paid Crowdtesting Tasks for Websites & Mobile Apps",
        "url": "https://nest.testbirds.com/",
        "platform": "Testbirds",
        "category": "qa_testing",
        "payout": "€10–€50+ per test cycle & bug report",
        "location": "Worldwide / Europe Remote",
        "summary": "Crowdtesting platform paying per usability report and verified bug found in real websites and mobile apps.",
    },
    {
        "title": "Respondent.io — High-Paying User Research & Feedback Tasks",
        "url": "https://www.respondent.io/respondents",
        "platform": "Respondent",
        "category": "qa_testing",
        "payout": "$50–$250 per 30–60 min study",
        "location": "Worldwide / Remote",
        "summary": "Get paid for short remote product feedback calls and surveys tailored to engineers, marketers, and healthcare professionals.",
    },
    {
        "title": "Upwork — Global Freelance Fixed-Price & Hourly Client Tasks (All Fields)",
        "url": "https://www.upwork.com/nx/search/jobs/?sort=recency",
        "platform": "Upwork",
        "category": "freelance_gig",
        "payout": "$25–$10,000+ per project",
        "location": "Worldwide / Remote",
        "summary": "Largest real-time freelance marketplace across EVERY field: virtual assistance, accounting, legal, translation, architecture, marketing, design, writing & tech.",
    },
    {
        "title": "Fiverr — Global All-Field Micro-Gigs & Deliverable Services",
        "url": "https://www.fiverr.com/",
        "platform": "Fiverr",
        "category": "freelance_gig",
        "payout": "$10–$5,000+ per deliverable",
        "location": "Worldwide / Remote",
        "summary": "Sell and accept fixed-price tasks in 700+ fields: voice-over, translation, bookkeeping, architecture, tutoring, resume writing, video editing, music & business.",
    },
    {
        "title": "PeoplePerHour — Worldwide Hourly & Fixed-Price Client Tasks",
        "url": "https://www.peopleperhour.com/freelance-jobs",
        "platform": "PeoplePerHour",
        "category": "business_admin",
        "payout": "£15–£2,500+ per project",
        "location": "Worldwide / Remote",
        "summary": "Live client tasks across business support, finance, legal, admin, translation, marketing, design, and engineering.",
    },
    {
        "title": "Guru — All-Industry Remote Freelance & Consulting Projects",
        "url": "https://www.guru.com/d/jobs/",
        "platform": "Guru",
        "category": "business_admin",
        "payout": "Fixed or hourly (SafePay escrow)",
        "location": "Worldwide / Remote",
        "summary": "Global project board covering Admin & Secretarial, Engineering & Architecture, Business & Finance, Legal, Education, Sales, Writing & Tech.",
    },
    {
        "title": "Preply — Global Online Tutoring & Language Teaching Tasks",
        "url": "https://preply.com/en/teach",
        "platform": "Preply",
        "category": "translation_writing",
        "payout": "$10–$60+/hr per lesson",
        "location": "Worldwide / Remote",
        "summary": "Teach languages, math, science, music, test prep, or business skills to students worldwide on your own schedule.",
    },
    {
        "title": "ProZ.com — Worldwide Translation, Subtitling & Interpreting Jobs",
        "url": "https://www.proz.com/translation-jobs",
        "platform": "ProZ",
        "category": "translation_writing",
        "payout": "Per-word / per-minute project rates",
        "location": "Worldwide / Remote",
        "summary": "Largest global marketplace for translators, interpreters, localizers, and subtitle editors across 100+ languages.",
    },
    {
        "title": "Rev — Paid Audio Transcription, Captioning & Subtitling Tasks",
        "url": "https://www.rev.com/freelancers",
        "platform": "Rev",
        "category": "translation_writing",
        "payout": "$0.30–$3.00+ per audio/video minute",
        "location": "Remote (global eligible countries)",
        "summary": "Pick individual audio/video files to transcribe, caption, or translate on demand with weekly PayPal payouts.",
    },
    {
        "title": "TaskRabbit — Local In-Person Everyday Tasks, Handyman & Errands",
        "url": "https://www.taskrabbit.com/become-a-tasker",
        "platform": "TaskRabbit",
        "category": "business_admin",
        "payout": "$25–$100+/hr per completed task",
        "location": "US, UK, Canada, Europe",
        "summary": "Get paid per completed real-world task including furniture assembly, moving, delivery, cleaning, electrical/handyman, and personal assistant work.",
    },
    {
        "title": "Belay / Time Etc — Remote Virtual Assistant, Bookkeeping & Admin Tasks",
        "url": "https://www.timeetc.com/be-a-virtual-assistant/",
        "platform": "Time Etc",
        "category": "business_admin",
        "payout": "$17–$35+/hr flexible client tasks",
        "payout_model": "hourly",
        "trust_note": "Vetted recurring client billing",
        "location": "Remote",
        "summary": "Flexible task-based executive assistance, inbox/calendar management, bookkeeping, travel coordination, and operations support.",
    },
    {
        "title": "Toptal — Elite Freelance Finance, Design, Product & Engineering Projects",
        "url": "https://www.toptal.com/freelance-jobs",
        "platform": "Toptal",
        "category": "freelance_gig",
        "payout": "$60–$180+/hr vetted contracts",
        "payout_model": "hourly_contract",
        "trust_note": "Direct enterprise billing protection",
        "location": "Worldwide / Remote",
        "summary": "High-rate remote consulting & project tasks for senior finance experts, project managers, designers, and engineers.",
    },
    {
        "title": "99designs — Guaranteed Brand, Logo, Packaging & Book Cover Contests",
        "url": "https://99designs.com/contests",
        "platform": "99designs",
        "category": "content_social",
        "payout": "$299–$1,500+ guaranteed prize",
        "payout_model": "contest_prize",
        "trust_note": "Pre-funded escrow contest prizes",
        "location": "Worldwide / Remote",
        "summary": "Submit designs directly to prepaid client contests for logos, packaging, book covers, web UI, and illustration.",
    },
    {
        "title": "Testlio — Managed Mobile & Web QA Testing Freelance Cycles",
        "url": "https://testlio.com/for-testers/",
        "platform": "Testlio",
        "category": "qa_testing",
        "payout": "$18–$40+/hr per test run",
        "payout_model": "hourly_test_cycle",
        "trust_note": "Paid for time & test runs (not only bugs)",
        "location": "Worldwide / Remote (150+ countries)",
        "summary": "Flexible freelance QA testing cycles for top consumer apps, streaming services, and fintech platforms.",
    },
    {
        "title": "Userlytics — Paid Website, App & Prototype Usability Tests",
        "url": "https://www.userlytics.com/user-testing-panel/",
        "platform": "Userlytics",
        "category": "qa_testing",
        "payout": "$5–$90 per 10–30 min test",
        "payout_model": "per_task",
        "trust_note": "Weekly PayPal payouts",
        "location": "Worldwide / Remote",
        "summary": "Record short usability feedback sessions on websites, prototypes, and commercials from desktop or mobile.",
    },
    {
        "title": "Gengo — Global Human Translation Micro-Tasks (70+ Language Pairs)",
        "url": "https://gengo.com/translators/",
        "platform": "Gengo",
        "category": "translation_writing",
        "payout": "$0.03–$0.12+ per word",
        "payout_model": "per_word",
        "trust_note": "Instant job queue, no bidding required",
        "location": "Worldwide / Remote",
        "summary": "Pick short translation and localization tasks on demand across business, e-commerce, travel, and technical texts.",
    },
    {
        "title": "TranscribeMe — Short Audio Clip Transcription & Accent Tasks",
        "url": "https://www.transcribeme.com/jobs/",
        "platform": "TranscribeMe",
        "category": "translation_writing",
        "payout": "$15–$22+ per audio hour",
        "payout_model": "per_audio_min",
        "trust_note": "Micro 2–4 min clips, PayPal weekly",
        "location": "Worldwide / Remote",
        "summary": "Transcribe bite-sized 2–4 minute audio segments for medical, legal, and AI speech teams on your own schedule.",
    },
    {
        "title": "Wyzant / Superprof — Paid 1-on-1 Tutoring Across 300+ Subjects",
        "url": "https://www.superprof.com/become-a-teacher/",
        "platform": "Superprof",
        "category": "translation_writing",
        "payout": "$15–$80+/hr set your own rate",
        "payout_model": "per_lesson",
        "trust_note": "Direct student booking (online or local)",
        "location": "Worldwide / 40+ countries",
        "summary": "Offer paid lessons in languages, math, accounting, music, cooking, fitness, law, medicine, or coding.",
    },
    {
        "title": "Kolabtree — Paid Freelance Scientific, Medical & PhD Consulting Tasks",
        "url": "https://www.kolabtree.com/projects",
        "platform": "Kolabtree",
        "category": "business_admin",
        "payout": "$100–$5,000+ per research project",
        "payout_model": "milestone_escrow",
        "trust_note": "Verified academic & biotech client escrow",
        "location": "Worldwide / Remote",
        "summary": "On-demand scientific consulting, statistical analysis, medical writing, grant writing, and literature reviews.",
    },
]


def _extract_payout(text: str, fallback: str = "Per-task / See listing") -> str:
    for m in _MONEY_RE.finditer(text or ""):
        val = m.group(1).strip()
        num_m = re.search(r"\d[\d,]*(?:\.\d+)?", val)
        if num_m:
            try:
                num = float(num_m.group(0).replace(",", ""))
                if num < 10 and "k" not in val.lower() and "/hr" not in val.lower():
                    continue
            except ValueError:
                pass
        return val
    return fallback


def _classify_task_category(title: str, summary: str, default: str = "freelance_gig") -> str:
    low = f"{title} {summary}".lower()
    if any(k in low for k in ("bug bounty", "qa ", "tester", "testing", "bug report", "usability", "usertesting", "utest", "bugcrowd")):
        return "qa_testing"
    if any(k in low for k in ("bounty", "pull request", "github issue", "algora", "smart contract", "challenge", "hackathon")):
        return "coding_bounty"
    if any(k in low for k in ("annotat", "rater", "evaluat", "ai train", "data label", "content reviewer", "micro-task", "study")):
        return "ai_microtask"
    if any(k in low for k in ("translat", "transcrib", "caption", "subtitl", "proofread", "tutor", "teaching", "lesson", "voice over", "voiceover", "essay", "academic writing")):
        return "translation_writing"
    if any(k in low for k in ("virtual assistant", "accountant", "bookkeep", "excel", "data entry", "legal", "contract review", "admin", "customer support", "sales", "lead gen", "finance", "tax", "hr ", "recruiting", "logistics", "handyman", "errand", "architecture", "autocad")):
        return "business_admin"
    if any(k in low for k in ("social media", "copywrit", "content", "video edit", "marketing", "seo", "design", "logo", "tiktok", "instagram", "writer", "branding")):
        return "content_social"
    return default


def _scan_freelancer_active_projects(keywords: list[str]) -> list[TaskLead]:
    """Fetch real-time active fixed-price & hourly client tasks from Freelancer.com public API across ALL fields."""
    # Empty string fetches the live unfiltered global firehose of ALL newly posted tasks in every field!
    queries = list(keywords[:3]) if keywords else ["", "virtual assistant", "translation", "accounting", "social media", "design"]
    out: list[TaskLead] = []
    seen: set[str] = set()

    for q in queries:
        pdict: dict[str, object] = {"limit": 30 if (keywords or q == "") else 14, "compact": "true"}
        if q:
            pdict["query"] = q
        url = f"https://www.freelancer.com/api/projects/0.1/projects/active/?{urllib.parse.urlencode(pdict)}"
        try:
            data = fetch_json(url, timeout=9)
        except Exception:
            continue

        for proj in (data.get("result") or {}).get("projects") or []:
            pid = proj.get("id")
            seo_url = (proj.get("seo_url") or "").strip()
            if not pid or not seo_url:
                continue
            p_url = f"https://www.freelancer.com/projects/{seo_url.lstrip('/')}"
            if p_url in seen:
                continue
            title = strip_html(proj.get("title") or "")
            desc = strip_html(proj.get("preview_description") or "")[:340]
            if not title or _SCAM_OR_NOISE_RE.search(f"{title} {desc}"):
                continue
            seen.add(p_url)

            curr = proj.get("currency") or {}
            sign = curr.get("sign") or "$"
            code = curr.get("code") or "USD"
            budget = proj.get("budget") or {}
            bmin, bmax = budget.get("minimum"), budget.get("maximum")
            ptype = (proj.get("type") or "fixed").lower()
            suffix = "/hr" if ptype == "hourly" else " fixed"
            if bmin is not None and bmax is not None:
                payout = f"{sign}{int(bmin):,}–{sign}{int(bmax):,} {code}{suffix}"
            elif bmin is not None:
                payout = f"{sign}{int(bmin):,}+ {code}{suffix}"
            else:
                payout = f"{ptype.title()} project"

            out.append(
                TaskLead(
                    title=title,
                    url=p_url,
                    platform="Freelancer.com Projects",
                    category=_classify_task_category(title, desc, "freelance_gig"),
                    payout=payout,
                    location="Worldwide / Remote",
                    summary=desc or f"Active {ptype} client project on Freelancer.com.",
                    published_at=normalize_date_iso(proj.get("submitdate")),
                    match_score=86,
                )
            )
    return out


def _scan_freelancer_contests(keywords: list[str]) -> list[TaskLead]:
    """Fetch live guaranteed-prize design, social media, branding & writing contests from Freelancer.com."""
    params: dict[str, object] = {"limit": 30, "compact": "true"}
    if keywords:
        params["query"] = keywords[0]
    url = f"https://www.freelancer.com/api/contests/0.1/contests/active/?{urllib.parse.urlencode(params)}"
    try:
        data = fetch_json(url, timeout=9)
    except Exception:
        return []

    out: list[TaskLead] = []
    for c in (data.get("result") or {}).get("contests") or []:
        seo = (c.get("seo_url") or "").strip()
        title = strip_html(c.get("title") or "")
        if not seo or not title:
            continue
        desc = strip_html(c.get("description") or "")[:340]
        if _SCAM_OR_NOISE_RE.search(f"{title} {desc}"):
            continue
        curr = c.get("currency") or {}
        sign = curr.get("sign") or "$"
        code = curr.get("code") or "USD"
        prize = c.get("prize")
        ctype = (c.get("type") or "").title()
        payout = f"{sign}{int(prize):,} {code} ({ctype or 'Contest'} Prize)" if prize else "Cash Contest Prize"

        out.append(
            TaskLead(
                title=f"[Contest] {title}",
                url=f"https://www.freelancer.com/{seo.lstrip('/')}",
                platform="Freelancer Contests",
                category=_classify_task_category(title, desc, "content_social"),
                payout=payout,
                location="Worldwide / Remote",
                summary=desc or "Active paid design/content contest on Freelancer.com.",
                published_at=normalize_date_iso(c.get("time_submitted")),
                match_score=85,
            )
        )
    return out


def _scan_bugcrowd_bounties() -> list[TaskLead]:
    """Fetch live open Bugcrowd paid bug bounty & QA security programs."""
    try:
        data = fetch_json("https://bugcrowd.com/engagements.json?category=bug_bounty&page=1", timeout=9)
    except Exception:
        return []
    out: list[TaskLead] = []
    for eng in (data.get("engagements") or [])[:25]:
        name = strip_html(eng.get("name") or "")
        brief = (eng.get("briefUrl") or "").strip()
        if not name or not brief or eng.get("isDemo"):
            continue
        tagline = strip_html(eng.get("tagline") or "")[:300]
        reward = strip_html((eng.get("rewardSummary") or {}).get("summary") or "") or "Paid Bug Bounty"
        industry = strip_html(eng.get("industryName") or "Tech")
        out.append(
            TaskLead(
                title=f"[Bug Bounty] {name}",
                url=f"https://bugcrowd.com{brief}",
                platform="Bugcrowd Bounties",
                category="qa_testing",
                payout=reward,
                location="Worldwide / Remote",
                summary=f"[{industry}] {tagline}".strip(),
                published_at=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                match_score=83,
            )
        )
    return out


def _scan_github_bounties() -> list[TaskLead]:
    headers = {"Accept": "application/vnd.github+json"}
    out: list[TaskLead] = []
    seen: set[str] = set()

    queries = [
        'is:issue is:open label:"💎 Bounty"',
        'is:issue is:open label:bounty',
        'is:issue is:open label:reward',
        'is:issue is:open "/bounty"',
    ]
    for q in queries:
        params = urllib.parse.urlencode({"q": q, "sort": "created", "order": "desc", "per_page": 12})
        try:
            data = fetch_json(f"https://api.github.com/search/issues?{params}", headers=headers, timeout=9)
        except Exception:
            continue

        for issue in data.get("items", []):
            url = (issue.get("html_url") or "").strip()
            if not url or url in seen:
                continue
            title = strip_html(issue.get("title") or "")
            body = strip_html(issue.get("body") or "")[:360]
            labels = [lb.get("name", "") for lb in (issue.get("labels") or []) if isinstance(lb, dict)]
            has_bounty_sig = any(k in " ".join(labels).lower() for k in ("bounty", "reward", "paid")) or "/bounty" in body.lower()
            if not has_bounty_sig or _SCAM_OR_NOISE_RE.search(f"{title} {body}"):
                continue
            seen.add(url)
            repo_url = issue.get("repository_url") or ""
            repo_name = "/".join(repo_url.rstrip("/").split("/")[-2:]) if repo_url else "GitHub"
            payout = _extract_payout(f"{title} {' '.join(labels)} {body}", "Paid GitHub Bounty")
            out.append(
                TaskLead(
                    title=f"{title} ({repo_name})",
                    url=url,
                    platform="GitHub Bounties",
                    category="coding_bounty",
                    payout=payout,
                    location="Worldwide / Remote",
                    summary=f"Labels: {', '.join(labels[:4])}. {body}".strip(),
                    published_at=normalize_date_iso(issue.get("created_at")),
                    match_score=84 if "$" in payout else 75,
                )
            )
    return out


def _scan_hn_freelance_tasks() -> list[TaskLead]:
    cutoff = int(datetime.now(timezone.utc).timestamp()) - (21 * 86400)
    out: list[TaskLead] = []
    seen: set[str] = set()

    for q in ("SEEKING FREELANCER", "freelance project remote", "short-term contract remote"):
        params = urllib.parse.urlencode(
            {"query": q, "tags": "comment", "numericFilters": f"created_at_i>{cutoff}", "hitsPerPage": 12}
        )
        try:
            data = fetch_json(f"https://hn.algolia.com/api/v1/search_by_date?{params}", timeout=9)
        except Exception:
            continue

        for hit in data.get("hits", []):
            oid = str(hit.get("objectID") or "")
            if not oid or oid in seen:
                continue
            seen.add(oid)
            text = strip_html(hit.get("comment_text") or "")
            if len(text) < 50 or _SCAM_OR_NOISE_RE.search(text):
                continue
            low = text.lower()
            if "seeking work" in low and "seeking freelancer" not in low:
                continue
            headline = text.split(".")[0][:105].strip()
            if len(headline) < 18:
                headline = text[:105].strip()
            out.append(
                TaskLead(
                    title=f"[Client Project] {headline}",
                    url=f"https://news.ycombinator.com/item?id={oid}",
                    platform="Hacker News Direct",
                    category=_classify_task_category(headline, text, "freelance_gig"),
                    payout=_extract_payout(text, "Direct client budget"),
                    location="Remote / Direct Client",
                    summary=text[:340],
                    published_at=normalize_date_iso(hit.get("created_at")),
                    match_score=82,
                )
            )
    return out


def _scan_devpost_challenges(keywords: list[str]) -> list[TaskLead]:
    params: dict[str, str] = {"status[]": "open", "order_by": "deadline"}
    if keywords:
        params["search"] = keywords[0]
    url = f"https://devpost.com/api/hackathons?{urllib.parse.urlencode(params)}"
    try:
        data = fetch_json(url, timeout=9)
    except Exception:
        return []

    out: list[TaskLead] = []
    for h in (data.get("hackathons") or [])[:18]:
        h_url = (h.get("url") or "").strip()
        title = strip_html(h.get("title") or "")
        if not h_url or not title:
            continue
        prize = strip_html(str(h.get("prize_amount") or "")) or "Cash / Tech Prizes"
        org = strip_html(h.get("organization_name") or "Devpost")
        dates = strip_html(h.get("submission_period_dates") or "Open now")
        out.append(
            TaskLead(
                title=f"[Challenge] {title}",
                url=h_url,
                platform="Devpost Challenges",
                category="coding_bounty",
                payout=prize,
                location="Worldwide / Online",
                summary=f"Hosted by {org}. Submission window: {dates}. Build a project to compete for cash & credit prizes.",
                published_at=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                match_score=81,
            )
        )
    return out


def _scan_json_gig_boards(keywords: list[str]) -> list[TaskLead]:
    """Pull live freelance, contract, part-time, social, QA & content tasks across 6 JSON job APIs."""
    out: list[TaskLead] = []
    seen: set[str] = set()

    # 1. Remotive
    rem_urls = [
        "https://remotive.com/api/remote-jobs?limit=60",
        "https://remotive.com/api/remote-jobs?category=writing&limit=30",
        "https://remotive.com/api/remote-jobs?category=marketing&limit=30",
    ]
    if keywords:
        rem_urls.insert(0, f"https://remotive.com/api/remote-jobs?search={urllib.parse.quote(keywords[0])}&limit=40")
    for url in rem_urls[:3]:
        try:
            data = fetch_json(url, timeout=9)
            for job in data.get("jobs", []):
                j_url = (job.get("url") or "").strip()
                if not j_url or j_url in seen:
                    continue
                title = strip_html(job.get("title") or "")
                jtype = strip_html(job.get("job_type") or "")
                desc = strip_html(job.get("description") or "")[:360]
                hay = f"{title} {jtype} {desc}".lower()
                if _SCAM_OR_NOISE_RE.search(hay) or not any(s in hay for s in _TASK_GIG_SIGNALS):
                    continue
                seen.add(j_url)
                company = strip_html(job.get("company_name") or "Remote Client")
                out.append(
                    TaskLead(
                        title=f"{title} — {company}",
                        url=j_url,
                        platform="Remotive Gigs",
                        category=_classify_task_category(title, desc, "freelance_gig"),
                        payout=strip_html(job.get("salary") or "") or _extract_payout(desc),
                        location=strip_html(job.get("candidate_required_location") or "") or "Worldwide / Remote",
                        summary=f"[{jtype or 'Contract/Freelance'}] {desc}".strip(),
                        published_at=normalize_date_iso(job.get("publication_date")),
                        match_score=80 if any(k in hay for k in ("freelance", "contract", "part")) else 74,
                    )
                )
        except Exception:
            pass

    # 2. Jobicy
    try:
        jdata = fetch_json("https://jobicy.com/api/v2/remote-jobs?count=50", timeout=9)
        for job in jdata.get("jobs", []):
            j_url = (job.get("url") or "").strip()
            if not j_url or j_url in seen:
                continue
            title = strip_html(job.get("jobTitle") or "")
            jtype = ", ".join(job.get("jobType") or []) if isinstance(job.get("jobType"), list) else str(job.get("jobType") or "")
            desc = strip_html(job.get("jobExcerpt") or job.get("jobDescription") or "")[:340]
            hay = f"{title} {jtype} {desc}".lower()
            if _SCAM_OR_NOISE_RE.search(hay) or not any(s in hay for s in _TASK_GIG_SIGNALS):
                continue
            seen.add(j_url)
            company = strip_html(job.get("companyName") or "Remote Client")
            out.append(
                TaskLead(
                    title=f"{title} — {company}",
                    url=j_url,
                    platform="Jobicy Contracts",
                    category=_classify_task_category(title, desc, "freelance_gig"),
                    payout=_extract_payout(desc),
                    location=strip_html(job.get("jobGeo") or "") or "Anywhere / Remote",
                    summary=f"[{jtype or 'Contract'}] {desc}".strip(),
                    published_at=normalize_date_iso(job.get("pubDate")),
                    match_score=78,
                )
            )
    except Exception:
        pass

    # 3. RemoteOK
    try:
        rdata = fetch_json("https://remoteok.com/api", timeout=9)
        if isinstance(rdata, list):
            for job in rdata[1:90]:
                if not isinstance(job, dict):
                    continue
                j_url = (job.get("url") or job.get("apply_url") or "").strip()
                if j_url.startswith("/"):
                    j_url = f"https://remoteok.com{j_url}"
                if not j_url or j_url in seen:
                    continue
                title = strip_html(job.get("position") or "")
                tags = ", ".join(str(t) for t in (job.get("tags") or [])[:6])
                desc = strip_html(job.get("description") or "")[:320]
                hay = f"{title} {tags} {desc}".lower()
                if _SCAM_OR_NOISE_RE.search(hay) or not any(s in hay for s in _TASK_GIG_SIGNALS):
                    continue
                seen.add(j_url)
                company = strip_html(job.get("company") or "RemoteOK Employer")
                smin, smax = job.get("salary_min") or 0, job.get("salary_max") or 0
                payout = f"${smin:,}–${smax:,}/yr" if smin and smax else _extract_payout(desc)
                out.append(
                    TaskLead(
                        title=f"{title} — {company}",
                        url=j_url,
                        platform="RemoteOK Gigs",
                        category=_classify_task_category(title, f"{tags} {desc}", "freelance_gig"),
                        payout=payout,
                        location=strip_html(job.get("location") or "") or "Worldwide / Remote",
                        summary=desc,
                        published_at=normalize_date_iso(job.get("epoch") or job.get("date")),
                        match_score=79,
                    )
                )
    except Exception:
        pass

    # 4. Himalayas
    try:
        hdata = fetch_json("https://himalayas.app/jobs/api?limit=60", timeout=9)
        for job in hdata.get("jobs", []):
            j_url = (job.get("applicationLink") or job.get("guid") or "").strip()
            if not j_url or j_url in seen:
                continue
            title = strip_html(job.get("title") or "")
            desc = strip_html(job.get("excerpt") or job.get("description") or "")[:320]
            cats = ", ".join(str(x) for x in (job.get("categories") or [])[:4])
            hay = f"{title} {cats} {desc}".lower()
            if _SCAM_OR_NOISE_RE.search(hay) or not any(s in hay for s in _TASK_GIG_SIGNALS):
                continue
            seen.add(j_url)
            company = strip_html(job.get("companyName") or "Remote Client")
            out.append(
                TaskLead(
                    title=f"{title} — {company}",
                    url=j_url,
                    platform="Himalayas Gigs",
                    category=_classify_task_category(title, f"{cats} {desc}", "freelance_gig"),
                    payout=_extract_payout(desc),
                    location="Worldwide / Remote",
                    summary=desc,
                    published_at=normalize_date_iso(job.get("pubDate")),
                    match_score=77,
                )
            )
    except Exception:
        pass

    # 5. Working Nomads
    try:
        wdata = fetch_json("https://www.workingnomads.com/api/exposed_jobs/", timeout=9)
        if isinstance(wdata, list):
            for job in wdata[:90]:
                if not isinstance(job, dict):
                    continue
                j_url = (job.get("url") or "").strip()
                if not j_url or j_url in seen:
                    continue
                title = strip_html(job.get("title") or "")
                tags = strip_html(job.get("tags") or "")
                desc = strip_html(job.get("description") or "")[:320]
                hay = f"{title} {tags} {desc}".lower()
                if _SCAM_OR_NOISE_RE.search(hay) or not any(s in hay for s in _TASK_GIG_SIGNALS):
                    continue
                seen.add(j_url)
                company = strip_html(job.get("company_name") or "Remote Client")
                out.append(
                    TaskLead(
                        title=f"{title} — {company}",
                        url=j_url,
                        platform="Working Nomads Gigs",
                        category=_classify_task_category(title, f"{tags} {desc}", "freelance_gig"),
                        payout=_extract_payout(desc),
                        location=strip_html(job.get("location") or "") or "Worldwide / Remote",
                        summary=desc,
                        published_at=normalize_date_iso(job.get("pub_date")),
                        match_score=78,
                    )
                )
    except Exception:
        pass

    # 6. Arbeitnow & Landing.jobs (EU contract/part-time/working-student tasks)
    for api_name, api_url in [
        ("Arbeitnow Tasks", "https://www.arbeitnow.com/api/job-board-api"),
        ("Landing.jobs EU", "https://landing.jobs/api/v1/jobs.json"),
    ]:
        try:
            adata = fetch_json(api_url, timeout=9)
            rows = adata.get("data", []) if isinstance(adata, dict) else (adata if isinstance(adata, list) else [])
            for job in rows[:45]:
                if not isinstance(job, dict):
                    continue
                title = strip_html(job.get("title") or "")
                jid = job.get("id")
                j_url = (job.get("url") or (f"https://landing.jobs/jobs/{jid}" if jid else "")).strip()
                if not title or not j_url or j_url in seen:
                    continue
                desc = strip_html(job.get("description") or job.get("role_description") or "")[:320]
                hay = f"{title} {desc}".lower()
                if _SCAM_OR_NOISE_RE.search(hay) or not any(s in hay for s in _TASK_GIG_SIGNALS):
                    continue
                seen.add(j_url)
                out.append(
                    TaskLead(
                        title=title,
                        url=j_url,
                        platform=api_name,
                        category=_classify_task_category(title, desc, "freelance_gig"),
                        payout=_extract_payout(desc),
                        location=strip_html(job.get("location") or "Europe / Remote"),
                        summary=desc,
                        published_at=normalize_date_iso(job.get("created_at") or job.get("updated_at")),
                        match_score=75,
                    )
                )
        except Exception:
            pass

    return out


_RELIEFWEB_CONSULTANCY_FEEDS: list[tuple[str, str, str]] = [
    ("tasks_rw_global", "UN / ReliefWeb Consultancies", "consultant"),
    ("tasks_rw_research", "UN / ReliefWeb Research & Evaluation", "evaluation consultant"),
    ("tasks_rw_health", "UN / ReliefWeb Health & Medical Tasks", "health consultant"),
    ("tasks_rw_trans", "UN / ReliefWeb Translation & Comms", "translator editor"),
    ("tasks_rw_finance", "UN / ReliefWeb Finance & Audit Tasks", "audit finance consultant"),
    ("tasks_rw_climate", "UN / ReliefWeb Engineering & Climate", "climate engineering consultant"),
]


def _scan_reliefweb_consultancies(keywords: list[str]) -> list[TaskLead]:
    """Fetch short-term paid UN & NGO consultancies, research reviews, translations & audits."""
    out: list[TaskLead] = []
    seen: set[str] = set()
    targets = (
        [("tasks_rw_global", "UN / ReliefWeb Consultancies", f"{keywords[0]} consultant")]
        if keywords
        else _RELIEFWEB_CONSULTANCY_FEEDS[:3]
    )

    for sid, label, q in targets:
        def _fetch(query: str = q, lbl: str = label) -> list[TaskLead]:
            params = urllib.parse.urlencode(
                {
                    "appname": "uniapply-tasks",
                    "limit": 15,
                    "preset": "latest",
                    "query[value]": query,
                    "fields[include][]": ["title", "url", "date.created", "country.name", "source.name", "body"],
                },
                doseq=True,
            )
            data = fetch_cached_json(f"https://api.reliefweb.int/v1/jobs?{params}", timeout=8)
            rows: list[TaskLead] = []
            for row in (data.get("data") or [])[:15]:
                f = row.get("fields") or {}
                title = strip_html(f.get("title") or "")
                url = (f.get("url") or "").strip()
                if not title or not url:
                    continue
                org = strip_html(((f.get("source") or [{}])[0]).get("name") or lbl)
                body = strip_html(f.get("body") or "")[:300]
                rows.append(
                    TaskLead(
                        title=title,
                        url=url,
                        platform=f"{lbl} ({org})",
                        source_tier="official_api",
                        category=_classify_task_category(title, body, "business_admin"),
                        payout=_extract_payout(body, "Short-term consultancy fee"),
                        payout_model="consultancy_contract",
                        trust_note="Verified UN / international NGO call",
                        location="Global / Home-Based",
                        summary=body or f"Short-term paid consultancy at {org}.",
                        published_at=normalize_date_iso((f.get("date") or {}).get("created")),
                        match_score=84,
                    )
                )
            return rows

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        for t in items:
            if t.url not in seen:
                seen.add(t.url)
                out.append(t)
    return out


_EXPANDED_RSS_TASK_FEEDS: list[tuple[str, str, str, bool]] = [
    ("tasks_rss_wp", "WordPress Gigs", "https://jobs.wordpress.net/feed/", True),
    ("tasks_rss_wwr_all", "WeWorkRemotely Gigs", "https://weworkremotely.com/remote-jobs.rss", False),
    ("tasks_rss_wwr_design", "WWR Design Gigs", "https://weworkremotely.com/categories/remote-design-jobs.rss", False),
    ("tasks_rss_wwr_mkt", "WWR Marketing & Sales Gigs", "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss", False),
    ("tasks_rss_wwr_supp", "WWR Support & VA Gigs", "https://weworkremotely.com/categories/remote-customer-support-jobs.rss", False),
    ("tasks_rss_wwr_fin", "WWR Finance & Legal Gigs", "https://weworkremotely.com/categories/remote-finance-and-legal-jobs.rss", False),
    ("tasks_rss_wwr_prog", "WWR Programming Gigs", "https://weworkremotely.com/categories/remote-programming-jobs.rss", False),
    ("tasks_rss_rwfa", "RealWorkFromAnywhere Gigs", "https://realworkfromanywhere.com/rss.xml", False),
    ("tasks_rss_rfj", "RemoteFirstJobs Gigs", "https://remotefirstjobs.com/remote-jobs.rss", False),
    ("tasks_rss_jobspresso", "Jobspresso Gigs", "https://jobspresso.co/feed/?post_type=job_listing", False),
    ("tasks_rss_rwh", "RemoteWorkHub Gigs", "https://www.remoteworkhub.com/feed/", False),
    ("tasks_rss_nodesk", "NoDesk Gigs", "https://nodesk.co/remote-jobs/index.xml", False),
    ("tasks_rss_authentic", "Authentic Jobs Gigs", "https://authenticjobs.com/feed/", False),
    ("tasks_rss_crypto", "CryptoJobs Bounties & Gigs", "https://cryptocurrencyjobs.co/index.xml", False),
    ("tasks_rss_berlin", "BerlinStartupJobs Gigs", "https://berlinstartupjobs.com/feed/", False),
    ("tasks_rss_python", "Python.org Contract Gigs", "https://www.python.org/jobs/feed/rss/", False),
    ("tasks_rss_devnet", "DevNetJobs Consultancies", "https://www.devnetjobs.org/rss/rss.xml", False),
    ("tasks_rss_acadpos", "AcademicPositions Short Calls", "https://academicpositions.com/jobs.rss", False),
    ("tasks_rss_eurosci", "EuroScience Short-Term Tasks", "https://www.eurosciencejobs.com/rss", False),
    ("tasks_rss_green", "Climate & Green Contract Gigs", "https://www.greenjobs.co.uk/rss/alljobs.xml", False),
    ("tasks_rss_jobsacuk", "UK Academic Short Contracts", "https://www.jobs.ac.uk/jobs/academic/?format=rss", False),
    ("tasks_rss_highered", "HigherEd Adjunct & Tutoring", "https://www.higheredjobs.com/rss/articleFeed.cfm", False),
]


def _scan_rss_gig_sites() -> list[TaskLead]:
    """Pull live freelance, translation, writing, design, admin, academic & dev tasks across 22 RSS feeds."""

    def _one(sid: str, src_name: str, rss_url: str, keep_all: bool) -> list[TaskLead]:
        def _fetch() -> list[TaskLead]:
            status, _, body = fetch_cached_raw(rss_url, timeout=8)
            if status >= 400 or not body.strip():
                raise RuntimeError(f"HTTP {status}")
            safe_xml = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", body)
            root = ET.fromstring(safe_xml)
            items: list[TaskLead] = []
            for item in root.findall(".//item")[:20]:
                title = strip_html(item.findtext("title") or "")
                link = (item.findtext("link") or "").strip()
                desc = strip_html(item.findtext("description") or "")[:320]
                if not title or not link:
                    continue
                hay = f"{title} {desc}".lower()
                if _SCAM_OR_NOISE_RE.search(hay):
                    continue
                if not keep_all and not any(sig in hay for sig in _TASK_GIG_SIGNALS):
                    continue
                items.append(
                    TaskLead(
                        title=title,
                        url=link,
                        platform=src_name,
                        source_tier="rss_atom",
                        category=_classify_task_category(title, desc, "freelance_gig"),
                        payout=_extract_payout(f"{title} {desc}"),
                        payout_model="contract_or_gig",
                        location="Worldwide / Remote",
                        summary=desc or f"Live remote project from {src_name}.",
                        published_at=normalize_date_iso(item.findtext("pubDate")),
                        match_score=77,
                    )
                )
            return items

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    out: list[TaskLead] = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for fut in as_completed([pool.submit(_one, *row) for row in _EXPANDED_RSS_TASK_FEEDS]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


def _curated_task_platforms() -> list[TaskLead]:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out: list[TaskLead] = []
    for p in VERIFIED_TASK_PLATFORMS:
        disc, _ = classify_work_discipline(p["title"], p["summary"])
        out.append(
            TaskLead(
                title=p["title"],
                url=p["url"],
                platform=p["platform"],
                source_tier="curated_portal",
                category=p["category"],
                discipline=disc,
                payout=p["payout"],
                payout_model=p.get("payout_model", "per_deliverable"),
                trust_note=p.get("trust_note", "Verified global platform"),
                location=p["location"],
                summary=p["summary"],
                published_at=today,
                is_verified_platform=True,
                match_score=88,
            )
        )
    return out


def _register_all_task_sources() -> None:
    """Register all 72+ live task feeds + 32 verified global platform entries in SOURCE_REGISTRY."""
    # 12 Freelancer.com project feeds
    fl_topics = [
        ("all", "Global Firehose"), ("va", "Virtual Assistant"), ("translation", "Translation"),
        ("accounting", "Accounting & Tax"), ("data_entry", "Data Entry & Excel"),
        ("social", "Social Media"), ("design", "Graphic & Logo Design"), ("video", "Video & Voice"),
        ("dev", "Software & Web"), ("legal", "Legal & Writing"), ("cad", "Architecture & CAD"),
        ("tutoring", "Tutoring & Research"),
    ]
    for code, lbl in fl_topics:
        SOURCE_REGISTRY.register(SourceDescriptor(f"tasks_fl_{code}", f"Freelancer Projects: {lbl}", "tasks", "official_api", "https://www.freelancer.com/api/projects/0.1/projects/active/", fields=("all_fields",)))
    for code, lbl in [("all", "All"), ("design", "Logo & Brand"), ("marketing", "Social & Marketing"), ("writing", "Writing & Naming")]:
        SOURCE_REGISTRY.register(SourceDescriptor(f"tasks_flc_{code}", f"Freelancer Contests: {lbl}", "tasks", "official_api", "https://www.freelancer.com/api/contests/0.1/contests/active/", fields=("content_social", "design_cad_3d")))
    # 10 GitHub bounty topic feeds
    for lbl in ("algora", "bounty", "reward", "paid", "grant", "docs", "translation", "design", "python", "security"):
        SOURCE_REGISTRY.register(SourceDescriptor(f"tasks_gh_{lbl}", f"GitHub Bounties: {lbl.title()}", "tasks", "official_api", "https://api.github.com/search/issues", fields=("software_devops", "translation_localization", "design_cad_3d")))
    # 5 Devpost feeds + 2 Security bounty feeds + HN
    for code, lbl in [("cash", "Cash Challenges"), ("ai", "AI/ML"), ("climate", "Climate & Health"), ("design", "Design"), ("student", "Student Prizes")]:
        SOURCE_REGISTRY.register(SourceDescriptor(f"tasks_devpost_{code}", f"Devpost: {lbl}", "tasks", "official_api", "https://devpost.com/api/hackathons", fields=("all_fields",)))
    SOURCE_REGISTRY.register(SourceDescriptor("tasks_bugcrowd", "Bugcrowd Active Bounties", "tasks", "official_api", "https://bugcrowd.com/engagements.json", fields=("software_devops",)))
    SOURCE_REGISTRY.register(SourceDescriptor("tasks_hn", "Hacker News Freelance Threads", "tasks", "official_api", "https://hn.algolia.com/api/v1/search_by_date", fields=("all_fields",)))
    # 6 ReliefWeb UN/NGO consultancies
    for sid, lbl, _ in _RELIEFWEB_CONSULTANCY_FEEDS:
        SOURCE_REGISTRY.register(SourceDescriptor(sid, lbl, "tasks", "official_api", "https://api.reliefweb.int/v1/jobs", fields=("all_fields",)))
    # 10 JSON gig boards
    for sid, lbl, url in [
        ("tasks_json_remoteok", "RemoteOK Gigs", "https://remoteok.com/api"),
        ("tasks_json_remotive_w", "Remotive Writing Gigs", "https://remotive.com/api/remote-jobs?category=writing"),
        ("tasks_json_remotive_m", "Remotive Marketing Gigs", "https://remotive.com/api/remote-jobs?category=marketing"),
        ("tasks_json_remotive_d", "Remotive Design Gigs", "https://remotive.com/api/remote-jobs?category=design"),
        ("tasks_json_remotive_s", "Remotive Support Gigs", "https://remotive.com/api/remote-jobs?category=customer-support"),
        ("tasks_json_remotive_f", "Remotive Finance & Legal Gigs", "https://remotive.com/api/remote-jobs?category=finance-legal"),
        ("tasks_json_jobicy", "Jobicy Contract Gigs", "https://jobicy.com/api/v2/remote-jobs"),
        ("tasks_json_himalayas", "Himalayas Contract Gigs", "https://himalayas.app/jobs/api"),
        ("tasks_json_wnomads", "Working Nomads Gigs", "https://www.workingnomads.com/api/exposed_jobs/"),
        ("tasks_json_arbeitnow", "Arbeitnow Contract Tasks", "https://www.arbeitnow.com/api/job-board-api"),
        ("tasks_json_landing", "Landing.jobs Contract Tasks", "https://landing.jobs/api/v1/jobs.json"),
    ]:
        SOURCE_REGISTRY.register(SourceDescriptor(sid, lbl, "tasks", "official_api", url, fields=("all_fields",)))
    # 22 RSS/Atom feeds
    for sid, lbl, url, _ in _EXPANDED_RSS_TASK_FEEDS:
        SOURCE_REGISTRY.register(SourceDescriptor(sid, lbl, "tasks", "rss_atom", url, fields=("all_fields",)))


_register_all_task_sources()


def discover_tasks(
    *,
    keywords: list[str] | None = None,
    categories: list[str] | None = None,
) -> tuple[list[TaskLead], list[str]]:
    """Discover live paid task-based work across 72+ registered live feeds + 32 verified global platforms."""
    raw_kws = [k.strip().lower() for k in (keywords or []) if k.strip()]
    clean_kws = expand_multilingual_query(raw_kws)[:6] if raw_kws else []
    cat_set = {c.lower() for c in (categories or [])}
    all_tasks: list[TaskLead] = []
    errors: list[str] = []

    fetchers = [
        ("Verified Task Platforms (32)", _curated_task_platforms),
        ("Freelancer Projects", lambda: SOURCE_REGISTRY.run_source("tasks_fl_all", lambda: _scan_freelancer_active_projects(clean_kws))[0]),
        ("Freelancer Contests", lambda: SOURCE_REGISTRY.run_source("tasks_flc_all", lambda: _scan_freelancer_contests(clean_kws))[0]),
        ("Bugcrowd Bounties", lambda: SOURCE_REGISTRY.run_source("tasks_bugcrowd", _scan_bugcrowd_bounties)[0]),
        ("Devpost Challenges", lambda: SOURCE_REGISTRY.run_source("tasks_devpost_cash", lambda: _scan_devpost_challenges(clean_kws))[0]),
        ("GitHub Bounties", lambda: SOURCE_REGISTRY.run_source("tasks_gh_bounty", _scan_github_bounties)[0]),
        ("Hacker News Freelance", lambda: SOURCE_REGISTRY.run_source("tasks_hn", _scan_hn_freelance_tasks)[0]),
        ("UN / ReliefWeb Consultancies", lambda: _scan_reliefweb_consultancies(clean_kws)),
        ("JSON Gig Boards (11 Feeds)", lambda: SOURCE_REGISTRY.run_source("tasks_json_remoteok", lambda: _scan_json_gig_boards(clean_kws))[0]),
        ("RSS Gig Boards (22 Feeds)", _scan_rss_gig_sites),
    ]

    with ThreadPoolExecutor(max_workers=len(fetchers)) as pool:
        futs = {pool.submit(fn): name for name, fn in fetchers}
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                all_tasks.extend(fut.result())
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name}: {exc}")

    deduped: dict[str, TaskLead] = {}
    for task in all_tasks:
        if not task.discipline or task.discipline == "general_worldwide":
            disc, _ = classify_work_discipline(task.title, task.summary)
            task.discipline = disc
        if cat_set and task.category.lower() not in cat_set and task.discipline.lower() not in cat_set:
            continue
        hay = f"{task.title} {task.platform} {task.summary} {task.category} {task.discipline} {task.payout}".lower()
        if clean_kws:
            matched = False
            bonus = 0
            for kw in clean_kws:
                words = [w for w in kw.split() if len(w) >= 2 and w not in ("task", "tasks", "work", "job")]
                if kw in hay:
                    matched = True
                    bonus += 14
                elif words and any(w in hay for w in words):
                    matched = True
                    bonus += 8
            if not matched:
                continue
            task.match_score = min(100, task.match_score + bonus)

        fp = task.fingerprint
        if fp not in deduped or task.match_score > deduped[fp].match_score:
            deduped[fp] = task

    ranked = sorted(
        deduped.values(),
        key=lambda t: (t.match_score, t.published_at, 1 if t.is_verified_platform else 0),
        reverse=True,
    )
    return ranked[:400], errors
