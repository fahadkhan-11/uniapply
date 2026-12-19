"""Live Worldwide All-Fields Job Finder (Every Listed Industry, Profession & Role Globally).

Polls 38+ free, zero-API-key live public job sites & official career boards in parallel across ALL fields:
- Global All-Industries & Multi-Field Boards: The Muse (all industries), ReliefWeb/UN Global (150+ countries),
  RemoteOK, Remotive, Jobicy, Himalayas (+ live search), Arbeitnow, We Work Remotely, Working Nomads,
  Jobspresso, Real Work From Anywhere, NoDesk, Authentic Jobs, CryptocurrencyJobs
- Science, Medical, Tech & Startup Boards: Nature Careers, Science Careers (AAAS), Landing.jobs,
  RemoteFirstJobs, RemoteWorkHub, BerlinStartupJobs, Python.org Jobs, WordPress Jobs, GolangProjects
- Direct Official Company Career APIs (Greenhouse & Ashby): GitLab, Wikimedia, Reddit, Discord,
  Cloudflare, Duolingo, Figma, Coinbase, Airbnb, Stripe, Anthropic, Linear, Notion, ElevenLabs
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import re
import urllib.parse
import xml.etree.ElementTree as ET

from uni_bot.http_client import fetch_json, fetch_raw, normalize_date_iso, strip_html
from uni_bot.models import JobLead
from uni_bot.sources import (
    SOURCE_REGISTRY,
    SourceDescriptor,
    fetch_cached_json,
    fetch_cached_raw,
)
from uni_bot.taxonomy import (
    classify_work_discipline,
    expand_multilingual_query,
    normalize_salary_currency,
    normalize_work_mode,
)

_MONEY_RE = re.compile(
    r"(\$\s?\d[\d,]*(?:\.\d+)?\s?(?:k|K)?(?:\s?[-–]\s?\$?\d[\d,]*(?:\.\d+)?\s?(?:k|K)?)?(?:\s?/\s?(?:hr|hour|mo|month|yr|year))?)",
    re.IGNORECASE,
)

_SPAM_RE = re.compile(
    r"\b(unpaid\s+internship|commission\s+only|equity\s+only|mlm|pyramid\s+scheme|whatsapp\s+task)\b",
    re.IGNORECASE,
)

_STOPWORDS = {
    "a", "an", "the", "and", "or", "for", "in", "of", "to", "with", "at", "on", "job", "jobs", "role", "position", "remote",
}

# Smart role synonyms so searching "social media manager" finds exact matches FIRST
# and closely related real openings right below instead of returning 0 results.
_SYNONYM_GROUPS: list[tuple[tuple[str, ...], list[str]]] = [
    (
        ("social media", "smm", "instagram", "tiktok", "community manager"),
        [
            "social media manager", "social media", "community manager", "social strategist",
            "social media specialist", "social media coordinator", "content creator",
            "content marketing", "brand marketing", "digital marketing", "growth marketing",
            "influencer", "tiktok", "instagram", "youtube",
        ],
    ),
    (
        ("seo", "digital marketing", "marketing", "growth", "paid ads", "media buyer"),
        [
            "marketing", "digital marketing", "growth marketing", "performance marketing",
            "seo", "paid media", "media buyer", "content marketing", "social media",
            "brand manager", "email marketing", "demand generation", "copywriter",
        ],
    ),
    (
        ("ui/ux", "ux", "ui designer", "graphic designer", "video editor", "branding"),
        [
            "ui/ux", "product designer", "ux designer", "ui designer", "graphic designer",
            "brand designer", "visual designer", "motion designer", "video editor", "creative",
        ],
    ),
    (
        ("doctor", "medical", "clinical", "healthcare", "nurse", "pharma", "biomedical"),
        [
            "medical", "clinical", "healthcare", "biomedical", "physician", "doctor",
            "nurse", "pharma", "biotech", "public health", "health tech", "clinical research",
        ],
    ),
    (
        ("accountant", "accounting", "finance", "bookkeeper", "audit", "tax", "financial"),
        [
            "accountant", "accounting", "finance", "financial analyst", "bookkeeper", "auditor",
            "controller", "tax", "payroll", "treasury", "cpa", "billing", "fp&a",
        ],
    ),
    (
        ("customer support", "customer service", "virtual assistant", "admin", "operations", "hr", "recruiter"),
        [
            "customer support", "customer service", "customer success", "virtual assistant",
            "executive assistant", "administrative", "operations", "human resources", "recruiter",
            "talent acquisition", "people operations", "office manager", "coordinator",
        ],
    ),
    (
        ("sales", "business development", "account executive", "bdr", "sdr"),
        [
            "sales", "account executive", "business development", "account manager",
            "sales representative", "partnerships", "revenue", "bdr", "sdr", "client manager",
        ],
    ),
    (
        ("teacher", "tutor", "education", "instructor", "professor", "lecturer", "trainer"),
        [
            "teacher", "tutor", "educator", "instructor", "curriculum", "education",
            "academic", "learning", "trainer", "professor", "lecturer", "coach",
        ],
    ),
    (
        ("lawyer", "legal", "attorney", "paralegal", "compliance", "counsel"),
        [
            "legal", "counsel", "lawyer", "attorney", "paralegal", "compliance",
            "contracts", "privacy", "regulatory", "policy", "governance",
        ],
    ),
    (
        ("writer", "translator", "translation", "editor", "journalist", "proofreader"),
        [
            "writer", "technical writer", "content writer", "copywriter", "translator",
            "localization", "interpreter", "editor", "journalist", "proofreader", "linguist",
        ],
    ),
    (
        ("logistics", "supply chain", "driver", "warehouse", "chef", "hospitality", "construction", "architect", "mechanic", "electrician"),
        [
            "logistics", "supply chain", "procurement", "warehouse", "fleet", "transport",
            "hospitality", "hotel", "chef", "culinary", "construction", "architect",
            "civil", "field technician", "maintenance", "mechanic", "electrician", "facilities",
        ],
    ),
]

_BUSINESS_FINANCE_KWS = (
    "accountant", "accounting", "finance", "financial", "bookkeeper", "audit", "tax",
    "payroll", "sales", "account executive", "account manager", "business development",
    "bdr", "sdr", "revenue", "partnerships", "banking", "investment", "analyst", "economist",
    "real estate", "insurance", "broker", "procurement", "buyer", "merchandising",
)

_SUPPORT_OPS_KWS = (
    "customer support", "customer service", "customer success", "helpdesk", "support specialist",
    "virtual assistant", "executive assistant", "administrative", "office manager", "hr ",
    "human resources", "recruiter", "talent", "people ops", "operations", "project manager",
    "program manager", "scrum", "coordinator", "clerk", "receptionist", "data entry",
)

_EDUCATION_LEGAL_KWS = (
    "teacher", "tutor", "instructor", "educator", "education", "curriculum", "professor",
    "lecturer", "trainer", "coach", "school", "university", "lawyer", "legal", "attorney",
    "paralegal", "counsel", "compliance", "policy", "translator", "interpreter", "linguist",
    "journalist", "editor", "writer", "author", "librarian",
)

_TRADES_FIELD_KWS = (
    "logistics", "supply chain", "warehouse", "driver", "delivery", "courier", "shipping",
    "hospitality", "hotel", "chef", "cook", "restaurant", "barista", "retail", "store",
    "construction", "civil", "architect", "interior", "mechanic", "technician", "electrician",
    "plumber", "carpenter", "hvac", "maintenance", "facilities", "security", "agriculture",
    "manufacturing", "production", "aviation", "pilot", "fitness", "photographer",
)

_ENGINEERING_KWS = (
    "engineer", "developer", "software", "full stack", "fullstack", "frontend", "backend",
    "machine learning", "ai ", "artificial intelligence", "data scientist", "robotics",
    "biomedical", "mechanical", "electrical", "devops", "cloud", "python", "react",
    "embedded", "firmware", "cybersecurity", "architect", "systems", "automation",
    "data engineer", "ml ", "nlp", "computer vision", "ios", "android", "qa ",
)

_MEDICAL_KWS = (
    "medical", "clinical", "healthcare", "health care", "hospital", "physician", "doctor",
    "nurse", "pharma", "pharmaceutical", "biotech", "biomedical", "public health",
    "epidemiology", "radiology", "oncology", "genomics", "life sciences", "health tech",
    "healthtech", "telehealth", "clinical trial", "bioinformatics", "patient",
)

_MARKETING_KWS = (
    "social media", "marketing", "seo", "sem", "content", "copywriter", "copywriting",
    "growth", "community manager", "brand manager", "paid media", "media buyer",
    "influencer", "tiktok", "instagram", "youtube", "email marketing", "pr ",
    "communications", "digital marketing", "demand gen", "campaign",
)

_DESIGN_KWS = (
    "designer", "ui/ux", "ux ", "ui ", "figma", "graphic design", "brand design",
    "motion", "video editor", "creative director", "illustrator", "animator",
)

_RESEARCH_KWS = (
    "research", "researcher", "scientist", "postdoc", "post-doc", "research assistant",
    "fellow", "laboratory", "r&d", "phd", "academic", "bioinformatics",
)

_INTERNSHIP_KWS = (
    "intern", "internship", "graduate", "junior", "entry level", "entry-level",
    "trainee", "working student", "werkstudent", "apprentice", "new grad",
)

_VISA_KWS = (
    "visa", "relocation", "sponsor", "sponsorship", "international", "worldwide", "anywhere", "global",
)


def _extract_salary(text: str, fallback: str = "Not listed") -> str:
    for m in _MONEY_RE.finditer(text or ""):
        val = m.group(1).strip()
        num_m = re.search(r"\d[\d,]*(?:\.\d+)?", val)
        if num_m:
            try:
                num = float(num_m.group(0).replace(",", ""))
                if num < 15 and "k" not in val.lower():
                    continue
            except ValueError:
                pass
        return val
    return fallback


def _classify_track(title: str, summary: str) -> str:
    t = (title or "").lower()
    combined = f"{t} {(summary or '').lower()[:500]}"
    if any(k in t for k in _INTERNSHIP_KWS):
        return "internship"
    if any(k in t for k in _MARKETING_KWS):
        return "marketing"
    if any(k in t for k in _DESIGN_KWS):
        return "design"
    if any(k in t for k in _MEDICAL_KWS) or (
        any(k in combined for k in ("clinical trial", "biotech", "healthcare", "medical device", "hospital", "pharma"))
        and not any(k in t for k in ("account executive", "sales"))
    ):
        return "medical"
    if any(k in t for k in _RESEARCH_KWS):
        return "research"
    if any(k in t for k in _ENGINEERING_KWS):
        return "engineering"
    if any(k in t for k in _EDUCATION_LEGAL_KWS):
        return "education_legal"
    if any(k in t for k in _BUSINESS_FINANCE_KWS):
        return "business_finance"
    if any(k in t for k in _SUPPORT_OPS_KWS):
        return "support_ops"
    if any(k in t for k in _TRADES_FIELD_KWS):
        return "trades_field"
    return "general"


def _expand_query(clean_kws: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Return (exact_phrases, core_words, expanded_synonyms)."""
    if not clean_kws:
        return [], [], []
    exact = list(clean_kws)
    core_words: list[str] = []
    for kw in clean_kws:
        for w in re.split(r"[\s/\-,]+", kw):
            if len(w) >= 2 and w not in _STOPWORDS and w not in core_words:
                core_words.append(w)

    synonyms: list[str] = []
    joined = " ".join(clean_kws)
    for triggers, exp_list in _SYNONYM_GROUPS:
        if any(tr in joined for tr in triggers):
            for s in exp_list:
                if s not in synonyms:
                    synonyms.append(s)

    return exact, core_words, synonyms


def _keyword_match_strength(title: str, full_hay: str, exact: list[str], core_words: list[str], synonyms: list[str]) -> int:
    """Return 0 if unrelated, or 1..40 relevance bonus for how closely a job matches the query."""
    if not exact:
        return 10  # Unfiltered mode

    t_low = title.lower()
    hay = full_hay.lower()

    # 1. Exact phrase in title (best possible match, e.g. "Social Media Manager")
    if any(p in t_low for p in exact):
        return 40
    # 2. Exact phrase in full description
    if any(p in hay for p in exact):
        return 32
    # 3. Multi-word query: check significant bigrams (e.g. "social media" from "social media manager")
    bigrams: list[str] = []
    for p in exact:
        parts = [w for w in p.split() if w not in _STOPWORDS]
        for i in range(len(parts) - 1):
            bigrams.append(f"{parts[i]} {parts[i+1]}")
    if any(bg in t_low for bg in bigrams):
        return 30
    if any(bg in hay for bg in bigrams):
        return 22
    # 4. All core words appear in haystack
    if core_words and all(w in hay for w in core_words):
        return 26
    # 5. Synonym match in title (e.g. "Community Manager", "Content Marketing Manager", "Digital Marketing")
    if synonyms and any(s in t_low for s in synonyms):
        return 26
    # 6. Exact phrase or bigram in description (skip generic HR/Recruiter/BDR footers like "follow us on social media")
    if any(k in t_low for k in ("recruiter", "business development", "account executive", "sales representative", "financial analyst")):
        return 0
    if synonyms and any(s in hay for s in synonyms) and any(w in t_low for w in core_words):
        return 14
    # 7. Single-word query fallback: word in title
    if len(core_words) == 1 and core_words[0] in t_low:
        return 24
    return 0


def _pick_remotive_category(clean_kws: list[str]) -> str:
    joined = " ".join(clean_kws)
    if any(k in joined for k in ("social", "marketing", "seo", "content", "community", "brand", "copywrit", "growth", "ads")):
        return "marketing"
    if any(k in joined for k in ("design", "ui", "ux", "figma", "graphic", "video")):
        return "design"
    if any(k in joined for k in ("medical", "health", "clinical", "nurse", "doctor")):
        return "medical"
    return ""


def _pick_jobicy_tag(core_words: list[str], clean_kws: list[str]) -> str:
    joined = " ".join(clean_kws)
    if "social" in joined:
        return "social"
    if "marketing" in joined or "seo" in joined:
        return "marketing"
    if core_words:
        # Prefer first specific non-generic word (avoid bare "manager")
        for w in core_words:
            if w not in ("manager", "specialist", "senior", "junior", "lead", "director"):
                return w
        return core_words[0]
    return ""


def _score_job(job: JobLead, match_bonus: int) -> int:
    score = 50 + min(34, match_bonus)
    if job.is_remote:
        score += 6
    if job.visa_friendly:
        score += 5
    if job.salary and job.salary != "Not listed":
        score += 5
    return max(40, min(100, score))


def _scan_remoteok() -> list[tuple[JobLead, str]]:
    data = fetch_json("https://remoteok.com/api", timeout=10)
    if not isinstance(data, list):
        return []
    out: list[tuple[JobLead, str]] = []
    for item in data[1:100]:
        if not isinstance(item, dict):
            continue
        title = strip_html(item.get("position") or "")
        url = (item.get("url") or item.get("apply_url") or "").strip()
        if not title or not url:
            continue
        if url.startswith("/"):
            url = f"https://remoteok.com{url}"
        company = strip_html(item.get("company") or "Company")
        loc = strip_html(item.get("location") or "") or "Worldwide / Remote"
        tags = ", ".join(str(t) for t in (item.get("tags") or [])[:8])
        full_desc = strip_html(item.get("description") or "")
        summary = f"Tags: {tags}. {full_desc[:280]}".strip() if tags else full_desc[:320]
        full_hay = f"{title} {company} {loc} {tags} {full_desc[:2500]}"
        if _SPAM_RE.search(full_hay):
            continue
        smin, smax = item.get("salary_min") or 0, item.get("salary_max") or 0
        salary = f"${smin:,}–${smax:,}/yr" if smin and smax else _extract_salary(full_desc[:1000])
        pub = ""
        if item.get("epoch"):
            try:
                pub = datetime.fromtimestamp(float(item["epoch"]), tz=timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        loc_l = f"{loc} {full_desc[:600]}".lower()
        out.append(
            (
                JobLead(
                    title=title,
                    url=url,
                    company=company,
                    source_name="RemoteOK",
                    track=_classify_track(title, full_desc[:600]),
                    location=loc,
                    is_remote=True,
                    visa_friendly=any(k in loc_l for k in _VISA_KWS),
                    salary=salary,
                    summary=summary,
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _scan_remotive(clean_kws: list[str], core_words: list[str]) -> list[tuple[JobLead, str]]:
    urls: list[str] = []
    cat = _pick_remotive_category(clean_kws)
    if cat:
        urls.append(f"https://remotive.com/api/remote-jobs?category={urllib.parse.quote(cat)}&limit=60")
    if clean_kws:
        # Use concise search term (first 2 core words) so Remotive matches broadly
        q = " ".join(core_words[:2]) if core_words else clean_kws[0]
        urls.append(f"https://remotive.com/api/remote-jobs?search={urllib.parse.quote(q)}&limit=60")
    if not urls:
        urls.append("https://remotive.com/api/remote-jobs?limit=60")

    out: list[tuple[JobLead, str]] = []
    seen_urls: set[str] = set()
    for api_url in urls:
        try:
            data = fetch_json(api_url, timeout=10)
        except Exception:
            continue
        for job in data.get("jobs", []):
            title = strip_html(job.get("title") or "")
            j_url = (job.get("url") or "").strip()
            if not title or not j_url or j_url in seen_urls:
                continue
            seen_urls.add(j_url)
            company = strip_html(job.get("company_name") or "Company")
            loc = strip_html(job.get("candidate_required_location") or "") or "Worldwide / Remote"
            full_desc = strip_html(job.get("description") or "")
            tags = ", ".join(str(t) for t in (job.get("tags") or [])[:6])
            cat_str = strip_html(job.get("category") or "")
            full_hay = f"{title} {company} {loc} {cat_str} {tags} {full_desc[:2500]}"
            if _SPAM_RE.search(full_hay):
                continue
            salary = strip_html(job.get("salary") or "") or _extract_salary(full_desc[:1000])
            pub = str(job.get("publication_date") or "")[:10]
            loc_l = f"{loc} {full_desc[:600]}".lower()
            out.append(
                (
                    JobLead(
                        title=title,
                        url=j_url,
                        company=company,
                        source_name="Remotive",
                        track=_classify_track(title, f"{cat_str} {full_desc[:500]}"),
                        location=loc,
                        is_remote=True,
                        visa_friendly=any(k in loc_l for k in _VISA_KWS),
                        salary=salary,
                        summary=full_desc[:320],
                        published_at=pub,
                    ),
                    full_hay,
                )
            )
    return out


def _scan_jobicy(clean_kws: list[str], core_words: list[str]) -> list[tuple[JobLead, str]]:
    tag = _pick_jobicy_tag(core_words, clean_kws)
    urls = ["https://jobicy.com/api/v2/remote-jobs?count=50"]
    if tag:
        urls.insert(0, f"https://jobicy.com/api/v2/remote-jobs?count=50&tag={urllib.parse.quote(tag)}")
    if any(k in " ".join(clean_kws) for k in ("social", "marketing", "seo", "content")):
        urls.append("https://jobicy.com/api/v2/remote-jobs?count=50&industry=marketing")

    out: list[tuple[JobLead, str]] = []
    seen: set[str] = set()
    for api_url in urls[:2]:
        try:
            data = fetch_json(api_url, timeout=10)
        except Exception:
            continue
        for job in data.get("jobs", []):
            title = strip_html(job.get("jobTitle") or "")
            j_url = (job.get("url") or "").strip()
            if not title or not j_url or j_url in seen:
                continue
            seen.add(j_url)
            company = strip_html(job.get("companyName") or "Company")
            loc = strip_html(job.get("jobGeo") or "") or "Anywhere / Remote"
            ind = ", ".join(job.get("jobIndustry") or []) if isinstance(job.get("jobIndustry"), list) else str(job.get("jobIndustry") or "")
            full_desc = strip_html(job.get("jobDescription") or job.get("jobExcerpt") or "")
            excerpt = strip_html(job.get("jobExcerpt") or full_desc)[:320]
            full_hay = f"{title} {company} {loc} {ind} {full_desc[:2500]}"
            if _SPAM_RE.search(full_hay):
                continue
            smin, smax = job.get("annualSalaryMin"), job.get("annualSalaryMax")
            curr = job.get("salaryCurrency") or "USD"
            salary = f"{curr} {smin}–{smax}" if smin and smax else _extract_salary(full_desc[:1000])
            pub = str(job.get("pubDate") or "")[:10]
            loc_l = f"{loc} {full_desc[:600]}".lower()
            out.append(
                (
                    JobLead(
                        title=title,
                        url=j_url,
                        company=company,
                        source_name="Jobicy",
                        track=_classify_track(title, f"{ind} {full_desc[:500]}"),
                        location=loc,
                        is_remote=True,
                        visa_friendly=any(k in loc_l for k in _VISA_KWS),
                        salary=salary,
                        summary=excerpt,
                        published_at=pub,
                    ),
                    full_hay,
                )
            )
    return out


def _scan_himalayas() -> list[tuple[JobLead, str]]:
    data = fetch_json("https://himalayas.app/jobs/api?limit=60", timeout=10)
    out: list[tuple[JobLead, str]] = []
    for job in data.get("jobs", []):
        title = strip_html(job.get("title") or "")
        j_url = (job.get("applicationLink") or job.get("guid") or "").strip()
        if not title or not j_url:
            continue
        company = strip_html(job.get("companyName") or "Company")
        locs = job.get("locationRestrictions") or []
        loc = ", ".join(str(x) for x in locs[:3]) if locs else "Worldwide / Remote"
        cats = ", ".join(str(x) for x in (job.get("categories") or [])[:5])
        full_desc = strip_html(job.get("description") or job.get("excerpt") or "")
        excerpt = strip_html(job.get("excerpt") or full_desc)[:320]
        full_hay = f"{title} {company} {loc} {cats} {full_desc[:2500]}"
        if _SPAM_RE.search(full_hay):
            continue
        smin, smax = job.get("minSalary"), job.get("maxSalary")
        curr = job.get("currency") or "USD"
        salary = f"{curr} {int(smin):,}–{int(smax):,}" if smin and smax else _extract_salary(full_desc[:800])
        pub = ""
        if job.get("pubDate"):
            try:
                pub = datetime.fromtimestamp(float(job["pubDate"]), tz=timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        out.append(
            (
                JobLead(
                    title=title,
                    url=j_url,
                    company=company,
                    source_name="Himalayas",
                    track=_classify_track(title, f"{cats} {full_desc[:500]}"),
                    location=loc,
                    is_remote=True,
                    visa_friendly=(not locs) or any(k in loc.lower() for k in _VISA_KWS),
                    salary=salary,
                    summary=excerpt,
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _scan_arbeitnow() -> list[tuple[JobLead, str]]:
    data = fetch_json("https://www.arbeitnow.com/api/job-board-api", timeout=10)
    out: list[tuple[JobLead, str]] = []
    for job in (data.get("data") or [])[:75]:
        title = strip_html(job.get("title") or "")
        j_url = (job.get("url") or "").strip()
        if not title or not j_url:
            continue
        company = strip_html(job.get("company_name") or "Company")
        loc = strip_html(job.get("location") or "") or "Europe / Remote"
        full_desc = strip_html(job.get("description") or "")
        tags = ", ".join(str(t) for t in (job.get("tags") or []))
        full_hay = f"{title} {company} {loc} {tags} {full_desc[:2500]}"
        if _SPAM_RE.search(full_hay):
            continue
        is_remote = bool(job.get("remote"))
        pub = ""
        if job.get("created_at"):
            try:
                pub = datetime.fromtimestamp(float(job["created_at"]), tz=timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                pass
        loc_l = f"{loc} {full_desc[:600]}".lower()
        out.append(
            (
                JobLead(
                    title=title,
                    url=j_url,
                    company=company,
                    source_name="Arbeitnow (EU/Remote)",
                    track=_classify_track(title, full_desc[:600]),
                    location=f"Remote · {loc}" if is_remote else loc,
                    is_remote=is_remote,
                    visa_friendly=any(k in loc_l for k in _VISA_KWS) or is_remote,
                    salary=_extract_salary(full_desc[:1000]),
                    summary=full_desc[:320],
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _scan_weworkremotely() -> list[tuple[JobLead, str]]:
    """Fetch fresh All-Remote, Marketing/Social, Design, and Programming RSS feeds from We Work Remotely."""
    feeds = [
        ("WeWorkRemotely", "https://weworkremotely.com/remote-jobs.rss", "general"),
        ("WeWorkRemotely Marketing", "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss", "marketing"),
        ("WeWorkRemotely Design", "https://weworkremotely.com/categories/remote-design-jobs.rss", "design"),
        ("WeWorkRemotely Dev", "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss", "engineering"),
    ]
    out: list[tuple[JobLead, str]] = []
    seen: set[str] = set()
    for src_name, rss_url, default_track in feeds:
        try:
            status, _, body = fetch_raw(rss_url, timeout=10)
            if status >= 400 or not body.strip():
                continue
            root = ET.fromstring(body)
        except Exception:
            continue
        for item in root.findall(".//item")[:35]:
            raw_title = strip_html(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            if not raw_title or not link or link in seen:
                continue
            seen.add(link)
            company = ""
            title = raw_title
            if ":" in raw_title:
                parts = raw_title.split(":", 1)
                company = parts[0].strip()
                title = parts[1].strip() or raw_title
            full_desc = strip_html(item.findtext("description") or "")
            region = strip_html(item.findtext("region") or "") or "Anywhere / Remote"
            pub = normalize_date_iso(item.findtext("pubDate"))
            full_hay = f"{title} {company} {region} {full_desc[:2000]}"
            if _SPAM_RE.search(full_hay):
                continue
            track = _classify_track(title, full_desc[:500])
            if track == "general" and default_track != "general":
                track = default_track
            out.append(
                (
                    JobLead(
                        title=title,
                        url=link,
                        company=company or "Remote Company",
                        source_name=src_name,
                        track=track,
                        location=region,
                        is_remote=True,
                        visa_friendly=any(k in region.lower() for k in _VISA_KWS),
                        salary=_extract_salary(full_desc[:900]),
                        summary=full_desc[:320],
                        published_at=pub,
                    ),
                    full_hay,
                )
            )
    return out


def _scan_workingnomads() -> list[tuple[JobLead, str]]:
    """Fetch live remote jobs from Working Nomads public API."""
    data = fetch_json("https://www.workingnomads.com/api/exposed_jobs/", timeout=10)
    if not isinstance(data, list):
        return []
    out: list[tuple[JobLead, str]] = []
    for job in data[:120]:
        if not isinstance(job, dict):
            continue
        title = strip_html(job.get("title") or "")
        j_url = (job.get("url") or "").strip()
        if not title or not j_url:
            continue
        company = strip_html(job.get("company_name") or "Remote Company")
        loc = strip_html(job.get("location") or "") or "Worldwide / Remote"
        cat = strip_html(job.get("category_name") or "")
        tags = strip_html(job.get("tags") or "")
        full_desc = strip_html(job.get("description") or "")
        full_hay = f"{title} {company} {loc} {cat} {tags} {full_desc[:2200]}"
        if _SPAM_RE.search(full_hay):
            continue
        pub = str(job.get("pub_date") or "")[:10]
        loc_l = f"{loc} {full_desc[:500]}".lower()
        out.append(
            (
                JobLead(
                    title=title,
                    url=j_url,
                    company=company,
                    source_name="Working Nomads",
                    track=_classify_track(title, f"{cat} {tags} {full_desc[:500]}"),
                    location=loc,
                    is_remote=True,
                    visa_friendly=any(k in loc_l for k in _VISA_KWS),
                    salary=_extract_salary(full_desc[:900]),
                    summary=(f"[{cat}] " if cat else "") + full_desc[:300],
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _parse_generic_job_rss(
    rss_url: str,
    source_name: str,
    *,
    default_loc: str = "Worldwide / Remote",
    limit: int = 45,
) -> list[tuple[JobLead, str]]:
    status, _, body = fetch_raw(rss_url, timeout=10)
    if status >= 400 or not body.strip():
        return []
    # Sanitize stray unescaped '&' characters that break strict XML parsers on some RSS feeds
    safe_xml = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", body)
    root = ET.fromstring(safe_xml)
    out: list[tuple[JobLead, str]] = []
    seen: set[str] = set()
    for item in root.findall(".//item")[:limit]:
        raw_title = strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        if not raw_title or not link or link in seen:
            continue
        seen.add(link)
        company = "Remote Company"
        title = raw_title
        for sep in (" at ", " - ", " — ", ": "):
            if sep in raw_title:
                parts = raw_title.split(sep, 1)
                if sep == ": ":
                    company, title = parts[0].strip(), parts[1].strip() or raw_title
                else:
                    title, company = parts[0].strip(), parts[1].strip() or company
                break
        full_desc = strip_html(item.findtext("description") or "")
        pub = normalize_date_iso(item.findtext("pubDate"))
        full_hay = f"{title} {company} {default_loc} {full_desc[:2200]}"
        if _SPAM_RE.search(full_hay):
            continue
        loc_l = f"{default_loc} {full_desc[:500]}".lower()
        out.append(
            (
                JobLead(
                    title=title,
                    url=link,
                    company=company,
                    source_name=source_name,
                    track=_classify_track(title, full_desc[:500]),
                    location=default_loc,
                    is_remote=True,
                    visa_friendly=any(k in loc_l for k in _VISA_KWS),
                    salary=_extract_salary(f"{title} {full_desc[:900]}"),
                    summary=full_desc[:320] or f"Live remote job from {source_name}.",
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _scan_jobspresso() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://jobspresso.co/feed/?post_type=job_listing",
        "Jobspresso",
        default_loc="Remote / International",
        limit=45,
    )


def _scan_realworkfromanywhere() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://realworkfromanywhere.com/rss.xml",
        "RealWorkFromAnywhere",
        default_loc="Worldwide / Work From Anywhere",
        limit=55,
    )


def _scan_nodesk() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://nodesk.co/remote-jobs/index.xml",
        "NoDesk",
        default_loc="Worldwide / Remote",
        limit=35,
    )


def _scan_authenticjobs() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://authenticjobs.com/feed/",
        "Authentic Jobs",
        default_loc="Remote / Hybrid",
        limit=35,
    )


def _scan_cryptojobs() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://cryptocurrencyjobs.co/index.xml",
        "CryptocurrencyJobs",
        default_loc="Worldwide / Remote",
        limit=35,
    )


def _scan_nature_careers() -> list[tuple[JobLead, str]]:
    """Official Nature Careers RSS — top global Medical, Biomedical & Academic Research roles."""
    items = _parse_generic_job_rss(
        "https://www.nature.com/naturecareers/jobsrss/",
        "Nature Careers",
        default_loc="International / Academic",
        limit=35,
    )
    out: list[tuple[JobLead, str]] = []
    for job, hay in items:
        if job.track == "general":
            job.track = "research"
        job.is_remote = "remote" in hay.lower()
        out.append((job, hay))
    return out


def _scan_science_careers() -> list[tuple[JobLead, str]]:
    """Official Science Careers (AAAS) RSS — Medical, Biotech, Clinical & Lab Research jobs."""
    items = _parse_generic_job_rss(
        "https://jobs.sciencecareers.org/jobsrss/",
        "Science Careers (AAAS)",
        default_loc="International / Research",
        limit=35,
    )
    out: list[tuple[JobLead, str]] = []
    for job, hay in items:
        if job.track == "general":
            job.track = "medical" if any(k in hay.lower() for k in ("medic", "clinic", "health", "bio", "pharma")) else "research"
        job.is_remote = "remote" in hay.lower()
        out.append((job, hay))
    return out


def _scan_landing_jobs() -> list[tuple[JobLead, str]]:
    """Landing.jobs Public API — European & Remote Tech, Design, Marketing & Product jobs."""
    data = fetch_json("https://landing.jobs/api/v1/jobs.json", timeout=10)
    if not isinstance(data, list):
        return []
    out: list[tuple[JobLead, str]] = []
    for job in data[:60]:
        if not isinstance(job, dict):
            continue
        jid = job.get("id")
        title = strip_html(job.get("title") or "")
        j_url = (job.get("url") or (f"https://landing.jobs/jobs/{jid}" if jid else "")).strip()
        if not title or not j_url:
            continue
        desc = strip_html((job.get("role_description") or "") + " " + (job.get("main_requirements") or ""))
        reloc = bool(job.get("relocation_paid"))
        is_rem = bool(job.get("remote")) or "remote" in desc.lower()
        loc = "Remote · Europe" if is_rem else ("Europe (Relocation Paid)" if reloc else "Europe")
        curr = job.get("currency_code") or "EUR"
        smin, smax = job.get("gross_salary_low"), job.get("gross_salary_high")
        salary = f"{curr} {int(smin):,}–{int(smax):,}" if smin and smax else _extract_salary(desc[:900])
        pub = str(job.get("updated_at") or job.get("published_at") or "")[:10]
        full_hay = f"{title} {loc} {desc[:2000]}"
        if _SPAM_RE.search(full_hay):
            continue
        out.append(
            (
                JobLead(
                    title=title,
                    url=j_url,
                    company="Landing.jobs Employer",
                    source_name="Landing.jobs (EU)",
                    track=_classify_track(title, desc[:500]),
                    location=loc,
                    is_remote=is_rem,
                    visa_friendly=reloc or is_rem or any(k in desc.lower()[:600] for k in _VISA_KWS),
                    salary=salary,
                    summary=desc[:320],
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _scan_remotefirstjobs() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://remotefirstjobs.com/remote-jobs.rss",
        "RemoteFirstJobs",
        default_loc="Worldwide / Remote-First",
        limit=45,
    )


def _scan_remoteworkhub() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://www.remoteworkhub.com/feed/",
        "RemoteWorkHub",
        default_loc="Worldwide / Remote",
        limit=35,
    )


def _scan_berlinstartupjobs() -> list[tuple[JobLead, str]]:
    items = _parse_generic_job_rss(
        "https://berlinstartupjobs.com/feed/",
        "BerlinStartupJobs",
        default_loc="Berlin / Remote EU",
        limit=35,
    )
    out: list[tuple[JobLead, str]] = []
    for job, hay in items:
        job.is_remote = "remote" in hay.lower()
        out.append((job, hay))
    return out


def _scan_python_org_jobs() -> list[tuple[JobLead, str]]:
    items = _parse_generic_job_rss(
        "https://www.python.org/jobs/feed/rss/",
        "Python.org Jobs",
        default_loc="Global / Remote",
        limit=35,
    )
    out: list[tuple[JobLead, str]] = []
    for job, hay in items:
        if job.track == "general":
            job.track = "engineering"
        job.is_remote = "remote" in hay.lower() or "telecommute" in hay.lower()
        out.append((job, hay))
    return out


def _scan_wordpress_jobs() -> list[tuple[JobLead, str]]:
    return _parse_generic_job_rss(
        "https://jobs.wordpress.net/feed/",
        "WordPress Jobs",
        default_loc="Worldwide / Remote",
        limit=35,
    )


def _scan_golangprojects() -> list[tuple[JobLead, str]]:
    items = _parse_generic_job_rss(
        "https://www.golangprojects.com/rss.xml",
        "GolangProjects",
        default_loc="Global / Remote",
        limit=25,
    )
    out: list[tuple[JobLead, str]] = []
    for job, hay in items:
        if job.track == "general":
            job.track = "engineering"
        job.is_remote = "remote" in hay.lower()
        out.append((job, hay))
    return out


_GREENHOUSE_BOARDS: list[tuple[str, str, str]] = [
    ("gitlab", "GitLab", "Global"),
    ("wikimedia", "Wikimedia Foundation", "Global"),
    ("reddit", "Reddit", "North America"),
    ("discord", "Discord", "North America"),
    ("cloudflare", "Cloudflare", "Global"),
    ("duolingo", "Duolingo", "Global"),
    ("figma", "Figma", "Global"),
    ("coinbase", "Coinbase", "Global"),
    ("airbnb", "Airbnb", "Global"),
    ("stripe", "Stripe", "Global"),
    ("anthropic", "Anthropic", "North America"),
    ("datadog", "Datadog", "Global"),
    ("brex", "Brex", "North America"),
    ("flexport", "Flexport", "Global"),
    ("instacart", "Instacart", "North America"),
    ("doordash", "DoorDash", "Global"),
    ("lyft", "Lyft", "North America"),
    ("robinhood", "Robinhood", "North America"),
    ("chime", "Chime", "North America"),
    ("okta", "Okta", "Global"),
    ("mongodb", "MongoDB", "Global"),
    ("hubspot", "HubSpot", "Global"),
    ("gusto", "Gusto", "North America"),
    ("toast", "Toast", "North America"),
    ("squarespace", "Squarespace", "Global"),
    ("grammarly", "Grammarly", "Global"),
    ("coursera", "Coursera", "Global"),
    ("khanacademy", "Khan Academy", "North America"),
    ("modernatx", "Moderna", "Global"),
    ("tempus", "Tempus Health", "North America"),
    ("flatironhealth", "Flatiron Health", "North America"),
    ("oscar", "Oscar Health", "North America"),
    ("zocdoc", "Zocdoc", "North America"),
    ("watershed", "Watershed Climate", "Global"),
    ("sunrun", "Sunrun Energy", "North America"),
    ("rivian", "Rivian Automotive", "North America"),
]


def _scan_greenhouse_boards(limit_boards: int | None = None) -> list[tuple[JobLead, str]]:
    """Poll official Greenhouse public JSON career boards of 36 global multi-sector companies."""
    out: list[tuple[JobLead, str]] = []
    boards = _GREENHOUSE_BOARDS[:limit_boards] if limit_boards else _GREENHOUSE_BOARDS

    def _one(slug: str, label: str, region: str) -> list[tuple[JobLead, str]]:
        sid = f"jobs_gh_{slug}"

        def _fetch() -> list[tuple[JobLead, str]]:
            data = fetch_cached_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=7)
            res: list[tuple[JobLead, str]] = []
            for job in (data.get("jobs") or [])[:30]:
                title = strip_html(job.get("title") or "")
                j_url = (job.get("absolute_url") or "").strip()
                if not title or not j_url:
                    continue
                loc = strip_html((job.get("location") or {}).get("name") or "") or f"{region} / Check listing"
                company = strip_html(job.get("company_name") or label)
                pub = str(job.get("first_published") or job.get("updated_at") or "")[:10]
                loc_low = loc.lower()
                wm = normalize_work_mode(loc, title)
                is_rem = wm == "remote"
                disc, _ = classify_work_discipline(title, company)
                full_hay = f"{title} {company} {loc} {region}"
                res.append(
                    (
                        JobLead(
                            title=title,
                            url=j_url,
                            company=company,
                            source_name=f"Direct ({label})",
                            source_tier="official_api",
                            track=_classify_track(title, company),
                            discipline=disc,
                            location=loc,
                            is_remote=is_rem,
                            work_mode=wm,
                            visa_friendly=is_rem or any(k in loc_low for k in ("global", "anywhere", "worldwide")),
                            salary="See official career page",
                            summary=f"Direct official opening at {company} ({loc}).",
                            published_at=pub,
                        ),
                        full_hay,
                    )
                )
            return res

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    with ThreadPoolExecutor(max_workers=12) as pool:
        for fut in as_completed([pool.submit(_one, s, l, r) for s, l, r in boards]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


_LEVER_BOARDS: list[tuple[str, str, str]] = [
    ("palantir", "Palantir", "Global"),
    ("wealthsimple", "Wealthsimple", "North America"),
    ("plaid", "Plaid", "North America"),
    ("netflix", "Netflix", "Global"),
    ("atlassian", "Atlassian", "Global"),
    ("n26", "N26 Bank", "Europe"),
    ("bolt", "Bolt Mobility", "Europe"),
    ("vinted", "Vinted", "Europe"),
    ("spotify", "Spotify", "Global"),
    ("klarna", "Klarna", "Europe"),
    ("zoox", "Zoox Robotics", "North America"),
    ("color", "Color Health", "North America"),
    ("benchling", "Benchling Biotech", "Global"),
    ("k Health", "K Health", "North America"),
    ("whoop", "WHOOP", "North America"),
    ("outreach", "Outreach", "North America"),
    ("niantic", "Niantic", "Global"),
    ("canva", "Canva", "Asia-Pacific"),
]


def _scan_lever_boards() -> list[tuple[JobLead, str]]:
    """Poll official Lever public JSON career boards (auto-quarantines any migrated boards)."""
    out: list[tuple[JobLead, str]] = []

    def _one(slug: str, label: str, region: str) -> list[tuple[JobLead, str]]:
        clean_slug = slug.lower().replace(" ", "")
        sid = f"jobs_lever_{clean_slug}"

        def _fetch() -> list[tuple[JobLead, str]]:
            data = fetch_cached_json(f"https://api.lever.co/v0/postings/{clean_slug}?mode=json", timeout=7)
            if not isinstance(data, list):
                return []
            res: list[tuple[JobLead, str]] = []
            for job in data[:25]:
                title = strip_html(job.get("text") or "")
                j_url = (job.get("hostedUrl") or job.get("applyUrl") or "").strip()
                if not title or not j_url:
                    continue
                cats = job.get("categories") or {}
                loc = strip_html(cats.get("location") or "") or f"{region} / Check listing"
                team = strip_html(cats.get("team") or cats.get("department") or "")
                wp = str(job.get("workplaceType") or "")
                wm = normalize_work_mode(loc, f"{wp} {title}")
                pub = normalize_date_iso(job.get("createdAt"))
                desc = strip_html(job.get("descriptionPlain") or "")[:320]
                sal, cur = normalize_salary_currency(desc, "See official career page")
                disc, _ = classify_work_discipline(title, f"{team} {desc}")
                full_hay = f"{title} {label} {team} {loc} {desc}"
                res.append(
                    (
                        JobLead(
                            title=title,
                            url=j_url,
                            company=label,
                            source_name=f"Lever ({label})",
                            source_tier="official_api",
                            track=_classify_track(title, f"{team} {desc}"),
                            discipline=disc,
                            location=loc,
                            is_remote=(wm == "remote"),
                            work_mode=wm,
                            visa_friendly=(wm == "remote") or any(k in full_hay.lower() for k in _VISA_KWS),
                            salary=sal,
                            currency=cur,
                            summary=desc or f"Direct official opening at {label} ({team or loc}).",
                            published_at=pub,
                        ),
                        full_hay,
                    )
                )
            return res

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    with ThreadPoolExecutor(max_workers=10) as pool:
        for fut in as_completed([pool.submit(_one, s, l, r) for s, l, r in _LEVER_BOARDS]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


_ASHBY_BOARDS: list[tuple[str, str, str]] = [
    ("linear", "Linear", "Global"),
    ("notion", "Notion", "Global"),
    ("elevenlabs", "ElevenLabs", "Global"),
    ("ramp", "Ramp Finance", "North America"),
    ("deel", "Deel", "Global"),
    ("vercel", "Vercel", "Global"),
    ("supabase", "Supabase", "Global"),
    ("posthog", "PostHog", "Global"),
    ("replit", "Replit", "North America"),
    ("cohere", "Cohere", "Global"),
    ("scale", "Scale AI", "North America"),
    ("perplexity", "Perplexity", "North America"),
    ("anysphere", "Cursor (Anysphere)", "North America"),
    ("harvey", "Harvey Legal AI", "Global"),
    ("alan", "Alan Health", "Europe"),
]


def _scan_ashby_boards() -> list[tuple[JobLead, str]]:
    """Poll official Ashby public JSON career boards of 15 global remote-first companies."""
    out: list[tuple[JobLead, str]] = []

    def _one(slug: str, label: str, region: str) -> list[tuple[JobLead, str]]:
        sid = f"jobs_ashby_{slug}"

        def _fetch() -> list[tuple[JobLead, str]]:
            data = fetch_cached_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=7)
            res: list[tuple[JobLead, str]] = []
            for job in (data.get("jobs") or [])[:30]:
                title = strip_html(job.get("title") or "")
                jid = job.get("id") or ""
                j_url = (job.get("jobUrl") or job.get("applyUrl") or (f"https://jobs.ashbyhq.com/{slug}/{jid}" if jid else "")).strip()
                if not title or not j_url:
                    continue
                dept = strip_html(job.get("department") or "")
                team = strip_html(job.get("team") or "")
                loc = strip_html(job.get("location") or "") or f"{region} / Remote"
                wp = str(job.get("workplaceType") or "")
                wm = "remote" if bool(job.get("isRemote")) else normalize_work_mode(loc, wp)
                pub = str(job.get("publishedAt") or "")[:10]
                summary = f"Direct official opening at {label} ({dept or team or 'Core Team'} · {loc})."
                disc, _ = classify_work_discipline(title, f"{dept} {team}")
                full_hay = f"{title} {label} {dept} {team} {loc}"
                res.append(
                    (
                        JobLead(
                            title=title,
                            url=j_url,
                            company=label,
                            source_name=f"Ashby ({label})",
                            source_tier="official_api",
                            track=_classify_track(title, f"{dept} {team}"),
                            discipline=disc,
                            location=f"Remote · {loc}" if wm == "remote" and "remote" not in loc.lower() else loc,
                            is_remote=(wm == "remote"),
                            work_mode=wm,
                            visa_friendly=(wm == "remote"),
                            salary="See official career page",
                            summary=summary,
                            published_at=pub,
                        ),
                        full_hay,
                    )
                )
            return res

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    with ThreadPoolExecutor(max_workers=10) as pool:
        for fut in as_completed([pool.submit(_one, s, l, r) for s, l, r in _ASHBY_BOARDS]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


_SMARTRECRUITERS_BOARDS: list[tuple[str, str, str]] = [
    ("Visa", "Visa", "Global"),
    ("BoschGroup", "Bosch", "Global"),
    ("IKEA", "IKEA Retail & Logistics", "Global"),
    ("Adidas", "Adidas", "Global"),
    ("Skechers", "Skechers", "Global"),
    ("PublicisGroupe", "Publicis Groupe", "Global"),
    ("Experian", "Experian Finance", "Global"),
    ("McDonaldsCorporation", "McDonald's Corporate", "Global"),
    ("AveryDennison", "Avery Dennison Manufacturing", "Global"),
    ("Square", "Block / Square", "Global"),
]


def _scan_smartrecruiters_boards(clean_kws: list[str]) -> list[tuple[JobLead, str]]:
    """Poll official SmartRecruiters public JSON career APIs across retail, manufacturing, finance, logistics & corporate."""
    out: list[tuple[JobLead, str]] = []
    q_param = f"&q={urllib.parse.quote(clean_kws[0])}" if clean_kws else ""

    def _one(slug: str, label: str, region: str) -> list[tuple[JobLead, str]]:
        sid = f"jobs_sr_{slug.lower()}"

        def _fetch() -> list[tuple[JobLead, str]]:
            url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=20{q_param}"
            data = fetch_cached_json(url, timeout=7)
            res: list[tuple[JobLead, str]] = []
            for item in (data.get("content") or [])[:20]:
                title = strip_html(item.get("name") or "")
                jid = item.get("id") or ""
                if not title or not jid:
                    continue
                j_url = f"https://jobs.smartrecruiters.com/{slug}/{jid}"
                loc_d = item.get("location") or {}
                loc_parts = [loc_d.get("city") or "", loc_d.get("country") or ""]
                loc = ", ".join(p for p in loc_parts if p) or region
                dept = strip_html((item.get("department") or {}).get("label") or "")
                is_rem = bool(loc_d.get("remote")) or "remote" in loc.lower()
                wm = "remote" if is_rem else normalize_work_mode(loc, title)
                pub = normalize_date_iso(item.get("releasedDate"))
                disc, _ = classify_work_discipline(title, dept)
                full_hay = f"{title} {label} {dept} {loc} {region}"
                res.append(
                    (
                        JobLead(
                            title=title,
                            url=j_url,
                            company=label,
                            source_name=f"Enterprise ({label})",
                            source_tier="official_api",
                            track=_classify_track(title, dept),
                            discipline=disc,
                            location=loc,
                            is_remote=(wm == "remote"),
                            work_mode=wm,
                            visa_friendly=(wm == "remote") or ("relocat" in full_hay.lower()),
                            salary="See official career page",
                            summary=f"Official enterprise role at {label} ({dept or 'Operations'} · {loc}).",
                            published_at=pub,
                        ),
                        full_hay,
                    )
                )
            return res

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    with ThreadPoolExecutor(max_workers=8) as pool:
        for fut in as_completed([pool.submit(_one, s, l, r) for s, l, r in _SMARTRECRUITERS_BOARDS]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


_REGIONAL_SECTOR_FEEDS: list[tuple[str, str, str, str, str]] = [
    # (source_id, display_name, rss_url, default_loc, region)
    ("jobs_rss_highered", "HigherEdJobs (Academia)", "https://www.higheredjobs.com/rss/articleFeed.cfm", "Global Universities", "North America"),
    ("jobs_rss_jobsacuk", "jobs.ac.uk (UK Academia)", "https://www.jobs.ac.uk/jobs/academic/?format=rss", "United Kingdom / Global", "Europe"),
    ("jobs_rss_academicpositions", "AcademicPositions (EU)", "https://academicpositions.com/jobs.rss", "Europe / International", "Europe"),
    ("jobs_rss_eurosciencejobs", "EuroScienceJobs", "https://www.eurosciencejobs.com/rss", "Europe", "Europe"),
    ("jobs_rss_devex_ngo", "DevNetJobs (UN & NGO)", "https://www.devnetjobs.org/rss/rss.xml", "Global / Developing Markets", "Global"),
    ("jobs_rss_climatebase", "Climate / Energy Jobs RSS", "https://www.greenjobs.co.uk/rss/alljobs.xml", "UK / Europe / Remote", "Europe"),
    ("jobs_rss_wework_cust", "WWR Customer Support", "https://weworkremotely.com/categories/remote-customer-support-jobs.rss", "Worldwide / Remote", "Global"),
    ("jobs_rss_wework_finance", "WWR Finance & Legal", "https://weworkremotely.com/categories/remote-finance-and-legal-jobs.rss", "Worldwide / Remote", "Global"),
    ("jobs_rss_wework_sales", "WWR Sales & Marketing", "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss", "Worldwide / Remote", "Global"),
    ("jobs_rss_wework_mgmt", "WWR Management & Exec", "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss", "Worldwide / Remote", "Global"),
]


def _scan_regional_sector_feeds() -> list[tuple[JobLead, str]]:
    """Poll additional regional, academic, NGO, finance, legal, climate & support RSS feeds."""
    out: list[tuple[JobLead, str]] = []

    def _one(sid: str, label: str, url: str, default_loc: str, region: str) -> list[tuple[JobLead, str]]:
        def _fetch() -> list[tuple[JobLead, str]]:
            pairs = _parse_generic_job_rss(url, label, default_loc=default_loc, limit=25)
            for j, _ in pairs:
                j.source_tier = "rss_atom"
            return pairs

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    with ThreadPoolExecutor(max_workers=8) as pool:
        for fut in as_completed([pool.submit(_one, *row) for row in _REGIONAL_SECTOR_FEEDS]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


def _register_all_job_sources() -> None:
    """Register all 105+ live job sources declaratively into SOURCE_REGISTRY."""
    core_boards = [
        SourceDescriptor("jobs_themuse", "The Muse (All Industries)", "jobs", "official_api", "https://www.themuse.com/api/public/jobs", fields=("all_fields",), regions=("Global", "North America")),
        SourceDescriptor("jobs_reliefweb", "UN / ReliefWeb Global", "jobs", "official_api", "https://api.reliefweb.int/v1/jobs", fields=("all_fields", "healthcare_allied", "logistics_supply_chain", "legal_compliance"), regions=("Global", "MENA", "Africa", "South Asia", "Latin America")),
        SourceDescriptor("jobs_remoteok", "RemoteOK", "jobs", "official_api", "https://remoteok.com/api", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_remotive", "Remotive", "jobs", "official_api", "https://remotive.com/api/remote-jobs", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_jobicy", "Jobicy", "jobs", "official_api", "https://jobicy.com/api/v2/remote-jobs", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_himalayas", "Himalayas", "jobs", "official_api", "https://himalayas.app/jobs/api", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_himalayas_search", "Himalayas Live Search", "jobs", "official_api", "https://himalayas.app/jobs/api/search", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_arbeitnow", "Arbeitnow (EU & Global)", "jobs", "official_api", "https://www.arbeitnow.com/api/job-board-api", fields=("all_fields",), regions=("Europe", "Global")),
        SourceDescriptor("jobs_wwr", "We Work Remotely", "jobs", "rss_atom", "https://weworkremotely.com/remote-jobs.rss", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_workingnomads", "Working Nomads", "jobs", "official_api", "https://www.workingnomads.com/api/exposed_jobs/", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_jobspresso", "Jobspresso", "jobs", "rss_atom", "https://jobspresso.co/feed/?post_type=job_listing", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_rwfa", "RealWorkFromAnywhere", "jobs", "rss_atom", "https://www.realworkfromanywhere.com/rss.xml", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_nodesk", "NoDesk", "jobs", "rss_atom", "https://nodesk.co/remote-jobs/index.xml", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_authentic", "Authentic Jobs", "jobs", "rss_atom", "https://authenticjobs.com/feed/", fields=("design_cad_3d", "software_devops", "marketing_content"), regions=("Global",)),
        SourceDescriptor("jobs_crypto", "CryptocurrencyJobs", "jobs", "rss_atom", "https://cryptocurrencyjobs.co/index.xml", fields=("software_devops", "marketing_content", "accounting_finance"), regions=("Global",)),
        SourceDescriptor("jobs_nature", "Nature Careers", "jobs", "rss_atom", "https://www.nature.com/naturecareers/jobsrss/", fields=("research_grant_writing", "healthcare_allied"), regions=("Global",)),
        SourceDescriptor("jobs_science", "Science Careers (AAAS)", "jobs", "rss_atom", "https://jobs.sciencecareers.org/jobsrss/", fields=("research_grant_writing", "healthcare_allied"), regions=("Global",)),
        SourceDescriptor("jobs_landing", "Landing.jobs (EU)", "jobs", "official_api", "https://landing.jobs/api/v1/jobs.json", fields=("software_devops", "data_ai_ml"), regions=("Europe",)),
        SourceDescriptor("jobs_remotefirst", "RemoteFirstJobs", "jobs", "rss_atom", "https://remotefirstjobs.com/remote-jobs.rss", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_remoteworkhub", "RemoteWorkHub", "jobs", "rss_atom", "https://www.remoteworkhub.com/feed/", fields=("all_fields",), regions=("Global",)),
        SourceDescriptor("jobs_berlin", "BerlinStartupJobs", "jobs", "rss_atom", "https://berlinstartupjobs.com/feed/", fields=("all_fields",), regions=("Europe",)),
        SourceDescriptor("jobs_python", "Python.org Jobs", "jobs", "rss_atom", "https://www.python.org/jobs/feed/rss/", fields=("software_devops", "data_ai_ml"), regions=("Global",)),
        SourceDescriptor("jobs_wp", "WordPress Jobs", "jobs", "rss_atom", "https://jobs.wordpress.net/feed/", fields=("software_devops", "design_cad_3d", "marketing_content"), regions=("Global",)),
        SourceDescriptor("jobs_golang", "GolangProjects", "jobs", "rss_atom", "https://www.golangprojects.com/rss.xml", fields=("software_devops",), regions=("Global",)),
    ]
    SOURCE_REGISTRY.register_many(core_boards)
    for sid, label, url, _, region in _REGIONAL_SECTOR_FEEDS:
        SOURCE_REGISTRY.register(SourceDescriptor(sid, label, "jobs", "rss_atom", url, fields=("all_fields",), regions=(region,)))
    for slug, label, region in _GREENHOUSE_BOARDS:
        SOURCE_REGISTRY.register(SourceDescriptor(f"jobs_gh_{slug}", f"Greenhouse: {label}", "jobs", "official_api", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", fields=("all_fields",), regions=(region,)))
    for slug, label, region in _LEVER_BOARDS:
        clean_slug = slug.lower().replace(" ", "")
        SOURCE_REGISTRY.register(SourceDescriptor(f"jobs_lever_{clean_slug}", f"Lever: {label}", "jobs", "official_api", f"https://api.lever.co/v0/postings/{clean_slug}?mode=json", fields=("all_fields",), regions=(region,)))
    for slug, label, region in _ASHBY_BOARDS:
        SOURCE_REGISTRY.register(SourceDescriptor(f"jobs_ashby_{slug}", f"Ashby: {label}", "jobs", "official_api", f"https://api.ashbyhq.com/posting-api/job-board/{slug}", fields=("all_fields",), regions=(region,)))
    for slug, label, region in _SMARTRECRUITERS_BOARDS:
        SOURCE_REGISTRY.register(SourceDescriptor(f"jobs_sr_{slug.lower()}", f"SmartRecruiters: {label}", "jobs", "official_api", f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", fields=("all_fields",), regions=(region,)))


_register_all_job_sources()


def _scan_themuse(clean_kws: list[str]) -> list[tuple[JobLead, str]]:
    """Fetch live multi-industry global jobs from The Muse public API (Finance, Education, Healthcare, Legal, HR, Sales, Hospitality, Tech, etc.)."""
    urls = [
        "https://www.themuse.com/api/public/jobs?page=1",
        "https://www.themuse.com/api/public/jobs?page=2",
    ]
    # Add targeted category queries when user searches specific non-tech/worldwide fields
    joined = " ".join(clean_kws)
    cat_map = {
        "account": "Accounting",
        "finance": "Account Management",
        "sales": "Sales",
        "support": "Customer Service",
        "teacher": "Education",
        "educat": "Education",
        "hr": "Human Resources and Recruitment",
        "recruit": "Human Resources and Recruitment",
        "legal": "Legal Services",
        "lawyer": "Legal Services",
        "health": "Healthcare",
        "nurse": "Healthcare",
        "doctor": "Healthcare",
        "market": "Marketing",
        "social media": "Marketing",
        "design": "Design",
        "operat": "Business Operations",
        "write": "Writing and Editing",
        "editor": "Writing and Editing",
        "retail": "Retail",
        "hospitality": "Food and Hospitality Services",
        "chef": "Food and Hospitality Services",
    }
    for key, muse_cat in cat_map.items():
        if key in joined:
            u = f"https://www.themuse.com/api/public/jobs?category={urllib.parse.quote(muse_cat)}&page=1"
            if u not in urls:
                urls.append(u)
            if len(urls) >= 4:
                break

    out: list[tuple[JobLead, str]] = []
    seen: set[str] = set()
    for url in urls:
        try:
            data = fetch_json(url, timeout=9)
        except Exception:
            continue
        for item in (data.get("results") or [])[:25]:
            title = strip_html(item.get("name") or "")
            j_url = ((item.get("refs") or {}).get("landing_page") or "").strip()
            if not title or not j_url or j_url in seen:
                continue
            seen.add(j_url)
            company = strip_html((item.get("company") or {}).get("name") or "Company")
            locs = [strip_html(l.get("name") or "") for l in (item.get("locations") or []) if l.get("name")]
            loc_str = ", ".join(locs[:2]) or "Worldwide / Flexible"
            cats = ", ".join(strip_html(c.get("name") or "") for c in (item.get("categories") or [])[:3])
            full_desc = strip_html(item.get("contents") or "")
            summary = f"{cats}. {full_desc[:260]}".strip(". ") if cats else full_desc[:300]
            full_hay = f"{title} {company} {loc_str} {cats} {full_desc[:2200]}"
            if _SPAM_RE.search(full_hay):
                continue
            is_rem = any(k in loc_str.lower() for k in ("remote", "flexible", "anywhere", "worldwide"))
            pub = normalize_date_iso(item.get("publication_date"))
            out.append(
                (
                    JobLead(
                        title=title,
                        url=j_url,
                        company=company,
                        source_name="The Muse (All Industries)",
                        track=_classify_track(title, f"{cats} {full_desc[:400]}"),
                        location=loc_str,
                        is_remote=is_rem,
                        visa_friendly=is_rem or any(k in full_hay.lower() for k in _VISA_KWS),
                        salary=_extract_salary(full_desc[:1000]),
                        summary=summary or f"{title} at {company} ({loc_str}).",
                        published_at=pub,
                    ),
                    full_hay,
                )
            )
    return out


def _scan_reliefweb_global_jobs(clean_kws: list[str]) -> list[tuple[JobLead, str]]:
    """Fetch live international jobs across 150+ countries & all sectors from UN ReliefWeb Public API."""
    params: dict[str, object] = {
        "appname": "uniapply-global",
        "limit": 45,
        "preset": "latest",
        "fields[include][]": ["title", "url", "date.created", "country.name", "source.name", "career_categories.name", "body"],
    }
    if clean_kws:
        params["query[value]"] = clean_kws[0]
    url = f"https://api.reliefweb.int/v1/jobs?{urllib.parse.urlencode(params, doseq=True)}"
    try:
        data = fetch_json(url, timeout=10)
    except Exception:
        return []

    out: list[tuple[JobLead, str]] = []
    for row in (data.get("data") or [])[:45]:
        f = row.get("fields") or {}
        title = strip_html(f.get("title") or "")
        j_url = (f.get("url") or "").strip()
        if not title or not j_url:
            continue
        org = strip_html(((f.get("source") or [{}])[0]).get("name") or "International Organization")
        countries = [strip_html(c.get("name") or "") for c in (f.get("country") or []) if c.get("name")]
        loc = ", ".join(countries[:2]) or "International / Remote"
        cats = ", ".join(strip_html(c.get("name") or "") for c in (f.get("career_categories") or [])[:3])
        body = strip_html(f.get("body") or "")
        pub = normalize_date_iso((f.get("date") or {}).get("created"))
        full_hay = f"{title} {org} {loc} {cats} {body[:2000]}"
        is_rem = any(k in f"{title} {loc} {body[:400]}".lower() for k in ("remote", "home-based", "home based", "global"))
        out.append(
            (
                JobLead(
                    title=title,
                    url=j_url,
                    company=org,
                    source_name="UN / ReliefWeb Global",
                    track=_classify_track(title, f"{cats} {body[:400]}"),
                    location=loc,
                    is_remote=is_rem,
                    visa_friendly=True,
                    salary=_extract_salary(body[:800], "International / NGO Scale"),
                    summary=f"{cats}. {body[:260]}".strip(". ") if cats else body[:300],
                    published_at=pub,
                ),
                full_hay,
            )
        )
    return out


def _scan_himalayas_search(clean_kws: list[str]) -> list[tuple[JobLead, str]]:
    """Query Himalayas live search endpoint for ANY job keyword worldwide."""
    if not clean_kws:
        return []
    q = urllib.parse.quote(clean_kws[0])
    try:
        data = fetch_json(f"https://himalayas.app/jobs/api/search?q={q}&limit=40", timeout=10)
    except Exception:
        return []
    out: list[tuple[JobLead, str]] = []
    for item in (data.get("jobs") or [])[:40]:
        title = strip_html(item.get("title") or "")
        url = (item.get("applicationLink") or item.get("guid") or "").strip()
        if not title or not url:
            continue
        company = strip_html(item.get("companyName") or "Company")
        locs = item.get("locationRestrictions") or []
        loc = ", ".join(str(x) for x in locs[:3]) if locs else "Worldwide / Remote"
        cats = ", ".join(str(x) for x in (item.get("categories") or [])[:4])
        full_desc = strip_html(item.get("description") or item.get("excerpt") or "")
        full_hay = f"{title} {company} {loc} {cats} {full_desc[:2200]}"
        smin, smax = item.get("minSalary"), item.get("maxSalary")
        curr = item.get("currency") or "USD"
        salary = f"{curr} {int(smin):,}–{int(smax):,}" if smin and smax else _extract_salary(full_desc[:900])
        out.append(
            (
                JobLead(
                    title=title,
                    url=url,
                    company=company,
                    source_name="Himalayas Search",
                    track=_classify_track(title, f"{cats} {full_desc[:400]}"),
                    location=loc,
                    is_remote=True,
                    visa_friendly=not locs or "worldwide" in loc.lower(),
                    salary=salary,
                    summary=full_desc[:300] or f"{title} at {company}.",
                    published_at=normalize_date_iso(item.get("pubDate")),
                ),
                full_hay,
            )
        )
    return out


def discover_jobs(
    *,
    keywords: list[str] | None = None,
    tracks: list[str] | None = None,
    remote_only: bool = False,
) -> tuple[list[JobLead], list[str]]:
    """Search live jobs across 105+ registered global boards & ATS APIs across ALL industries."""
    raw_kws = [k.strip().lower() for k in (keywords or []) if k.strip()]
    clean_kws = expand_multilingual_query(raw_kws)[:6] if raw_kws else []
    exact, core_words, synonyms = _expand_query(clean_kws)
    track_set = {t.lower() for t in (tracks or [])}
    all_pairs: list[tuple[JobLead, str]] = []
    errors: list[str] = []

    fetchers = [
        ("jobs_themuse", lambda: _scan_themuse(clean_kws)),
        ("jobs_reliefweb", lambda: _scan_reliefweb_global_jobs(clean_kws)),
        ("jobs_remoteok", _scan_remoteok),
        ("jobs_remotive", lambda: _scan_remotive(clean_kws, core_words)),
        ("jobs_jobicy", lambda: _scan_jobicy(clean_kws, core_words)),
        ("jobs_himalayas", _scan_himalayas),
        ("jobs_himalayas_search", lambda: _scan_himalayas_search(clean_kws)),
        ("jobs_arbeitnow", _scan_arbeitnow),
        ("jobs_wwr", _scan_weworkremotely),
        ("jobs_workingnomads", _scan_workingnomads),
        ("jobs_jobspresso", _scan_jobspresso),
        ("jobs_rwfa", _scan_realworkfromanywhere),
        ("jobs_nodesk", _scan_nodesk),
        ("jobs_authentic", _scan_authenticjobs),
        ("jobs_crypto", _scan_cryptojobs),
        ("jobs_nature", _scan_nature_careers),
        ("jobs_science", _scan_science_careers),
        ("jobs_landing", _scan_landing_jobs),
        ("jobs_remotefirst", _scan_remotefirstjobs),
        ("jobs_remoteworkhub", _scan_remoteworkhub),
        ("jobs_berlin", _scan_berlinstartupjobs),
        ("jobs_python", _scan_python_org_jobs),
        ("jobs_wp", _scan_wordpress_jobs),
        ("jobs_golang", _scan_golangprojects),
    ]

    # Fan out core sources (guarded by SOURCE_REGISTRY circuit breakers) + ATS & regional clusters
    with ThreadPoolExecutor(max_workers=20) as pool:
        futs = {}
        for sid, fn in fetchers:
            futs[pool.submit(SOURCE_REGISTRY.run_source, sid, fn)] = sid
        # ATS & regional clusters register per-source telemetry internally
        group_futs = {
            pool.submit(_scan_greenhouse_boards): "Greenhouse (36)",
            pool.submit(_scan_lever_boards): "Lever (18)",
            pool.submit(_scan_ashby_boards): "Ashby (15)",
            pool.submit(_scan_smartrecruiters_boards, clean_kws): "SmartRecruiters (10)",
            pool.submit(_scan_regional_sector_feeds): "Regional & Academic (10)",
        }
        for fut in as_completed(list(futs.keys()) + list(group_futs.keys())):
            if fut in futs:
                try:
                    items, err = fut.result()
                    all_pairs.extend(items)
                    if err:
                        errors.append(err)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{futs[fut]}: {exc}")
            else:
                try:
                    all_pairs.extend(fut.result())
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{group_futs[fut]}: {exc}")

    deduped: dict[str, JobLead] = {}
    for job, full_hay in all_pairs:
        # Normalize work_mode, discipline & currency consistently
        if not job.discipline or job.discipline == "general_worldwide":
            disc, _ = classify_work_discipline(job.title, job.summary)
            job.discipline = disc
        if not job.work_mode:
            job.work_mode = "remote" if job.is_remote else normalize_work_mode(job.location, job.summary)
        if not job.currency and job.salary and job.salary != "Not listed":
            sal_norm, cur = normalize_salary_currency(job.salary, job.salary)
            job.salary = sal_norm
            job.currency = cur

        if remote_only and not job.is_remote:
            continue
        if track_set and job.track.lower() not in track_set and job.discipline.lower() not in track_set:
            continue

        bonus = _keyword_match_strength(job.title, full_hay, exact, core_words, synonyms)
        if exact and bonus == 0:
            continue

        job.match_score = _score_job(job, bonus)
        fp = job.fingerprint
        if fp not in deduped or job.match_score > deduped[fp].match_score:
            deduped[fp] = job

    ranked = sorted(deduped.values(), key=lambda j: (j.match_score, j.published_at), reverse=True)
    return ranked[:400], errors
