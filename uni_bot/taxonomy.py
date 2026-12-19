"""Canonical Global All-Field Taxonomy & Normalization Layer for UNIAPPLY°.

Covers every discipline worldwide:
- 10 Academic & Research Faculties
- 15 Job & Task Work Disciplines
- Multilingual keyword & synonym expansion (EN, DE, FR, ES, AR/UR transliterations)
- Degree levels, funding types, salary/currency normalization, ISO country/region & ISO dates
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Iterable

from uni_bot.http_client import normalize_date_iso

# ---------------------------------------------------------------------------
# 1. Canonical Academic & Research Faculties (10 Global Faculties)
# ---------------------------------------------------------------------------
ACADEMIC_FACULTIES: dict[str, dict[str, object]] = {
    "engineering_cs": {
        "label": "Engineering & CS",
        "legacy_tags": ("engineering",),
        "keywords": (
            "engineering", "computer science", "software", "robotics", "electrical",
            "mechanical", "civil", "aerospace", "chemical engineering", "data science",
            "artificial intelligence", "cybersecurity", "mechatronics", "semiconductor",
            "ingenieur", "informatik", "ingenieria", "génie",
        ),
    },
    "medicine_health": {
        "label": "Medicine, Pharmacy & Health",
        "legacy_tags": ("medical",),
        "keywords": (
            "medicine", "medical", "dentistry", "dental", "pharmacy", "pharmaceutical",
            "nursing", "public health", "biomedical", "clinical", "epidemiology",
            "surgery", "neuroscience", "oncology", "immunology", "veterinary",
            "medizin", "arzt", "médecine", "salud", "healthcare",
        ),
    },
    "natural_sciences": {
        "label": "Natural Sciences & Math",
        "legacy_tags": ("sciences",),
        "keywords": (
            "physics", "chemistry", "biology", "mathematics", "statistics", "astronomy",
            "geology", "earth science", "materials science", "biochemistry", "genetics",
            "microbiology", "ecology", "quantum", "nanotechnology",
        ),
    },
    "law_policy": {
        "label": "Law, Governance & Public Policy",
        "legacy_tags": ("law",),
        "keywords": (
            "law", "legal", "llm", "jurisprudence", "public policy", "international relations",
            "diplomacy", "human rights", "governance", "political science", "peace studies",
            "security studies", "development studies", "recht", "droit", "derecho",
        ),
    },
    "economics_finance": {
        "label": "Economics & Finance",
        "legacy_tags": ("economics",),
        "keywords": (
            "economics", "finance", "econometrics", "banking", "accounting", "actuarial",
            "macroeconomics", "microeconomics", "financial engineering", "development economics",
            "fintech", "monetary", "trade", "wirtschaft", "économie",
        ),
    },
    "business_management": {
        "label": "Business & Management (MBA)",
        "legacy_tags": ("business",),
        "keywords": (
            "business", "mba", "management", "entrepreneurship", "supply chain", "marketing",
            "leadership", "hospitality", "tourism", "project management", "operations",
            "innovation", "strategy", "commerce", "administration",
        ),
    },
    "humanities_languages": {
        "label": "Humanities, Arts History & Languages",
        "legacy_tags": ("humanities",),
        "keywords": (
            "humanities", "history", "philosophy", "literature", "linguistics", "languages",
            "translation", "journalism", "media studies", "communication", "sociology",
            "anthropology", "archaeology", "cultural studies", "theology", "ethics",
        ),
    },
    "arts_architecture": {
        "label": "Fine Arts, Design & Architecture",
        "legacy_tags": ("arts",),
        "keywords": (
            "architecture", "urban planning", "fine arts", "graphic design", "industrial design",
            "fashion", "film", "music", "performing arts", "theater", "photography",
            "interior design", "visual arts", "animation", "creative",
        ),
    },
    "agriculture_climate": {
        "label": "Agriculture, Food & Climate",
        "legacy_tags": ("climate",),
        "keywords": (
            "agriculture", "agronomy", "forestry", "food science", "nutrition", "climate",
            "sustainability", "environmental", "renewable energy", "water resources",
            "marine", "biodiversity", "conservation", "horticulture",
        ),
    },
    "education_social_work": {
        "label": "Education, Psychology & Social Work",
        "legacy_tags": ("education",),
        "keywords": (
            "education", "pedagogy", "teaching", "tesol", "psychology", "social work",
            "counseling", "child development", "special education", "higher education",
            "curriculum", "educational technology", "mental health",
        ),
    },
}

ALL_FACULTY_CODES: tuple[str, ...] = tuple(ACADEMIC_FACULTIES.keys())

# ---------------------------------------------------------------------------
# 2. Canonical Job & Task Disciplines (15 Global Disciplines)
# ---------------------------------------------------------------------------
WORK_DISCIPLINES: dict[str, dict[str, object]] = {
    "software_devops": {
        "label": "Software, DevOps & Security",
        "ui_track": "engineering",
        "keywords": (
            "software", "developer", "engineer", "fullstack", "full stack", "frontend",
            "backend", "devops", "sre", "cloud", "cybersecurity", "security", "ios",
            "android", "embedded", "firmware", "python", "golang", "rust", "java",
            "react", "typescript", "qa ", "kubernetes", "infrastructure", "entwickler",
        ),
    },
    "data_ai_ml": {
        "label": "Data, AI & Machine Learning",
        "ui_track": "engineering",
        "keywords": (
            "machine learning", "data scientist", "data engineer", "data analyst", "ai ",
            "artificial intelligence", "llm", "nlp", "computer vision", "mlops",
            "deep learning", "analytics", "bi analyst", "annotat", "ai trainer", "rater",
        ),
    },
    "design_cad_3d": {
        "label": "Design, UI/UX, CAD & 3D",
        "ui_track": "design",
        "keywords": (
            "designer", "ui/ux", "ux ", "ui ", "figma", "graphic design", "brand design",
            "motion", "video editor", "3d", "cad", "autocad", "solidworks", "revit",
            "architect", "interior design", "illustrator", "animator", "photographer",
        ),
    },
    "healthcare_allied": {
        "label": "Healthcare & Allied Health",
        "ui_track": "medical",
        "keywords": (
            "medical", "clinical", "healthcare", "hospital", "physician", "doctor",
            "nurse", "dentist", "pharmacist", "pharma", "biotech", "biomedical",
            "therapist", "radiology", "public health", "telehealth", "nutritionist",
            "lab technician", "epidemiology", "arzt", "infirmier", "enfermero",
        ),
    },
    "legal_compliance": {
        "label": "Legal, Policy & Compliance",
        "ui_track": "education_legal",
        "keywords": (
            "lawyer", "legal", "attorney", "paralegal", "counsel", "compliance",
            "regulatory", "contracts", "privacy", "patent", "policy", "governance",
            "avocat", "abogado", "rechtsanwalt",
        ),
    },
    "accounting_finance": {
        "label": "Accounting, Audit & Finance",
        "ui_track": "business_finance",
        "keywords": (
            "accountant", "accounting", "audit", "auditor", "tax", "bookkeeper",
            "bookkeeping", "finance", "financial analyst", "cpa", "controller",
            "payroll", "treasury", "fp&a", "billing", "banking", "investment",
            "actuary", "economist", "comptable", "buchhalter", "contador",
        ),
    },
    "sales_revops": {
        "label": "Sales, Partnerships & RevOps",
        "ui_track": "business_finance",
        "keywords": (
            "sales", "account executive", "account manager", "business development",
            "bdr", "sdr", "revops", "revenue", "partnerships", "client success",
            "real estate", "broker", "insurance", "merchandising", "retail",
        ),
    },
    "marketing_content": {
        "label": "Marketing, Social & Content",
        "ui_track": "marketing",
        "keywords": (
            "social media", "marketing", "seo", "sem", "content", "copywriter",
            "growth", "community manager", "brand manager", "paid media", "media buyer",
            "influencer", "tiktok", "instagram", "youtube", "email marketing", "pr ",
            "communications", "journalist", "campaign",
        ),
    },
    "hr_recruiting": {
        "label": "HR, Recruiting & People Ops",
        "ui_track": "support_ops",
        "keywords": (
            "human resources", "hr ", "recruiter", "recruiting", "talent acquisition",
            "people ops", "people operations", "compensation", "benefits", "payroll",
            "training & development", "personalreferent",
        ),
    },
    "admin_va": {
        "label": "Admin, Support & Virtual Assistant",
        "ui_track": "support_ops",
        "keywords": (
            "customer support", "customer service", "customer success", "helpdesk",
            "virtual assistant", "executive assistant", "administrative", "office manager",
            "project manager", "program manager", "operations", "coordinator",
            "clerk", "receptionist", "data entry", "excel", "spreadsheet",
        ),
    },
    "logistics_supply_chain": {
        "label": "Logistics, Procurement & Supply Chain",
        "ui_track": "trades_field",
        "keywords": (
            "logistics", "supply chain", "procurement", "warehouse", "fleet",
            "shipping", "freight", "import", "export", "inventory", "customs",
            "driver", "delivery", "courier", "aviation", "maritime",
        ),
    },
    "trades_skilled_labor": {
        "label": "Trades, Construction & Hospitality",
        "ui_track": "trades_field",
        "keywords": (
            "construction", "civil", "mechanic", "electrician", "plumber", "carpenter",
            "hvac", "welder", "technician", "maintenance", "facilities", "manufacturing",
            "production", "chef", "cook", "hospitality", "hotel", "restaurant",
            "barista", "security guard", "handyman", "agriculture", "farming",
        ),
    },
    "translation_localization": {
        "label": "Translation, Localization & Audio",
        "ui_track": "education_legal",
        "keywords": (
            "translator", "translation", "localization", "interpreter", "linguist",
            "subtitling", "captioning", "transcription", "voice over", "voiceover",
            "proofreader", "editor", "bilingual", "multilingual",
        ),
    },
    "tutoring_instruction": {
        "label": "Teaching, Tutoring & Coaching",
        "ui_track": "education_legal",
        "keywords": (
            "teacher", "tutor", "tutoring", "instructor", "educator", "education",
            "professor", "lecturer", "curriculum", "esl", "tesol", "trainer",
            "coach", "academic advisor", "lehrer", "professeur", "maestro",
        ),
    },
    "research_grant_writing": {
        "label": "Research, Labs & Grant Writing",
        "ui_track": "research",
        "keywords": (
            "research", "researcher", "scientist", "postdoc", "post-doc",
            "research assistant", "fellow", "laboratory", "r&d", "grant writer",
            "grant writing", "bioinformatics", "clinical trial", "survey", "phd",
        ),
    },
}

DEGREE_LEVELS: tuple[str, ...] = (
    "bachelors", "masters", "phd", "postdoc", "fellowship", "vocational",
)

FUNDING_TYPES: tuple[str, ...] = (
    "fully_funded", "tuition_waiver", "stipend", "grant", "paid_task", "bounty", "partial",
)

# ---------------------------------------------------------------------------
# 3. Multilingual & Global Synonym Expansion
# ---------------------------------------------------------------------------
MULTILINGUAL_ALIASES: dict[str, list[str]] = {
    # Scholarships / academia
    "stipendium": ["scholarship", "fellowship", "grant", "fully funded"],
    "bourse": ["scholarship", "fellowship", "grant"],
    "beca": ["scholarship", "fellowship", "grant"],
    "wazifa": ["scholarship", "stipend", "fellowship"],
    "doktorat": ["phd", "doctoral", "research"],
    "praktikum": ["internship", "intern", "working student"],
    "werkstudent": ["working student", "internship", "part-time"],
    # Professions across languages
    "ingenieur": ["engineer", "engineering"],
    "entwickler": ["developer", "software engineer"],
    "arzt": ["doctor", "physician", "medical"],
    "medecin": ["doctor", "physician", "medical"],
    "comptable": ["accountant", "accounting", "bookkeeper"],
    "buchhalter": ["accountant", "bookkeeper", "finance"],
    "contador": ["accountant", "accounting", "finance"],
    "lehrer": ["teacher", "tutor", "educator"],
    "maestro": ["teacher", "instructor", "educator"],
    "avocat": ["lawyer", "legal counsel", "attorney"],
    "abogado": ["lawyer", "legal counsel", "attorney"],
    "traducteur": ["translator", "localization", "linguist"],
    "traductor": ["translator", "localization", "linguist"],
    # Common domain synonyms
    "smm": ["social media manager", "social media", "community manager", "digital marketing"],
    "va": ["virtual assistant", "executive assistant", "admin support"],
    "ra": ["research assistant", "researcher", "fellow"],
    "qa": ["qa tester", "quality assurance", "software testing", "usability testing"],
    "cpa": ["accountant", "accounting", "audit", "tax", "finance"],
    "rn": ["nurse", "registered nurse", "clinical", "healthcare"],
    "md": ["doctor", "physician", "medical", "clinical"],
    "llm": ["law", "legal", "master of laws"],
    "mba": ["business", "management", "finance", "strategy"],
}

# ISO-2 Country -> (Country Name, Region)
ISO_COUNTRIES: dict[str, tuple[str, str]] = {
    "US": ("United States", "North America"),
    "CA": ("Canada", "North America"),
    "MX": ("Mexico", "Latin America"),
    "BR": ("Brazil", "Latin America"),
    "AR": ("Argentina", "Latin America"),
    "CL": ("Chile", "Latin America"),
    "CO": ("Colombia", "Latin America"),
    "GB": ("United Kingdom", "Europe"),
    "UK": ("United Kingdom", "Europe"),
    "DE": ("Germany", "Europe"),
    "FR": ("France", "Europe"),
    "NL": ("Netherlands", "Europe"),
    "CH": ("Switzerland", "Europe"),
    "SE": ("Sweden", "Europe"),
    "NO": ("Norway", "Europe"),
    "DK": ("Denmark", "Europe"),
    "FI": ("Finland", "Europe"),
    "IT": ("Italy", "Europe"),
    "ES": ("Spain", "Europe"),
    "PT": ("Portugal", "Europe"),
    "IE": ("Ireland", "Europe"),
    "AT": ("Austria", "Europe"),
    "BE": ("Belgium", "Europe"),
    "HU": ("Hungary", "Europe"),
    "PL": ("Poland", "Europe"),
    "CZ": ("Czechia", "Europe"),
    "EU": ("European Union", "Europe"),
    "TR": ("Turkey", "Europe & MENA"),
    "AE": ("United Arab Emirates", "MENA"),
    "SA": ("Saudi Arabia", "MENA"),
    "QA": ("Qatar", "MENA"),
    "EG": ("Egypt", "MENA"),
    "MA": ("Morocco", "MENA"),
    "PK": ("Pakistan", "South Asia"),
    "IN": ("India", "South Asia"),
    "BD": ("Bangladesh", "South Asia"),
    "JP": ("Japan", "Asia-Pacific"),
    "KR": ("South Korea", "Asia-Pacific"),
    "CN": ("China", "Asia-Pacific"),
    "SG": ("Singapore", "Asia-Pacific"),
    "MY": ("Malaysia", "Asia-Pacific"),
    "TW": ("Taiwan", "Asia-Pacific"),
    "HK": ("Hong Kong", "Asia-Pacific"),
    "AU": ("Australia", "Australia & NZ"),
    "NZ": ("New Zealand", "Australia & NZ"),
    "ZA": ("South Africa", "Africa"),
    "KE": ("Kenya", "Africa"),
    "NG": ("Nigeria", "Africa"),
    "GLOBAL": ("Global / Multiple Countries", "Global"),
}

_CURRENCY_SYMBOLS: dict[str, str] = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "CHF": "CHF",
    "CAD": "CAD",
    "AUD": "AUD",
    "AED": "AED",
    "SAR": "SAR",
    "PKR": "PKR",
}

_MONEY_RANGE_RE = re.compile(
    r"(?P<cur>USD|EUR|GBP|CAD|AUD|CHF|JPY|INR|AED|SAR|PKR|\$|€|£|¥|₹)\s*"
    r"(?P<lo>\d[\d,]*(?:\.\d+)?)\s*(?P<lo_k>[kK])?"
    r"(?:\s*[-–—to]+\s*(?:USD|EUR|GBP|CAD|AUD|CHF|\$|€|£)?\s*(?P<hi>\d[\d,]*(?:\.\d+)?)\s*(?P<hi_k>[kK])?)?"
    r"(?:\s*/\s*(?P<unit>hr|hour|day|wk|week|mo|month|yr|year|task|project|word|min))?",
    re.IGNORECASE,
)


def expand_multilingual_query(keywords: Iterable[str]) -> list[str]:
    """Expand raw user search terms with canonical English + multilingual synonyms."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(term: str) -> None:
        t = re.sub(r"\s+", " ", (term or "").strip().lower())
        if t and t not in seen:
            seen.add(t)
            out.append(t)

    for raw in keywords:
        low = (raw or "").strip().lower()
        if not low:
            continue
        _add(low)
        for token in re.split(r"[\s,/;\-]+", low):
            if token in MULTILINGUAL_ALIASES:
                for syn in MULTILINGUAL_ALIASES[token]:
                    _add(syn)
        if low in MULTILINGUAL_ALIASES:
            for syn in MULTILINGUAL_ALIASES[low]:
                _add(syn)
    return out


def classify_faculties(text: str, existing: Iterable[str] | None = None) -> list[str]:
    """Return canonical academic faculty codes matching `text` (preserving legacy tags if needed)."""
    low = (text or "").lower()
    found: list[str] = []

    # Map any existing legacy tags first
    legacy_map = {
        "engineering": "engineering_cs",
        "medical": "medicine_health",
        "medicine": "medicine_health",
        "science": "natural_sciences",
        "sciences": "natural_sciences",
        "law": "law_policy",
        "policy": "law_policy",
        "economics": "economics_finance",
        "finance": "economics_finance",
        "business": "business_management",
        "mba": "business_management",
        "humanities": "humanities_languages",
        "arts": "arts_architecture",
        "architecture": "arts_architecture",
        "agriculture": "agriculture_climate",
        "climate": "agriculture_climate",
        "education": "education_social_work",
    }
    for tag in existing or []:
        t = (tag or "").strip().lower()
        mapped = legacy_map.get(t, t)
        if mapped in ACADEMIC_FACULTIES and mapped not in found:
            found.append(mapped)

    if any(k in low for k in ("all fields", "all disciplines", "all subjects", "any field", "all faculties", "interdisciplinary")):
        return list(ALL_FACULTY_CODES)

    for code, meta in ACADEMIC_FACULTIES.items():
        if code in found:
            continue
        if any(kw in low for kw in meta["keywords"]):
            found.append(code)

    return found or ["engineering_cs", "medicine_health", "natural_sciences", "business_management", "humanities_languages"]


def classify_work_discipline(title: str, summary: str = "") -> tuple[str, str]:
    """Return (canonical_discipline_code, ui_track) for any job or task title/summary."""
    t = (title or "").lower()
    combined = f"{t} {(summary or '').lower()[:500]}"

    # First check title (highest precision)
    for code, meta in WORK_DISCIPLINES.items():
        if any(kw in t for kw in meta["keywords"]):
            return code, str(meta["ui_track"])

    # Then check combined title + summary
    for code, meta in WORK_DISCIPLINES.items():
        if any(kw in combined for kw in meta["keywords"]):
            return code, str(meta["ui_track"])

    return "general_worldwide", "general"


def normalize_degree_levels(degrees: Iterable[str] | str) -> list[str]:
    raw_list = [degrees] if isinstance(degrees, str) else list(degrees or [])
    out: list[str] = []
    aliases = {
        "undergrad": "bachelors",
        "undergraduate": "bachelors",
        "bs": "bachelors",
        "ba": "bachelors",
        "bsc": "bachelors",
        "bachelor": "bachelors",
        "bachelors": "bachelors",
        "ms": "masters",
        "ma": "masters",
        "msc": "masters",
        "mba": "masters",
        "llm": "masters",
        "master": "masters",
        "masters": "masters",
        "graduate": "masters",
        "phd": "phd",
        "doctoral": "phd",
        "doctorate": "phd",
        "dphil": "phd",
        "postdoc": "postdoc",
        "postdoctoral": "postdoc",
        "medical_fellowship": "fellowship",
        "fellowship": "fellowship",
        "residency": "fellowship",
        "visiting": "fellowship",
        "vocational": "vocational",
        "diploma": "vocational",
        "certificate": "vocational",
    }
    for d in raw_list:
        low = (d or "").strip().lower()
        for key, canonical in aliases.items():
            if key == low or key in low:
                if canonical not in out:
                    out.append(canonical)
    return out or ["masters", "phd"]


def normalize_funding_type(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("fully funded", "full funding", "full scholarship", "100%", "tuition + stipend", "tuition + monthly")):
        return "fully_funded"
    if "bounty" in low or "prize" in low or "reward" in low:
        return "bounty"
    if "per task" in low or "per-task" in low or "hourly" in low or "fixed" in low or "/hr" in low:
        return "paid_task"
    if "tuition" in low and ("waiver" in low or "free" in low or "exempt" in low):
        return "tuition_waiver"
    if "stipend" in low or "living allowance" in low or "salary" in low:
        return "stipend"
    if "grant" in low or "research fund" in low or "fellowship" in low:
        return "grant"
    return "partial"


def normalize_work_mode(location: str, text: str = "") -> str:
    low = f"{location or ''} {text or ''}".lower()
    if "hybrid" in low:
        return "hybrid"
    if any(k in low for k in ("remote", "anywhere", "worldwide", "distributed", "home-based", "work from home", "wfh")):
        return "remote"
    return "on_site"


def normalize_salary_currency(text: str, fallback: str = "Not listed") -> tuple[str, str]:
    """Return (formatted_salary, iso_currency_code) from free text."""
    for m in _MONEY_RANGE_RE.finditer(text or ""):
        raw_cur = m.group("cur")
        cur_code = _CURRENCY_SYMBOLS.get(raw_cur.upper(), _CURRENCY_SYMBOLS.get(raw_cur, raw_cur.upper()))
        lo_str = m.group("lo").replace(",", "")
        try:
            lo_val = float(lo_str)
        except ValueError:
            continue
        if m.group("lo_k"):
            lo_val *= 1000.0
        unit = (m.group("unit") or "").lower()
        if lo_val < 12 and not unit and not m.group("lo_k"):
            continue
        hi_raw = m.group("hi")
        if hi_raw:
            try:
                hi_val = float(hi_raw.replace(",", ""))
                if m.group("hi_k"):
                    hi_val *= 1000.0
                base = f"{cur_code} {int(lo_val):,}–{int(hi_val):,}"
            except ValueError:
                base = f"{cur_code} {int(lo_val):,}"
        else:
            base = f"{cur_code} {int(lo_val):,}"
        if unit:
            base = f"{base}/{unit}"
        return base, cur_code
    return fallback, ""


def normalize_country_region(code_or_name: str) -> tuple[str, str]:
    """Return (country_name, region_name) from ISO-2 code or country name."""
    raw = (code_or_name or "").strip()
    if not raw:
        return "Global", "Global"
    up = raw.upper()
    if up in ISO_COUNTRIES:
        return ISO_COUNTRIES[up]
    low = raw.lower()
    for _, (name, reg) in ISO_COUNTRIES.items():
        if name.lower() in low or low in name.lower():
            return name, reg
    return raw, "Global"


def parse_deadline_iso(deadline_text: str) -> str:
    """Extract an ISO YYYY-MM-DD deadline if an explicit date is present, else empty string."""
    if not deadline_text:
        return ""
    direct = normalize_date_iso(deadline_text)
    if direct:
        return direct
    # Match patterns like "15 October 2026" or "October 15, 2026" or "Nov 2026"
    m1 = re.search(
        r"\b(\d{1,2})\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(20\d{2})\b",
        deadline_text,
        re.IGNORECASE,
    )
    if m1:
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(f"{m1.group(1)} {m1.group(2)[:3]} {m1.group(3)}", "%d %b %Y").strftime("%Y-%m-%d")
            except ValueError:
                pass
    m2 = re.search(
        r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2}),?\s+(20\d{2})\b",
        deadline_text,
        re.IGNORECASE,
    )
    if m2:
        try:
            return datetime.strptime(f"{m2.group(1)[:3]} {m2.group(2)} {m2.group(3)}", "%b %d %Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def utc_today_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")
