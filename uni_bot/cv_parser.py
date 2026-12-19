"""Zero-dependency CV parser (PDF, DOCX, TXT, MD) & skill-to-remote-job matcher."""

from __future__ import annotations

import io
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

# Comprehensive skill catalog grouped by career domain
SKILL_CATALOG: dict[str, list[str]] = {
    "marketing": [
        "social media", "social media management", "social media marketing", "instagram",
        "tiktok", "facebook ads", "meta ads", "google ads", "seo", "sem", "content creation",
        "content marketing", "content strategy", "copywriting", "email marketing", "klaviyo",
        "mailchimp", "hubspot", "hootsuite", "buffer", "sprout social", "influencer marketing",
        "community management", "brand strategy", "digital marketing", "growth marketing",
        "analytics", "google analytics", "ga4", "paid media", "media buying", "youtube",
        "linkedin marketing", "canva", "capcut", "reels", "campaign management", "pr",
    ],
    "design": [
        "figma", "ui/ux", "ux design", "ui design", "product design", "adobe photoshop",
        "photoshop", "illustrator", "after effects", "premiere pro", "video editing",
        "motion graphics", "graphic design", "brand identity", "branding", "wireframing",
        "prototyping", "design systems", "webflow", "blender", "3d design", "typography",
    ],
    "engineering": [
        "python", "javascript", "typescript", "react", "next.js", "nextjs", "node.js",
        "nodejs", "vue", "angular", "flutter", "react native", "swift", "kotlin", "java",
        "c++", "c#", "go", "golang", "rust", "django", "fastapi", "flask", "sql",
        "postgresql", "mongodb", "docker", "kubernetes", "aws", "azure", "gcp", "devops",
        "ci/cd", "git", "rest api", "graphql", "machine learning", "deep learning",
        "pytorch", "tensorflow", "llm", "langchain", "rag", "ai automation", "n8n",
        "zapier", "robotics", "embedded", "firmware", "cybersecurity", "wordpress", "shopify",
    ],
    "medical": [
        "mbbs", "md", "clinical research", "clinical trials", "patient care", "medicine",
        "healthcare", "public health", "epidemiology", "biomedical", "biostatistics",
        "medical imaging", "radiology", "cardiology", "oncology", "neurology", "pathology",
        "pharmacology", "pharmacy", "nursing", "telehealth", "ehr", "hipaa", "fda",
        "gcp", "bioinformatics", "genomics", "molecular biology", "lab techniques",
        "medical writing", "pharmacovigilance", "usmle", "plab", "mcat",
    ],
    "research": [
        "research", "scientific writing", "literature review", "data analysis", "r programming",
        "spss", "stata", "matlab", "latex", "publications", "peer review", "grant writing",
        "experiment design", "quantitative analysis", "qualitative research", "nlp",
        "computer vision", "data science", "pandas", "scikit-learn",
    ],
    "business_finance": [
        "accounting", "bookkeeping", "financial modeling", "ifrs", "gaap", "quickbooks",
        "xero", "sap", "audit", "taxation", "payroll", "budgeting", "forecasting", "excel",
        "power bi", "tableau", "financial analysis", "cpa", "acca", "cfa", "investment",
        "sales", "b2b sales", "crm", "salesforce", "business development", "negotiation",
        "procurement", "econometrics", "banking", "risk management",
    ],
    "education_legal": [
        "legal research", "contract drafting", "corporate law", "compliance", "gdpr",
        "intellectual property", "litigation", "arbitration", "paralegal", "public policy",
        "international law", "curriculum design", "teaching", "tutoring", "tesol", "ielts",
        "classroom management", "e-learning", "lms", "translation", "localization",
        "interpreting", "proofreading", "technical writing", "journalism", "editing",
    ],
    "support_ops": [
        "customer support", "customer success", "zendesk", "intercom", "freshdesk",
        "virtual assistant", "executive assistant", "calendar management", "data entry",
        "project management", "agile", "scrum", "jira", "asana", "notion", "operations",
        "human resources", "recruiting", "talent acquisition", "onboarding", "employee relations",
        "office administration", "crm management",
    ],
    "trades_field": [
        "supply chain", "logistics", "inventory management", "warehouse", "freight",
        "autocad", "revit", "solidworks", "civil engineering", "architecture", "urban planning",
        "construction management", "hvac", "electrical maintenance", "hospitality", "culinary",
        "food safety", "agriculture", "environmental science", "gis", "renewable energy",
    ],
}

# Maps detected skills / domain signals into high-yield remote & global job search queries
ROLE_INFERENCE_RULES: list[tuple[str, list[str]]] = [
    ("social media manager", ["social media", "instagram", "tiktok", "hootsuite", "buffer", "sprout social", "reels", "community management", "influencer marketing"]),
    ("digital marketing", ["digital marketing", "seo", "google ads", "meta ads", "facebook ads", "growth marketing", "paid media", "email marketing", "hubspot"]),
    ("content creator", ["content creation", "content marketing", "copywriting", "youtube", "capcut", "canva"]),
    ("ui/ux designer", ["figma", "ui/ux", "ux design", "ui design", "product design", "wireframing", "prototyping", "design systems"]),
    ("graphic designer", ["photoshop", "illustrator", "graphic design", "brand identity", "branding", "motion graphics", "video editing", "premiere pro", "after effects"]),
    ("full stack developer", ["react", "next.js", "nextjs", "node.js", "nodejs", "typescript", "javascript", "postgresql", "mongodb", "rest api"]),
    ("python developer", ["python", "django", "fastapi", "flask"]),
    ("ai engineer", ["machine learning", "deep learning", "pytorch", "tensorflow", "llm", "langchain", "rag", "ai automation", "computer vision", "nlp"]),
    ("devops engineer", ["docker", "kubernetes", "aws", "azure", "devops", "ci/cd"]),
    ("mobile developer", ["flutter", "react native", "swift", "kotlin"]),
    ("clinical research", ["clinical research", "clinical trials", "pharmacovigilance", "medical writing", "biostatistics", "epidemiology", "public health"]),
    ("medical", ["mbbs", "md", "patient care", "healthcare", "medicine", "nursing", "pharmacy", "biomedical", "telehealth", "medical imaging"]),
    ("research assistant", ["scientific writing", "literature review", "bioinformatics", "genomics", "data science", "spss", "matlab", "grant writing"]),
    ("accountant", ["accounting", "bookkeeping", "ifrs", "gaap", "quickbooks", "xero", "audit", "taxation", "cpa", "acca", "payroll"]),
    ("financial analyst", ["financial modeling", "financial analysis", "budgeting", "forecasting", "cfa", "power bi", "excel", "econometrics", "banking"]),
    ("sales", ["b2b sales", "sales", "salesforce", "business development", "negotiation", "crm"]),
    ("lawyer", ["legal research", "contract drafting", "corporate law", "compliance", "gdpr", "intellectual property", "litigation", "paralegal"]),
    ("teacher", ["curriculum design", "teaching", "tutoring", "tesol", "classroom management", "e-learning"]),
    ("translator", ["translation", "localization", "interpreting", "proofreading", "editing"]),
    ("customer support", ["customer support", "customer success", "zendesk", "intercom", "freshdesk"]),
    ("virtual assistant", ["virtual assistant", "executive assistant", "calendar management", "data entry", "office administration"]),
    ("hr recruiter", ["human resources", "recruiting", "talent acquisition", "onboarding", "employee relations"]),
    ("project manager", ["project management", "agile", "scrum", "jira", "asana", "operations"]),
    ("logistics", ["supply chain", "logistics", "inventory management", "warehouse", "freight", "procurement"]),
    ("architect", ["autocad", "revit", "solidworks", "architecture", "urban planning", "construction management"]),
]

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s\-\.]?)?(?:\(?\d{2,4}\)?[\s\-\.]?)?\d{3,4}[\s\-\.]?\d{3,4}")
_LINKEDIN_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+", re.IGNORECASE)
_GITHUB_RE = re.compile(r"https?://(?:www\.)?github\.com/[A-Za-z0-9\-_]+", re.IGNORECASE)


def extract_text_from_docx(data: bytes) -> str:
    """Extract clean text from a .docx Word file using stdlib zipfile + ElementTree."""
    chunks: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in ("word/document.xml", "word/header1.xml", "word/footer1.xml"):
            if name not in zf.namelist():
                continue
            xml_bytes = zf.read(name)
            root = ET.fromstring(xml_bytes)
            for elem in root.iter():
                tag = elem.tag.rsplit("}", 1)[-1]
                if tag == "t" and elem.text:
                    chunks.append(elem.text)
                elif tag in ("p", "br", "tr"):
                    chunks.append("\n")
                elif tag == "tab":
                    chunks.append(" ")
    return re.sub(r"[ \t]+", " ", "".join(chunks)).strip()


def _unescape_pdf_literal(s: str) -> str:
    s = s.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
    s = s.replace(r"\n", "\n").replace(r"\r", " ").replace(r"\t", " ")
    return s


def _extract_pdf_text_stdlib(data: bytes) -> str:
    """Pure-Python fallback PDF text extractor supporting FlateDecode streams & Tj/TJ operators."""
    pieces: list[str] = []

    def _scan_content_stream(stream_bytes: bytes) -> None:
        text_chunk = stream_bytes.decode("latin-1", errors="ignore")
        # Extract literal strings inside (...) Tj or [...] TJ
        for m in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", text_chunk):
            val = _unescape_pdf_literal(m.group(1)).strip()
            if val:
                pieces.append(val)
        for arr in re.finditer(r"\[(.*?)\]\s*TJ", text_chunk, flags=re.DOTALL):
            inner = arr.group(1)
            sub_parts = [
                _unescape_pdf_literal(m.group(1))
                for m in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", inner)
            ]
            joined = "".join(sub_parts).strip()
            if joined:
                pieces.append(joined)

    # Scan decompressed FlateDecode streams
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, flags=re.DOTALL):
        raw_stream = m.group(1)
        decompressed = None
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                decompressed = zlib.decompress(raw_stream, wbits)
                break
            except Exception:
                continue
        _scan_content_stream(decompressed if decompressed is not None else raw_stream)

    text = " ".join(pieces)
    text = re.sub(r"\s+", " ", text).strip()

    # Fallback: extract long printable ASCII runs if PDF used custom font/ToUnicode encoding
    if len(text) < 40:
        ascii_runs = re.findall(rb"[A-Za-z0-9@.,:/+\-_#&() ]{6,}", data)
        filtered = [
            r.decode("ascii", errors="ignore").strip()
            for r in ascii_runs
            if not any(tok in r for tok in (b"obj", b"endobj", b"FlateDecode", b"FontDescriptor", b"Type /", b"Filter"))
        ]
        text = " ".join(filtered)[:15000]

    return text


def extract_text_from_pdf(data: bytes) -> str:
    """Extract text from PDF (uses pypdf if available, otherwise built-in stdlib extractor)."""
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        joined = "\n".join(pages).strip()
        if len(joined) >= 20:
            return joined
    except Exception:
        pass
    return _extract_pdf_text_stdlib(data)


def extract_cv_text(filename: str, data: bytes) -> str:
    """Extract plain text from uploaded .pdf, .docx, .txt, or .md CV bytes."""
    ext = Path(filename or "").suffix.lower()
    if ext == ".docx":
        return extract_text_from_docx(data)
    if ext == ".pdf":
        return extract_text_from_pdf(data)
    return data.decode("utf-8", errors="replace").strip()


def analyze_cv_text(text: str) -> dict:
    """Analyze CV text to extract skills, best-fit remote roles, career tracks, and contact info."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    lower = cleaned.lower()

    # 1. Detect skills using whole-word boundaries
    found_by_domain: dict[str, list[str]] = {}
    all_skills: list[str] = []
    for domain, skill_list in SKILL_CATALOG.items():
        dom_hits: list[str] = []
        for skill in skill_list:
            pattern = r"(?<!\w)" + re.escape(skill) + r"(?!\w)"
            if re.search(pattern, lower):
                dom_hits.append(skill)
                if skill not in all_skills:
                    all_skills.append(skill)
        if dom_hits:
            found_by_domain[domain] = dom_hits

    # 2. Rank domains by skill density
    ranked_domains = sorted(
        found_by_domain.items(), key=lambda kv: len(kv[1]), reverse=True
    )
    top_tracks = [d for d, _ in ranked_domains[:3]] or ["general"]

    # 3. Infer top target job roles / search keywords
    role_scores: list[tuple[int, str]] = []
    for role, triggers in ROLE_INFERENCE_RULES:
        hits = 0
        # Direct mention of the role title itself in the CV gets huge weight!
        if re.search(r"(?<!\w)" + re.escape(role) + r"(?!\w)", lower):
            hits += 4
        for tr in triggers:
            if re.search(r"(?<!\w)" + re.escape(tr) + r"(?!\w)", lower):
                hits += 1
        if hits > 0:
            role_scores.append((hits, role))

    role_scores.sort(key=lambda x: x[0], reverse=True)
    inferred_roles = [r for _, r in role_scores[:4]]

    # Fallback if CV uses niche wording not in ROLE_INFERENCE_RULES
    if not inferred_roles:
        if all_skills:
            inferred_roles = all_skills[:3]
        else:
            # Grab top meaningful capitalized phrases / words from CV header
            inferred_roles = ["remote"]

    # 4. Experience level hint
    if any(k in lower for k in ("senior", "lead ", "director", "head of", "5+ years", "6+ years", "7+ years", "principal")):
        level = "Senior / Lead"
    elif any(k in lower for k in ("intern", "internship", "fresh graduate", "student", "undergraduate", "entry level")):
        level = "Entry-Level / Intern"
    else:
        level = "Mid-Level / Experienced"

    # 5. Extract optional contact info to help auto-fill empty profile fields
    email_m = _EMAIL_RE.search(cleaned)
    linkedin_m = _LINKEDIN_RE.search(cleaned)
    github_m = _GITHUB_RE.search(cleaned)
    phone_m = None
    for pm in _PHONE_RE.finditer(cleaned[:1200]):
        digits = re.sub(r"\D", "", pm.group(0))
        if 9 <= len(digits) <= 15:
            phone_m = pm.group(0).strip()
            break

    return {
        "text_length": len(cleaned),
        "skills": all_skills[:25],
        "domains": {k: v for k, v in ranked_domains},
        "top_tracks": top_tracks,
        "inferred_roles": inferred_roles,
        "experience_level": level,
        "extracted_contact": {
            "email": email_m.group(0) if email_m else "",
            "phone": phone_m or "",
            "linkedin": linkedin_m.group(0) if linkedin_m else "",
            "github_or_portfolio": github_m.group(0) if github_m else "",
        },
        "snippet": cleaned[:320],
    }


_ALL_KNOWN_SKILLS: tuple[str, ...] = tuple(
    dict.fromkeys(sk for slist in SKILL_CATALOG.values() for sk in slist)
)


def _extract_missing_keywords(listing_text: str, user_skills: set[str], limit: int = 5) -> list[str]:
    low = (listing_text or "").lower()
    missing: list[str] = []
    for sk in _ALL_KNOWN_SKILLS:
        if sk in user_skills:
            continue
        if re.search(r"(?<!\w)" + re.escape(sk) + r"(?!\w)", low):
            missing.append(sk.title())
            if len(missing) >= limit:
                break
    return missing


def score_jobs_against_cv(jobs: list, cv_analysis: dict, profile: dict | None = None) -> list[dict]:
    """Re-rank jobs against CV skills & profile with explainable match breakdown."""
    skills = [s.lower() for s in (cv_analysis.get("skills") or [])]
    skill_set = set(skills)
    roles = [r.lower() for r in (cv_analysis.get("inferred_roles") or [])]
    top_tracks = set(cv_analysis.get("top_tracks") or [])
    target_countries = {c.lower() for c in ((profile or {}).get("targets", {}).get("countries_iso2") or [])}

    enriched: list[dict] = []
    for job in jobs:
        jd = job.to_dict() if hasattr(job, "to_dict") else dict(job)
        hay = f"{jd.get('title', '')} {jd.get('summary', '')} {jd.get('company', '')} {jd.get('track', '')} {jd.get('discipline', '')}".lower()

        matched_skills = [s for s in skills if re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", hay)]
        matched_roles = [r for r in roles if r in hay]
        missing = _extract_missing_keywords(hay, skill_set, limit=4)

        cv_score = int(jd.get("match_score") or 60)
        reasons: list[str] = []
        if jd.get("track") in top_tracks:
            cv_score += 8
            reasons.append(f"Field aligns with your top track ({jd.get('track')})")
        if matched_skills:
            cv_score += min(18, len(matched_skills) * 5)
            reasons.append(f"Matched {len(matched_skills)} CV skill(s)")
        if matched_roles:
            cv_score += min(15, len(matched_roles) * 10)
            reasons.append(f"Role title matches '{matched_roles[0]}'")
        loc_fit = "Remote Worldwide" if jd.get("is_remote") else (jd.get("location") or "Check location")
        if jd.get("is_remote"):
            cv_score += 5
            reasons.append("Remote-friendly")
        elif target_countries and any(c in (jd.get("location") or "").lower() for c in target_countries):
            cv_score += 4
            loc_fit = "Matches target country"
            reasons.append("Matches target country")

        jd["match_score"] = max(40, min(100, cv_score))
        jd["cv_matched_skills"] = [s.title() for s in matched_skills[:6]]
        jd["cv_matched_roles"] = [r.title() for r in matched_roles[:2]]
        jd["match_breakdown"] = {
            "matched_skills": [s.title() for s in matched_skills[:6]],
            "missing_keywords": missing,
            "degree_fit": cv_analysis.get("experience_level") or "Open",
            "location_fit": loc_fit,
            "reasons": reasons[:4] or ["General global listing"],
        }
        enriched.append(jd)

    enriched.sort(
        key=lambda x: (x["match_score"], len(x.get("cv_matched_skills") or []), x.get("published_at") or ""),
        reverse=True,
    )
    return enriched


def score_tasks_against_cv(tasks: list, cv_analysis: dict) -> list[dict]:
    """Attach explainable CV match breakdowns to task-based work listings."""
    skills = [s.lower() for s in (cv_analysis.get("skills") or [])]
    skill_set = set(skills)
    roles = [r.lower() for r in (cv_analysis.get("inferred_roles") or [])]

    enriched: list[dict] = []
    for task in tasks:
        td = task.to_dict() if hasattr(task, "to_dict") else dict(task)
        hay = f"{td.get('title', '')} {td.get('summary', '')} {td.get('platform', '')} {td.get('category', '')} {td.get('discipline', '')}".lower()
        matched_skills = [s for s in skills if re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", hay)]
        matched_roles = [r for r in roles if r in hay]
        missing = _extract_missing_keywords(hay, skill_set, limit=4)

        score = int(td.get("match_score") or 72)
        reasons: list[str] = []
        if matched_skills:
            score += min(16, len(matched_skills) * 5)
            reasons.append(f"Matched {len(matched_skills)} CV skill(s)")
        if matched_roles:
            score += 8
            reasons.append(f"Fits '{matched_roles[0]}'")
        if td.get("is_verified_platform"):
            reasons.append("Verified global platform")
        td["match_score"] = max(45, min(100, score))
        td["match_breakdown"] = {
            "matched_skills": [s.title() for s in matched_skills[:6]],
            "missing_keywords": missing,
            "degree_fit": "Skill-based / No degree barrier",
            "location_fit": td.get("location") or "Worldwide / Remote",
            "reasons": reasons[:4] or ["Open task / deliverable"],
        }
        enriched.append(td)
    return enriched


def score_scholarships_against_profile(scholarships: list, profile: dict, cv_analysis: dict | None = None) -> list[dict]:
    """Attach explainable profile & CV match breakdowns to scholarships."""
    targets = profile.get("targets") or {}
    t_fields = {f.lower() for f in (targets.get("fields") or [])}
    t_degrees = {d.lower() for d in (targets.get("degrees") or [])}
    t_regions = {r.lower() for r in (targets.get("regions") or [])}
    skills = [s.lower() for s in ((cv_analysis or {}).get("skills") or [])]

    out: list[dict] = []
    for s in scholarships:
        sd = s.to_dict() if hasattr(s, "to_dict") else dict(s)
        s_fields = {f.lower() for f in (sd.get("fields") or [])}
        s_degrees = {d.lower() for d in (sd.get("degrees") or [])}
        hay = f"{sd.get('title', '')} {sd.get('summary', '')} {sd.get('eligibility', '')}".lower()

        matched_skills = [sk.title() for sk in skills if re.search(r"(?<!\w)" + re.escape(sk) + r"(?!\w)", hay)][:4]
        deg_overlap = sorted(t_degrees & s_degrees)
        field_overlap = sorted(t_fields & s_fields)
        reg_ok = not t_regions or (sd.get("region") or "").lower() in t_regions or (sd.get("region") or "").lower() == "global"

        reasons: list[str] = []
        if field_overlap:
            reasons.append(f"Faculty match: {', '.join(field_overlap[:3])}")
        if deg_overlap:
            reasons.append(f"Degree match: {', '.join(deg_overlap[:2])}")
        if sd.get("funding_level") == "fully_funded" or "fully funded" in (sd.get("funding_type") or "").lower():
            reasons.append("Fully funded tuition + stipend")
        if reg_ok:
            reasons.append(f"Region fit ({sd.get('region') or 'Global'})")

        missing_kw: list[str] = []
        if not deg_overlap and s_degrees:
            missing_kw.append(f"Degree: {', '.join(sorted(s_degrees)[:2])}")
        if not field_overlap and s_fields:
            missing_kw.append(f"Field: {', '.join(sorted(s_fields)[:2])}")

        sd["match_breakdown"] = {
            "matched_skills": matched_skills or [f.replace("_", " ").title() for f in field_overlap[:3]],
            "missing_keywords": missing_kw,
            "degree_fit": ", ".join(deg_overlap) if deg_overlap else ", ".join(sorted(s_degrees)[:2]),
            "location_fit": f"{sd.get('country', '')} ({sd.get('region', 'Global')})".strip(),
            "reasons": reasons[:4] or ["Verified international scholarship"],
        }
        out.append(sd)
    return out


def score_grants_against_profile(grants: list, profile: dict, cv_analysis: dict | None = None) -> list[dict]:
    """Attach explainable match breakdowns to research grants & fellowships."""
    targets = profile.get("targets") or {}
    topics = [t.lower() for t in (targets.get("research_topics") or []) if t]
    skills = [s.lower() for s in ((cv_analysis or {}).get("skills") or [])]

    out: list[dict] = []
    for g in grants:
        gd = g.to_dict() if hasattr(g, "to_dict") else dict(g)
        hay = f"{gd.get('title', '')} {gd.get('funder', '')} {gd.get('summary', '')} {' '.join(gd.get('fields') or [])}".lower()
        matched_skills = [sk.title() for sk in skills if re.search(r"(?<!\w)" + re.escape(sk) + r"(?!\w)", hay)][:5]
        matched_topics = [tp for tp in topics if any(w in hay for w in tp.split() if len(w) >= 4)]
        reasons: list[str] = []
        if matched_topics:
            reasons.append(f"Matches research topic: {matched_topics[0]}")
        if matched_skills:
            reasons.append(f"Matched {len(matched_skills)} CV skill(s)")
        if gd.get("source_tier") == "official_api":
            reasons.append("Live official funder API")
        else:
            reasons.append("Verified global fellowship portal")

        gd["match_breakdown"] = {
            "matched_skills": matched_skills,
            "missing_keywords": _extract_missing_keywords(hay, set(skills), limit=3),
            "degree_fit": gd.get("grant_type") or "PhD / Postdoc / Researcher",
            "location_fit": f"{gd.get('country', 'Global')} ({gd.get('region', 'Global')})",
            "reasons": reasons[:4],
        }
        out.append(gd)
    return out


def score_conferences_against_profile(conferences: list, profile: dict, cv_analysis: dict | None = None) -> list[dict]:
    """Attach explainable match breakdowns to worldwide conferences & seminars."""
    targets = profile.get("targets") or {}
    topics = [t.lower() for t in (targets.get("research_topics") or []) if t]
    skills = [s.lower() for s in ((cv_analysis or {}).get("skills") or [])]

    out: list[dict] = []
    for ev in conferences:
        ed = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
        hay = f"{ed.get('title', '')} {ed.get('organizer', '')} {ed.get('summary', '')} {ed.get('funding_or_fee', '')} {' '.join(ed.get('fields') or [])}".lower()
        matched_skills = [sk.title() for sk in skills if re.search(r"(?<!\w)" + re.escape(sk) + r"(?!\w)", hay)][:5]
        matched_topics = [tp for tp in topics if any(w in hay for w in tp.split() if len(w) >= 4)]
        reasons: list[str] = []
        if matched_topics:
            reasons.append(f"Aligns with topic: {matched_topics[0]}")
        if matched_skills:
            reasons.append(f"Matched {len(matched_skills)} CV skill(s)")
        if "free" in (ed.get("funding_or_fee") or "").lower() or "grant" in (ed.get("funding_or_fee") or "").lower():
            reasons.append("Free registration / travel grants available")
        if ed.get("format_mode") in ("online", "hybrid"):
            reasons.append(f"Accessible globally ({ed.get('format_mode')})")

        ed["match_breakdown"] = {
            "matched_skills": matched_skills,
            "missing_keywords": _extract_missing_keywords(hay, set(skills), limit=3),
            "degree_fit": f"{(ed.get('event_type') or 'conference').title()} ({(ed.get('format_mode') or 'hybrid').replace('_', ' ').title()})",
            "location_fit": ed.get("city_country") or ed.get("region") or "Global",
            "reasons": reasons[:4] or ["Verified international event"],
        }
        out.append(ed)
    return out
