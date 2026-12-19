"""Global Research Grants, Lab Funding & Postdoctoral Fellowships Discovery Engine.

Combines live public funder APIs (NSF Awards, OpenAlex Funded Works, NIH RePORTER) with
22 verified global research grant & postdoctoral fellowship portals across all disciplines.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import urllib.parse
import urllib.request
import ssl

from uni_bot.config import USER_AGENT
from uni_bot.http_client import normalize_date_iso, strip_html
from uni_bot.models import ResearchGrant
from uni_bot.sources import SOURCE_REGISTRY, SourceDescriptor, fetch_cached_json
from uni_bot.taxonomy import (
    ALL_FACULTY_CODES,
    classify_faculties,
    expand_multilingual_query,
    utc_today_iso,
)

OFFICIAL_RESEARCH_GRANTS: list[dict] = [
    {
        "title": "Marie Skłodowska-Curie Actions (MSCA) — Postdoctoral & Doctoral Networks",
        "url": "https://marie-sklodowska-curie-actions.ec.europa.eu/calls",
        "funder": "European Commission (Horizon Europe)",
        "country": "European Union",
        "region": "Europe",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Postdoc / Doctoral Fellowship",
        "amount_info": "€5,080–€6,000+/month living + mobility + family + research allowance",
        "deadline_at": "2026-09-10",
        "eligibility": "Researchers of ANY nationality moving to a European host institution (all disciplines)",
        "summary": "Europe's flagship fully funded fellowship for doctoral and postdoctoral researchers across engineering, medicine, law, humanities, social sciences, and climate.",
    },
    {
        "title": "European Research Council (ERC) — Starting, Consolidator & Synergy Grants",
        "url": "https://erc.europa.eu/apply-grant",
        "funder": "European Research Council",
        "country": "European Union",
        "region": "Europe",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Frontier Research Grant",
        "amount_info": "€1.5M–€2.5M (+ €1M start-up for researchers moving to Europe)",
        "deadline_at": "2026-10-15",
        "eligibility": "Principal Investigators of any nationality with 2–12 years post-PhD experience",
        "summary": "Premier investigator-driven frontier research grants open to all fields of science, engineering, medicine, and humanities.",
    },
    {
        "title": "Alexander von Humboldt Research Fellowships (Germany) — Postdocs & Experienced Researchers",
        "url": "https://www.humboldt-foundation.de/en/apply/sponsorship-programmes/humboldt-research-fellowship",
        "funder": "Alexander von Humboldt Foundation",
        "country": "Germany",
        "region": "Europe",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Postdoctoral Research Fellowship",
        "amount_info": "€2,700–€3,200/month tax-free + travel + German course + family allowance",
        "deadline_at": "",
        "eligibility": "PhD holders from ANY country & ANY academic discipline with a German university host",
        "summary": "Rolling applications year-round for 6–24 month fully funded research stays at any German university or Max Planck/Fraunhofer institute.",
    },
    {
        "title": "JSPS Postdoctoral Fellowships for Research in Japan (Standard & Short-Term)",
        "url": "https://www.jsps.go.jp/english/e-fellow/",
        "funder": "Japan Society for the Promotion of Science",
        "country": "Japan",
        "region": "Asia-Pacific",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Postdoctoral Fellowship",
        "amount_info": "JPY 362,000/month + round-trip airfare + settling-in + research grant (KAKENHI)",
        "deadline_at": "2026-09-01",
        "eligibility": "International PhD holders across humanities, social sciences, natural sciences, engineering & medicine",
        "summary": "Official Japanese government research fellowships for international scholars hosted at Japanese national universities.",
    },
    {
        "title": "Wellcome Trust Early-Career & Discovery Awards — Health, Life & Humanities",
        "url": "https://wellcome.org/grant-funding/schemes/early-career-awards",
        "funder": "Wellcome Trust",
        "country": "United Kingdom / Global LMICs",
        "region": "Global",
        "fields": ["medicine_health", "natural_sciences", "humanities_languages", "engineering_cs"],
        "grant_type": "Early-Career Research Grant",
        "amount_info": "Full salary + up to £400,000 research expenses over 5 years",
        "deadline_at": "2026-10-01",
        "eligibility": "Early-career researchers based in UK, Ireland, or low- and middle-income countries (including Pakistan & South Asia)",
        "summary": "Major 5-year independent research awards spanning biomedical science, clinical research, public health, bioengineering, and medical humanities.",
    },
    {
        "title": "TWAS — World Academy of Sciences Research Grants & PhD/Postdoc Fellowships",
        "url": "https://twas.org/opportunities",
        "funder": "UNESCO / TWAS",
        "country": "Global / Developing Countries",
        "region": "Global",
        "fields": ["engineering_cs", "medicine_health", "natural_sciences", "agriculture_climate"],
        "grant_type": "Research Grant & Fellowship",
        "amount_info": "Up to $30,000 lab equipment grants + full South-South PhD/Postdoc stipends",
        "deadline_at": "2026-08-31",
        "eligibility": "Scientists and PhD/Postdoc fellows from developing nations (including Pakistan, India, Bangladesh, Africa, LatAm)",
        "summary": "Dedicated UNESCO/TWAS funding for equipment grants, collaborative visits, and fully funded PhD/postdoctoral training.",
    },
    {
        "title": "NIH Fogarty International Center — Global Health & Clinical Research Grants",
        "url": "https://www.fic.nih.gov/Funding/Pages/default.aspx",
        "funder": "US National Institutes of Health (NIH)",
        "country": "United States / Global",
        "region": "North America",
        "fields": ["medicine_health", "natural_sciences", "agriculture_climate", "education_social_work"],
        "grant_type": "Global Health Research Grant",
        "amount_info": "$100,000–$500,000+/yr direct research & training funding",
        "deadline_at": "2026-11-15",
        "eligibility": "US & LMIC institutional collaborations and emerging global health leaders",
        "summary": "Official NIH funding mechanisms supporting clinical research capacity, infectious disease, maternal health, and biomedical informatics worldwide.",
    },
    {
        "title": "UKRI & Royal Society Newton International Fellowships (UK)",
        "url": "https://royalsociety.org/grants/newton-international/",
        "funder": "The Royal Society / British Academy",
        "country": "United Kingdom",
        "region": "Europe",
        "fields": ["engineering_cs", "medicine_health", "natural_sciences", "humanities_languages"],
        "grant_type": "Postdoctoral Fellowship",
        "amount_info": "£280,000 over 2 years (salary + research + relocation + follow-on alumni grants)",
        "deadline_at": "2026-03-18",
        "eligibility": "Non-UK early-career PhD researchers worldwide across sciences, engineering, and humanities",
        "summary": "Prestigious 2-year UK research fellowship with follow-on alumni funding to sustain international lab collaborations.",
    },
    {
        "title": "Human Frontier Science Program (HFSP) — Cross-Disciplinary Postdoc Fellowships",
        "url": "https://www.hfsp.org/funding/hfsp-funding/postdoctoral-fellowships",
        "funder": "HFSP International Organization",
        "country": "Global (50+ Host Countries)",
        "region": "Global",
        "fields": ["medicine_health", "natural_sciences", "engineering_cs"],
        "grant_type": "Postdoctoral Fellowship",
        "amount_info": "3-year international living, research & travel allowance",
        "deadline_at": "2026-05-14",
        "eligibility": "PhDs changing research fields (e.g., physics/CS moving into biology/neuroscience) and relocating internationally",
        "summary": "High-prestige frontier life-sciences fellowships welcoming engineers, mathematicians, and computer scientists.",
    },
    {
        "title": "EMBO Postdoctoral Fellowships — Molecular Biology & Biomedical Research",
        "url": "https://www.embo.org/funding/fellowships-grants-and-career-support/postdoctoral-fellowships/",
        "funder": "European Molecular Biology Organization",
        "country": "Europe & Global",
        "region": "Europe",
        "fields": ["medicine_health", "natural_sciences"],
        "grant_type": "Postdoctoral Fellowship",
        "amount_info": "2-year competitive salary/stipend + relocation + child care support",
        "deadline_at": "2026-08-14",
        "eligibility": "International PhD researchers moving to a new country in life sciences",
        "summary": "Two annual evaluation rounds supporting internationally mobile molecular and biomedical researchers.",
    },
    {
        "title": "SNSF Ambizione & Postdoc.Mobility Grants (Switzerland)",
        "url": "https://www.snf.ch/en/funding",
        "funder": "Swiss National Science Foundation",
        "country": "Switzerland",
        "region": "Europe",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Independent Lab / Postdoc Grant",
        "amount_info": "CHF 250,000–CHF 400,000+ (PI salary + research team/project costs)",
        "deadline_at": "2026-11-01",
        "eligibility": "Young researchers of all nationalities establishing independent projects at Swiss universities (ETH, EPFL, UZH)",
        "summary": "Switzerland's premier independent early-career research grants across all scientific, economic, legal, and humanities disciplines.",
    },
    {
        "title": "DAAD Research Grants — Doctoral & Short-Term Research Stays in Germany",
        "url": "https://www.daad.de/en/studying-in-germany/scholarships/daad-funding-programmes/",
        "funder": "DAAD (German Academic Exchange Service)",
        "country": "Germany",
        "region": "Europe",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Doctoral / Research Visit Grant",
        "amount_info": "€1,300/month + travel + health insurance + research allowance",
        "deadline_at": "2026-10-15",
        "eligibility": "Doctoral candidates, postdocs, and faculty from all fields & countries",
        "summary": "Funds 2–12 month research visits and full 3–4 year doctorates at German state universities and research institutes.",
    },
    {
        "title": "Banting Postdoctoral Fellowships (Canada) — CIHR, NSERC & SSHRC",
        "url": "https://banting.fellowships-bourses.gc.ca/",
        "funder": "Government of Canada",
        "country": "Canada",
        "region": "North America",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Postdoctoral Fellowship",
        "amount_info": "CAD $70,000/year for 2 years",
        "deadline_at": "2026-09-17",
        "eligibility": "Canadian and international PhDs in Health (CIHR), Natural Sciences/Engineering (NSERC), or Humanities/Social Sciences (SSHRC)",
        "summary": "Canada's top postdoctoral fellowship attracting world-class researchers across every faculty.",
    },
    {
        "title": "Fulbright Visiting Scholar & Postdoctoral Research Program",
        "url": "https://fulbrightscholars.org/non-us-scholars",
        "funder": "US Department of State / USEFP",
        "country": "United States",
        "region": "North America",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Visiting Scholar / Research Grant",
        "amount_info": "Monthly living stipend + J-1 visa + health coverage + round-trip flights",
        "deadline_at": "2026-10-15",
        "eligibility": "University faculty and PhD researchers from 155+ countries (including Pakistan via USEFP)",
        "summary": "Funds 3–10 month collaborative research & lecturing stays at leading US universities in all fields.",
    },
    {
        "title": "Gates Foundation Grand Challenges — Open Global Innovation Grants",
        "url": "https://gcgh.grandchallenges.org/grant-opportunities",
        "funder": "Bill & Melinda Gates Foundation",
        "country": "Global",
        "region": "Global",
        "fields": ["medicine_health", "agriculture_climate", "engineering_cs", "economics_finance", "education_social_work"],
        "grant_type": "Seed Innovation Grant",
        "amount_info": "$100,000–$250,000+ Phase I grants (up to $1M Phase II)",
        "deadline_at": "",
        "eligibility": "Researchers, labs, startups, and NGOs worldwide — strong priority for LMIC-led teams",
        "summary": "Open rolling RFPs for AI in global health, maternal care, climate-resilient agriculture, education, and financial inclusion.",
    },
    {
        "title": "Branco Weiss Fellowship — Society in Science (ETH Zurich)",
        "url": "https://brancoweissfellowship.org/",
        "funder": "ETH Zurich / Society in Science",
        "country": "Global (Any Host Institution)",
        "region": "Global",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Independent Fellowship",
        "amount_info": "CHF 100,000/year for up to 5 years (portable worldwide)",
        "deadline_at": "2027-01-15",
        "eligibility": "Postdocs worldwide within 5 years of PhD pursuing unconventional interdisciplinary research",
        "summary": "Flexible 5-year portable fellowship usable at any academic institution worldwide across science, engineering, law, and humanities.",
    },
    {
        "title": "ARC DECRA — Discovery Early Career Researcher Award (Australia)",
        "url": "https://www.arc.gov.au/funding-research/funding-schemes/discovery-program/discovery-early-career-researcher-award-decra",
        "funder": "Australian Research Council",
        "country": "Australia",
        "region": "Australia & NZ",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Early-Career Research Grant",
        "amount_info": "AUD $450,000+ over 3 years (salary + project funding)",
        "deadline_at": "2026-03-25",
        "eligibility": "Researchers of any nationality within 5 years of PhD hosted at an Australian university",
        "summary": "Premier 3-year Australian independent research award across all academic faculties.",
    },
    {
        "title": "AXA Research Fund — Postdoctoral Fellowships (Climate, Health & Socio-Economics)",
        "url": "https://www.axa-research.org/en/page/fellowships",
        "funder": "AXA Research Fund",
        "country": "Global",
        "region": "Global",
        "fields": ["agriculture_climate", "medicine_health", "economics_finance", "law_policy", "engineering_cs"],
        "grant_type": "Postdoctoral Fellowship",
        "amount_info": "€130,000–€140,000 for 2 years",
        "deadline_at": "",
        "eligibility": "Promising early-career researchers nominated by accredited host universities worldwide",
        "summary": "Supports transformative research on climate resilience, pandemic/health risk, AI ethics, and socio-economic stability.",
    },
    {
        "title": "Horizon Europe Funding & Tenders Portal — Live Open Calls",
        "url": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/home",
        "funder": "European Commission",
        "country": "European Union & Associated Countries",
        "region": "Europe",
        "fields": list(ALL_FACULTY_CODES),
        "grant_type": "Consortium & Individual Calls",
        "amount_info": "€95.5 Billion program (€100K–€10M per call)",
        "deadline_at": "",
        "eligibility": "Universities, research labs, SMEs, and international consortium partners globally",
        "summary": "Official EU portal listing all open research grants across Health, Culture, Civil Security, Digital/Industry/Space, Climate/Energy, and Food/Bioeconomy.",
    },
    {
        "title": "NSF (US National Science Foundation) — Open Funding Search",
        "url": "https://new.nsf.gov/funding/opportunities",
        "funder": "US National Science Foundation",
        "country": "United States",
        "region": "North America",
        "fields": ["engineering_cs", "natural_sciences", "education_social_work", "agriculture_climate", "economics_finance"],
        "grant_type": "Federal Research Grant",
        "amount_info": "$100,000–$2,000,000+ per award",
        "deadline_at": "",
        "eligibility": "US institutions and international co-PIs across STEM, social sciences, economics, and education",
        "summary": "Primary US federal research funding agency covering engineering, AI, math, earth/climate, economics, and STEM education.",
    },
    {
        "title": "Social Science Research Council (SSRC) — International Fellowships & Grants",
        "url": "https://www.ssrc.org/fellowships-and-opportunities/",
        "funder": "Social Science Research Council",
        "country": "Global",
        "region": "Global",
        "fields": ["law_policy", "economics_finance", "humanities_languages", "education_social_work"],
        "grant_type": "Social Science / Humanities Grant",
        "amount_info": "$10,000–$75,000+ dissertation & postdoctoral fellowships",
        "deadline_at": "",
        "eligibility": "Doctoral students and scholars globally in law, policy, economics, history, sociology, and education",
        "summary": "Leading global research fellowships dedicated specifically to social sciences, governance, humanities, and development policy.",
    },
    {
        "title": "Graham Foundation & Aga Khan Program — Architecture, Urbanism & Arts Grants",
        "url": "https://www.grahamfoundation.org/grant_programs",
        "funder": "Graham Foundation / AKPIA",
        "country": "Global",
        "region": "Global",
        "fields": ["arts_architecture", "humanities_languages", "agriculture_climate"],
        "grant_type": "Arts & Architecture Research Grant",
        "amount_info": "$10,000–$30,000 individual research, exhibition & publication grants",
        "deadline_at": "2026-09-15",
        "eligibility": "Architects, designers, historians, curators, and researchers of any nationality",
        "summary": "Supports independent architectural, urban-planning, design, and cultural heritage research worldwide.",
    },
]


def _scan_nsf_awards(keywords: list[str]) -> list[ResearchGrant]:
    """Query the free US NSF Awards Public API for recent active funded research labs & grants."""
    q = keywords[0] if keywords else "artificial intelligence climate health"
    params = urllib.parse.urlencode(
        {
            "keyword": q,
            "rpp": 15,
            "printFields": "id,title,agency,awardeeName,awardeeStateCode,fundsObligatedAmt,startDate,expDate,piFirstName,piLastName,abstractText",
        }
    )
    url = f"https://api.nsf.gov/services/v1/awards.json?{params}"
    data = fetch_cached_json(url, timeout=10)
    awards = ((data.get("response") or {}).get("award") or [])[:15]
    out: list[ResearchGrant] = []
    for a in awards:
        aid = str(a.get("id") or "").strip()
        title = strip_html(a.get("title") or "")
        if not aid or not title:
            continue
        inst = strip_html(a.get("awardeeName") or "US University")
        pi = f"{a.get('piFirstName', '')} {a.get('piLastName', '')}".strip()
        amt_raw = str(a.get("fundsObligatedAmt") or "").strip()
        amt = f"USD ${int(float(amt_raw)):,} funded award" if amt_raw.replace(".", "", 1).isdigit() else "Active NSF Award"
        abstract = strip_html(a.get("abstractText") or "")[:300]
        exp_date = normalize_date_iso(a.get("expDate"))
        start_date = normalize_date_iso(a.get("startDate"))
        fields = classify_faculties(f"{title} {abstract}")
        out.append(
            ResearchGrant(
                title=f"NSF Funded Lab: {title}",
                url=f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={aid}",
                funder=f"NSF · {inst}" + (f" (PI: {pi})" if pi else ""),
                country="United States",
                region="North America",
                fields=fields,
                grant_type="Active Funded Research Lab (NSF)",
                amount_info=amt,
                deadline_at=exp_date,
                eligibility=f"Active funded PI lab at {inst} — strong target for funded PhD/Postdoc/RA inquiry",
                summary=abstract or f"Active NSF-funded project at {inst}.",
                source_name="NSF Awards API",
                source_tier="official_api",
                published_at=start_date or utc_today_iso(),
                trust_score=93,
            )
        )
    return out


def _scan_nih_reporter(keywords: list[str]) -> list[ResearchGrant]:
    """Query the public NIH RePORTER v2 API for newly funded active biomedical & clinical labs."""
    q = keywords[0] if keywords else "medical imaging oncology genomics"
    payload = json.dumps(
        {
            "criteria": {
                "advanced_text_search": {"operator": "and", "search_field": "projecttitle,terms", "search_text": q},
                "fiscal_years": [2025, 2026],
            },
            "offset": 0,
            "limit": 12,
            "sort_field": "award_amount",
            "sort_order": "desc",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.reporter.nih.gov/v2/projects/search",
        data=payload,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10, context=ssl.create_default_context()) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    out: list[ResearchGrant] = []
    for p in (data.get("results") or [])[:12]:
        title = strip_html(p.get("project_title") or "")
        pnum = (p.get("project_num") or p.get("core_project_num") or "").strip()
        if not title or not pnum:
            continue
        org = strip_html((p.get("organization") or {}).get("org_name") or "Medical University")
        country = strip_html((p.get("organization") or {}).get("org_country") or "United States")
        amt_val = p.get("award_amount")
        amt = f"USD ${int(amt_val):,} NIH award" if amt_val else "Active NIH Grant"
        pis = [strip_html(x.get("full_name") or "") for x in (p.get("principal_investigators") or []) if x.get("full_name")]
        pi_str = f" (PI: {pis[0]})" if pis else ""
        abstract = strip_html(p.get("abstract_text") or "")[:300]
        end_iso = normalize_date_iso(p.get("project_end_date"))
        start_iso = normalize_date_iso(p.get("award_notice_date") or p.get("project_start_date"))
        out.append(
            ResearchGrant(
                title=f"NIH Funded Lab: {title}",
                url=f"https://reporter.nih.gov/project-details/{urllib.parse.quote(str(p.get('appl_id') or pnum))}",
                funder=f"NIH · {org}{pi_str}",
                country=country.title() if country.isupper() else country,
                region="North America" if "united states" in country.lower() else "Global",
                fields=classify_faculties(f"medicine biomedical {title} {abstract}"),
                grant_type="Active Funded Medical Lab (NIH)",
                amount_info=amt,
                deadline_at=end_iso,
                eligibility=f"Funded biomedical PI lab at {org} — ideal for funded PhD, MD/PhD, Postdoc & clinical RA inquiries",
                summary=abstract or f"Active NIH-funded medical research project ({pnum}) at {org}.",
                source_name="NIH RePORTER API",
                source_tier="official_api",
                published_at=start_iso or utc_today_iso(),
                trust_score=94,
            )
        )
    return out


def _scan_openalex_funders(keywords: list[str]) -> list[ResearchGrant]:
    """Query OpenAlex Funders API to surface active global research funding agencies across all fields."""
    q = keywords[0] if keywords else ""
    params: dict[str, object] = {"per-page": 15, "sort": "grants_count:desc"}
    if q:
        params["search"] = q
    url = f"https://api.openalex.org/funders?{urllib.parse.urlencode(params)}"
    data = fetch_cached_json(url, timeout=10)
    out: list[ResearchGrant] = []
    for f in (data.get("results") or [])[:15]:
        name = strip_html(f.get("display_name") or "")
        hp = (f.get("homepage_url") or f.get("id") or "").strip()
        if not name or not hp:
            continue
        cc = (f.get("country_code") or "GLOBAL").upper()
        grants_cnt = int(f.get("grants_count") or 0)
        works_cnt = int(f.get("works_count") or 0)
        desc = strip_html(f.get("description") or "")[:280]
        fields = classify_faculties(f"{name} {desc}")
        out.append(
            ResearchGrant(
                title=f"Research Funder: {name}",
                url=hp,
                funder=name,
                country=cc,
                region="Global",
                fields=fields,
                grant_type="Major Global Research Funder",
                amount_info=f"{grants_cnt:,} tracked grants · {works_cnt:,} funded papers",
                deadline_at="",
                eligibility="Check official funder portal for open calls, PhD/postdoc fellowships & lab grants",
                summary=desc or f"Active global research funding organization tracked in OpenAlex ({grants_cnt:,} awards).",
                source_name="OpenAlex Funders API",
                source_tier="official_api",
                published_at=utc_today_iso(),
                trust_score=89,
            )
        )
    return out


def _register_grant_sources() -> None:
    SOURCE_REGISTRY.register_many(
        [
            SourceDescriptor("grants_curated", "Curated Global Research Grants & Fellowships (22)", "grants", "curated_portal", "https://ec.europa.eu/info/funding-tenders/", fields=("all_fields",), regions=("Global",)),
            SourceDescriptor("grants_nsf", "NSF Awards Public API", "grants", "official_api", "https://api.nsf.gov/services/v1/awards.json", fields=("engineering_cs", "natural_sciences", "education_social_work", "economics_finance"), regions=("North America",)),
            SourceDescriptor("grants_nih", "NIH RePORTER v2 Public API", "grants", "official_api", "https://api.reporter.nih.gov/v2/projects/search", fields=("medicine_health", "natural_sciences"), regions=("North America", "Global")),
            SourceDescriptor("grants_openalex_funders", "OpenAlex Global Funders API", "grants", "official_api", "https://api.openalex.org/funders", fields=("all_fields",), regions=("Global",)),
        ]
    )


_register_grant_sources()


def discover_grants(
    *,
    keywords: list[str] | None = None,
    fields: list[str] | None = None,
    include_live_apis: bool = True,
) -> tuple[list[ResearchGrant], list[str]]:
    """Discover curated & live research grants, active funded labs, and postdoc fellowships."""
    raw_kws = [k.strip().lower() for k in (keywords or []) if k.strip()]
    clean_kws = expand_multilingual_query(raw_kws)[:5] if raw_kws else []
    field_set = {f.lower() for f in (fields or []) if f and f.lower() != "all"}

    all_grants: list[ResearchGrant] = []
    errors: list[str] = []
    today = utc_today_iso()

    for g in OFFICIAL_RESEARCH_GRANTS:
        all_grants.append(
            ResearchGrant(
                title=g["title"],
                url=g["url"],
                funder=g["funder"],
                country=g["country"],
                region=g["region"],
                fields=list(g["fields"]),
                grant_type=g["grant_type"],
                amount_info=g["amount_info"],
                deadline_at=g.get("deadline_at", ""),
                eligibility=g["eligibility"],
                summary=g["summary"],
                source_name="Verified Global Funder",
                source_tier="curated_portal",
                published_at=today,
                trust_score=96,
            )
        )
    SOURCE_REGISTRY.record_success("grants_curated", len(all_grants), 1)

    if include_live_apis:
        live_fetchers = [
            ("grants_nsf", lambda: _scan_nsf_awards(clean_kws)),
            ("grants_nih", lambda: _scan_nih_reporter(clean_kws)),
            ("grants_openalex_funders", lambda: _scan_openalex_funders(clean_kws)),
        ]
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = {pool.submit(SOURCE_REGISTRY.run_source, sid, fn): sid for sid, fn in live_fetchers}
            for fut in as_completed(futs):
                try:
                    items, err = fut.result()
                    all_grants.extend(items)
                    if err:
                        errors.append(err)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{futs[fut]}: {exc}")

    deduped: dict[str, ResearchGrant] = {}
    for g in all_grants:
        if field_set and not (field_set & {f.lower() for f in g.fields}):
            continue
        if clean_kws:
            hay = f"{g.title} {g.funder} {g.country} {g.grant_type} {g.summary} {' '.join(g.fields)}".lower()
            if not any(kw in hay for kw in clean_kws):
                continue
            g.trust_score = min(100, g.trust_score + 4)
        fp = g.fingerprint
        if fp not in deduped or g.trust_score > deduped[fp].trust_score:
            deduped[fp] = g

    ranked = sorted(deduped.values(), key=lambda x: (x.trust_score, x.published_at), reverse=True)
    return ranked[:120], errors
