"""Worldwide Conferences, Academic Seminars, Workshops & Global Summits Discovery Engine.

Combines 14 live APIs & RSS feeds (UN/ReliefWeb Training & Seminars API, OpenAlex Conference Venues API,
Confs.tech Global Conference JSON feeds, WikiCFP Call-for-Papers feeds, and Live Global Conference News RSS)
with 28 flagship international conferences & seminars across all 10 faculties worldwide.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import urllib.parse
import xml.etree.ElementTree as ET

from uni_bot.http_client import normalize_date_iso, strip_html
from uni_bot.models import ConferenceEvent
from uni_bot.sources import (
    SOURCE_REGISTRY,
    SourceDescriptor,
    fetch_cached_json,
    fetch_cached_raw,
)
from uni_bot.taxonomy import (
    ALL_FACULTY_CODES,
    classify_faculties,
    expand_multilingual_query,
    parse_deadline_iso,
    utc_today_iso,
)

# 28 Flagship Verified International Conferences, Seminars & Summits across ALL 10 Faculties
OFFICIAL_CONFERENCES: list[dict] = [
    # Engineering, AI & Tech
    {
        "title": "NeurIPS — Annual Conference on Neural Information Processing Systems",
        "url": "https://neurips.cc/",
        "organizer": "NeurIPS Foundation",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "North America / Global Virtual",
        "region": "North America",
        "fields": ["engineering_cs", "natural_sciences", "medicine_health"],
        "start_date": "2026-12-06",
        "cfp_deadline": "2026-05-15",
        "funding_or_fee": "Scholar & Student Travel Grants / Financial Aid Available",
        "summary": "World's premier AI, machine learning, and computational neuroscience conference featuring workshops, tutorials, and student travel awards.",
    },
    {
        "title": "ICML — International Conference on Machine Learning",
        "url": "https://icml.cc/",
        "organizer": "IMLS",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Global Rotating / Online",
        "region": "Global",
        "fields": ["engineering_cs", "natural_sciences"],
        "start_date": "2026-07-06",
        "cfp_deadline": "2026-01-30",
        "funding_or_fee": "Student Volunteers & Travel Grants Available",
        "summary": "Flagship global machine learning & AI conference with workshops, affinity group mentorship, and free volunteer registration.",
    },
    {
        "title": "IEEE ICRA — International Conference on Robotics and Automation",
        "url": "https://www.ieee-ras.org/conferences-workshops/fully-sponsored/icra",
        "organizer": "IEEE Robotics & Automation Society",
        "event_type": "conference",
        "format_mode": "in_person",
        "city_country": "Vienna, Austria",
        "region": "Europe",
        "fields": ["engineering_cs"],
        "start_date": "2026-06-01",
        "cfp_deadline": "2025-09-15",
        "funding_or_fee": "IEEE Student & Developing-Country Travel Grants",
        "summary": "Largest international robotics, autonomous systems, and industrial automation conference and exhibition.",
    },
    {
        "title": "Web Summit — Global Technology, Startups & Innovation Conference",
        "url": "https://websummit.com/",
        "organizer": "Web Summit",
        "event_type": "summit",
        "format_mode": "in_person",
        "city_country": "Lisbon, Portugal (plus Qatar & Rio editions)",
        "region": "Europe",
        "fields": ["engineering_cs", "business_management", "economics_finance", "arts_architecture"],
        "start_date": "2026-11-09",
        "cfp_deadline": "",
        "funding_or_fee": "Startup Scholarships, Women in Tech & Student Tickets",
        "summary": "70,000+ founders, investors, engineers, marketers, and policymakers gathering across Lisbon, Doha (Web Summit Qatar), and Rio.",
    },
    {
        "title": "LEAP & Web Summit Qatar — MENA Flagship Tech, AI & Business Summits",
        "url": "https://qatar.websummit.com/",
        "organizer": "Web Summit Qatar / MENA Tech",
        "event_type": "summit",
        "format_mode": "in_person",
        "city_country": "Doha, Qatar / Riyadh, Saudi Arabia",
        "region": "MENA",
        "fields": ["engineering_cs", "business_management", "economics_finance"],
        "start_date": "2027-02-01",
        "cfp_deadline": "",
        "funding_or_fee": "Founder & Student Passes Available",
        "summary": "Major Middle East innovation summits connecting startups, engineers, investors, and global tech leaders.",
    },
    {
        "title": "Hannover Messe — World's Leading Industrial Engineering & Energy Trade Fair",
        "url": "https://www.hannovermesse.de/en/",
        "organizer": "Deutsche Messe",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Hannover, Germany",
        "region": "Europe",
        "fields": ["engineering_cs", "agriculture_climate", "business_management"],
        "start_date": "2026-04-20",
        "cfp_deadline": "",
        "funding_or_fee": "Student & Trade Visitor Passes",
        "summary": "Global conference and expo for mechanical, electrical, energy, hydrogen, and Industry 4.0 engineering.",
    },
    # Medicine, Clinical & Public Health
    {
        "title": "World Health Summit (Berlin) — Global Medicine, Public Health & Policy",
        "url": "https://www.worldhealthsummit.org/",
        "organizer": "Charité – Universitätsmedizin Berlin & WHO",
        "event_type": "summit",
        "format_mode": "hybrid",
        "city_country": "Berlin, Germany & Free Global Livestream",
        "region": "Europe",
        "fields": ["medicine_health", "law_policy", "agriculture_climate"],
        "start_date": "2026-10-11",
        "cfp_deadline": "",
        "funding_or_fee": "100% Free Online Participation + Young Physician Fellowships",
        "summary": "Premier international forum uniting medical leaders, WHO policymakers, clinicians, and researchers with free online access worldwide.",
    },
    {
        "title": "ESC Congress — European Society of Cardiology Annual Medical Congress",
        "url": "https://www.escardio.org/Congresses-Events/ESC-Congress",
        "organizer": "European Society of Cardiology",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Munich, Germany & Online",
        "region": "Europe",
        "fields": ["medicine_health"],
        "start_date": "2026-08-28",
        "cfp_deadline": "2026-03-01",
        "funding_or_fee": "Reduced Fee for Students, Nurses & Developing Countries",
        "summary": "World's largest cardiovascular medicine congress featuring late-breaking clinical trials, seminars, and abstract awards.",
    },
    {
        "title": "ASCO Annual Meeting — Global Clinical Oncology Conference & Seminars",
        "url": "https://www.asco.org/meetings-education/meetings/annual-meeting",
        "organizer": "American Society of Clinical Oncology",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Chicago, USA & Online",
        "region": "North America",
        "fields": ["medicine_health", "natural_sciences"],
        "start_date": "2026-05-29",
        "cfp_deadline": "2026-01-27",
        "funding_or_fee": "International Development & Education Awards (IDEA) Travel Grants",
        "summary": "Flagship global cancer research and clinical oncology conference offering funded IDEA travel grants for LMIC physicians.",
    },
    {
        "title": "WHO OpenWHO & Global Health Research Seminars (Live Online)",
        "url": "https://www.who.int/news-room/events",
        "organizer": "World Health Organization (WHO)",
        "event_type": "seminar",
        "format_mode": "online",
        "city_country": "Geneva / Worldwide Online",
        "region": "Global",
        "fields": ["medicine_health", "education_social_work", "agriculture_climate"],
        "start_date": "",
        "cfp_deadline": "",
        "funding_or_fee": "100% Free Global Registration",
        "summary": "Continuous calendar of official WHO global health seminars, clinical briefings, epidemiology workshops, and policy webinars.",
    },
    {
        "title": "MICCAI — International Conference on Medical Image Computing & AI",
        "url": "https://miccai.org/",
        "organizer": "MICCAI Society",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Abu Dhabi, UAE / Global",
        "region": "MENA",
        "fields": ["medicine_health", "engineering_cs"],
        "start_date": "2026-10-04",
        "cfp_deadline": "2026-02-26",
        "funding_or_fee": "Student & RISE LMIC Travel Stipends",
        "summary": "Top international conference bridging biomedical engineering, radiology AI, surgical robotics, and clinical computing.",
    },
    # Natural Sciences, Climate & Agriculture
    {
        "title": "UN Climate Change Conference (COP31) — Global Climate & Sustainability Summit",
        "url": "https://unfccc.int/calendar/events-list",
        "organizer": "UNFCCC (United Nations)",
        "event_type": "summit",
        "format_mode": "hybrid",
        "city_country": "Global UN Host City & Online Broadcast",
        "region": "Global",
        "fields": ["agriculture_climate", "law_policy", "economics_finance", "engineering_cs"],
        "start_date": "2026-11-09",
        "cfp_deadline": "",
        "funding_or_fee": "Free Public Webcasts + Youth/Observer Fellowships",
        "summary": "World's largest climate science, clean energy, agriculture, and environmental policy summit with global side seminars.",
    },
    {
        "title": "EGU General Assembly — European Geosciences Union Conference",
        "url": "https://www.egu26.eu/",
        "organizer": "European Geosciences Union",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Vienna, Austria & Online",
        "region": "Europe",
        "fields": ["natural_sciences", "agriculture_climate", "engineering_cs"],
        "start_date": "2026-05-03",
        "cfp_deadline": "2026-01-15",
        "funding_or_fee": "Roland Schlich Travel Grants & Free Virtual Waivers for LMICs",
        "summary": "20,000+ earth, planetary, climate, hydrology, and environmental scientists gathering with full virtual access.",
    },
    {
        "title": "AAAS Annual Meeting — Interdisciplinary Science & Global Policy Conference",
        "url": "https://meetings.aaas.org/",
        "organizer": "American Association for the Advancement of Science",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "United States & Online",
        "region": "North America",
        "fields": list(ALL_FACULTY_CODES),
        "start_date": "2027-02-11",
        "cfp_deadline": "",
        "funding_or_fee": "Student E-Poster & Journalist/Early-Career Grants",
        "summary": "Major multidisciplinary gathering covering STEM, public health, science diplomacy, education, and climate innovation.",
    },
    {
        "title": "CERN & ICTP International Physics, Math & Computing Seminars (Trieste / Geneva)",
        "url": "https://indico.ictp.it/",
        "organizer": "UNESCO / Abdus Salam ICTP & CERN",
        "event_type": "seminar",
        "format_mode": "hybrid",
        "city_country": "Trieste, Italy & Worldwide Livestream",
        "region": "Europe",
        "fields": ["natural_sciences", "engineering_cs", "agriculture_climate"],
        "start_date": "",
        "cfp_deadline": "",
        "funding_or_fee": "No Registration Fee + Full Travel/Housing Grants for Developing Countries",
        "summary": "Year-round world-class schools, workshops, and seminars in Physics, AI, Math, Earth Sciences & Quantitative Life Sciences — founded by Pakistani Nobel Laureate Dr. Abdus Salam.",
    },
    # Law, Public Policy & International Relations
    {
        "title": "International Bar Association (IBA) Annual Conference — Global Legal Summit",
        "url": "https://www.ibanet.org/conferences",
        "organizer": "International Bar Association",
        "event_type": "conference",
        "format_mode": "in_person",
        "city_country": "Global Rotating Capital",
        "region": "Global",
        "fields": ["law_policy", "economics_finance", "business_management"],
        "start_date": "2026-10-04",
        "cfp_deadline": "",
        "funding_or_fee": "IBA Young Lawyers & Developing Bar Scholarships",
        "summary": "World's largest gathering of international lawyers, corporate counsel, judges, and human-rights & arbitration specialists.",
    },
    {
        "title": "OECD Forum & Global Public Policy Seminars (Paris / Online)",
        "url": "https://www.oecd.org/en/events.html",
        "organizer": "OECD",
        "event_type": "seminar",
        "format_mode": "hybrid",
        "city_country": "Paris, France & Free Online",
        "region": "Europe",
        "fields": ["law_policy", "economics_finance", "education_social_work", "agriculture_climate"],
        "start_date": "",
        "cfp_deadline": "",
        "funding_or_fee": "Free Online Public Registration",
        "summary": "High-level global policy seminars covering taxation, trade, AI governance, education systems, and sustainable growth.",
    },
    {
        "title": "Munich Security Conference & Global Diplomacy Forums",
        "url": "https://securityconference.org/en/",
        "organizer": "Munich Security Conference Foundation",
        "event_type": "summit",
        "format_mode": "hybrid",
        "city_country": "Munich, Germany & Online Broadcast",
        "region": "Europe",
        "fields": ["law_policy", "humanities_languages"],
        "start_date": "2027-02-12",
        "cfp_deadline": "",
        "funding_or_fee": "Free Global Public Livestream + Munich Young Leaders Program",
        "summary": "Premier international security, geopolitics, cyber-policy, and foreign-affairs summit with live public streams.",
    },
    # Economics, Finance & Business
    {
        "title": "World Bank & IMF Annual Meetings & Global Development Seminars",
        "url": "https://meetings.imf.org/",
        "organizer": "World Bank Group & IMF",
        "event_type": "seminar",
        "format_mode": "hybrid",
        "city_country": "Washington, D.C. / Global Livestream",
        "region": "North America",
        "fields": ["economics_finance", "law_policy", "business_management", "agriculture_climate"],
        "start_date": "2026-10-12",
        "cfp_deadline": "",
        "funding_or_fee": "100% Free Online Seminars + Civil Society Fellowship",
        "summary": "Flagship global macroeconomic, development finance, fintech, and poverty-reduction seminars streamed live worldwide.",
    },
    {
        "title": "AEA / ASSA Annual Meeting — Global Economics & Econometrics Conference",
        "url": "https://www.aeaweb.org/conference",
        "organizer": "American Economic Association",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "United States & Online",
        "region": "North America",
        "fields": ["economics_finance", "business_management"],
        "start_date": "2027-01-03",
        "cfp_deadline": "2026-04-15",
        "funding_or_fee": "Student & Graduate Researcher Registration Rates",
        "summary": "World's largest academic economics, finance, development, and econometrics conference and PhD job market.",
    },
    {
        "title": "Academy of Management (AOM) Annual Meeting — Business, Strategy & HR",
        "url": "https://aom.org/events/annual-meeting",
        "organizer": "Academy of Management",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Philadelphia, USA & Online",
        "region": "North America",
        "fields": ["business_management", "economics_finance", "education_social_work"],
        "start_date": "2026-07-31",
        "cfp_deadline": "2026-01-13",
        "funding_or_fee": "Doctoral Consortium & Developing-Economy Fee Waivers",
        "summary": "Premier global conference for business leadership, entrepreneurship, organizational behavior, strategy, and HR research.",
    },
    # Humanities, Fine Arts, Architecture & Media
    {
        "title": "SXSW — Global Creative, Film, Music, Design, Education & Tech Conference",
        "url": "https://www.sxsw.com/",
        "organizer": "SXSW",
        "event_type": "conference",
        "format_mode": "in_person",
        "city_country": "Austin, USA & London (SXSW London)",
        "region": "North America",
        "fields": ["arts_architecture", "humanities_languages", "business_management", "education_social_work", "engineering_cs"],
        "start_date": "2027-03-12",
        "cfp_deadline": "",
        "funding_or_fee": "Student & Community Volunteer Passes Available",
        "summary": "Iconic global convergence of film, design, architecture, digital marketing, journalism, education (SXSW EDU), and tech.",
    },
    {
        "title": "Venice Architecture & Art Biennale — International Symposia & Exhibitions",
        "url": "https://www.labiennale.org/en",
        "organizer": "La Biennale di Venezia",
        "event_type": "symposium",
        "format_mode": "in_person",
        "city_country": "Venice, Italy",
        "region": "Europe",
        "fields": ["arts_architecture", "humanities_languages", "agriculture_climate"],
        "start_date": "2026-05-09",
        "cfp_deadline": "",
        "funding_or_fee": "Student & University Group Accreditation",
        "summary": "World's premier international architecture, urban design, sustainable cities, and contemporary art symposium.",
    },
    {
        "title": "MLA & World Congress of Philosophy / Humanities International Symposia",
        "url": "https://www.mla.org/Convention",
        "organizer": "Modern Language Association & Global Humanities",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Global / Online",
        "region": "Global",
        "fields": ["humanities_languages", "education_social_work"],
        "start_date": "2027-01-07",
        "cfp_deadline": "2026-03-15",
        "funding_or_fee": "Graduate Student & Independent Scholar Travel Grants",
        "summary": "Leading global convention for languages, literature, translation, cultural studies, and humanities faculty.",
    },
    # Education, Social Work & Interdisciplinary Seminars
    {
        "title": "UNESCO Global Education, Media & Science Seminars (Live Worldwide)",
        "url": "https://www.unesco.org/en/events",
        "organizer": "UNESCO",
        "event_type": "seminar",
        "format_mode": "hybrid",
        "city_country": "Paris / Global Online",
        "region": "Global",
        "fields": ["education_social_work", "humanities_languages", "arts_architecture", "natural_sciences"],
        "start_date": "",
        "cfp_deadline": "",
        "funding_or_fee": "100% Free Global Registration",
        "summary": "Official calendar of UNESCO global education forums, AI-in-education seminars, heritage workshops, and open-science symposia.",
    },
    {
        "title": "AERA Annual Meeting — World's Largest Education Research Conference",
        "url": "https://www.aera.net/Events-Meetings/Annual-Meeting",
        "organizer": "American Educational Research Association",
        "event_type": "conference",
        "format_mode": "hybrid",
        "city_country": "Los Angeles / Virtual Global",
        "region": "North America",
        "fields": ["education_social_work", "humanities_languages"],
        "start_date": "2026-04-08",
        "cfp_deadline": "",
        "funding_or_fee": "International & Graduate Student Fellowships",
        "summary": "15,000+ educators, curriculum designers, psychologists, and policy researchers sharing global pedagogy breakthroughs.",
    },
    {
        "title": "Harvard, MIT, Oxford & Stanford Open Global Research Seminars (Online)",
        "url": "https://events.stanford.edu/",
        "organizer": "Leading Global Universities (Open Public Seminars)",
        "event_type": "seminar",
        "format_mode": "online",
        "city_country": "Worldwide Live Webinars",
        "region": "Global",
        "fields": list(ALL_FACULTY_CODES),
        "start_date": "",
        "cfp_deadline": "",
        "funding_or_fee": "100% Free Open Registration",
        "summary": "Daily live public research colloquia and guest lectures open to international students and professionals across all departments.",
    },
    {
        "title": "Global Entrepreneurship Congress (GEC) & Startup Summits",
        "url": "https://www.genglobal.org/gec",
        "organizer": "Global Entrepreneurship Network",
        "event_type": "summit",
        "format_mode": "in_person",
        "city_country": "Global Rotating Host (180+ Countries)",
        "region": "Global",
        "fields": ["business_management", "economics_finance", "law_policy", "engineering_cs"],
        "start_date": "2026-06-02",
        "cfp_deadline": "",
        "funding_or_fee": "Founder & Ecosystem Delegate Passes",
        "summary": "Unites founders, investors, researchers, and policymakers from 180+ nations for startup policy & venture seminars.",
    },
]

_CONFERENCE_NEWS_FEEDS: list[tuple[str, str, list[str], str]] = [
    (
        "conf_news_eng",
        "Global Engineering & AI Conferences RSS",
        ["engineering_cs", "natural_sciences"],
        '("international conference" OR "call for papers" OR "symposium") ("engineering" OR "AI" OR "robotics" OR "computer science" OR "energy") ("2026" OR "2027") when:30d',
    ),
    (
        "conf_news_med",
        "Global Medical & Health Congresses RSS",
        ["medicine_health"],
        '("medical congress" OR "healthcare conference" OR "clinical seminar" OR "public health summit") ("registration" OR "call for abstracts" OR "2026" OR "2027") when:30d',
    ),
    (
        "conf_news_biz_law",
        "Global Business, Finance & Law Summits RSS",
        ["business_management", "economics_finance", "law_policy"],
        '("international summit" OR "global conference" OR "annual forum") ("economics" OR "finance" OR "law" OR "business" OR "public policy") ("2026" OR "2027") when:30d',
    ),
    (
        "conf_news_climate_edu",
        "Global Climate, Arts, Humanities & Education Seminars RSS",
        ["agriculture_climate", "education_social_work", "humanities_languages", "arts_architecture"],
        '("international seminar" OR "world congress" OR "global symposium" OR "academic workshop") ("climate" OR "education" OR "architecture" OR "humanities" OR "sustainability") when:30d',
    ),
    (
        "conf_news_free_funded",
        "Free & Funded Travel-Grant Conferences RSS",
        list(ALL_FACULTY_CODES),
        '("conference" OR "seminar" OR "summit") ("fully funded" OR "travel grant" OR "free registration" OR "youth delegate") ("2026" OR "2027") when:30d',
    ),
]

_CONFS_TECH_TOPICS: list[tuple[str, str]] = [
    ("conf_tech_general", "general"),
    ("conf_tech_python", "python"),
    ("conf_tech_data", "data"),
    ("conf_tech_security", "security"),
    ("conf_tech_ux", "ux"),
    ("conf_tech_leadership", "leadership"),
]


def _classify_event_type(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("webinar", "seminar", "colloquium", "lecture series")):
        return "seminar"
    if any(k in low for k in ("workshop", "bootcamp", "training", "school")):
        return "workshop"
    if "summit" in low or "forum" in low:
        return "summit"
    if "symposium" in low:
        return "symposium"
    return "conference"


def _classify_format_mode(text: str) -> str:
    low = (text or "").lower()
    if "hybrid" in low:
        return "hybrid"
    if any(k in low for k in ("online", "virtual", "webinar", "livestream", "remote")):
        return "online"
    return "in_person"


def _scan_reliefweb_seminars(keywords: list[str]) -> list[ConferenceEvent]:
    """Fetch live global seminars, workshops & trainings from UN ReliefWeb Training API (150+ countries)."""
    params: dict[str, object] = {
        "appname": "uniapply-seminars",
        "limit": 30,
        "preset": "latest",
        "fields[include][]": ["title", "url", "date.start", "date.registration", "date.created", "country.name", "city", "source.name", "format.name", "cost", "theme.name", "body"],
    }
    if keywords:
        params["query[value]"] = keywords[0]
    url = f"https://api.reliefweb.int/v1/training?{urllib.parse.urlencode(params, doseq=True)}"
    data = fetch_cached_json(url, timeout=10)
    out: list[ConferenceEvent] = []
    for row in (data.get("data") or [])[:30]:
        f = row.get("fields") or {}
        title = strip_html(f.get("title") or "")
        e_url = (f.get("url") or "").strip()
        if not title or not e_url:
            continue
        org = strip_html(((f.get("source") or [{}])[0]).get("name") or "International Organization")
        countries = [strip_html(c.get("name") or "") for c in (f.get("country") or []) if c.get("name")]
        city = strip_html(f.get("city") or "")
        loc = ", ".join(p for p in [city, ", ".join(countries[:2])] if p) or "Global / Online"
        fmts = " ".join(strip_html(x.get("name") or "") for x in (f.get("format") or []))
        cost = strip_html(f.get("cost") or "")
        fee_label = "Free Seminar / Workshop" if "free" in cost.lower() else (f"Cost: {cost.title()}" if cost else "Check official registration")
        themes = ", ".join(strip_html(t.get("name") or "") for t in (f.get("theme") or [])[:3])
        body = strip_html(f.get("body") or "")[:300]
        dates = f.get("date") or {}
        start_d = normalize_date_iso(dates.get("start"))
        reg_d = normalize_date_iso(dates.get("registration"))
        pub_d = normalize_date_iso(dates.get("created"))
        out.append(
            ConferenceEvent(
                title=title,
                url=e_url,
                organizer=org,
                event_type=_classify_event_type(f"{title} {fmts}"),
                format_mode=_classify_format_mode(f"{loc} {fmts} {title}"),
                city_country=loc,
                region="Global",
                fields=classify_faculties(f"{title} {themes} {body}"),
                start_date=start_d,
                cfp_deadline=reg_d,
                funding_or_fee=fee_label,
                summary=f"{themes}. {body}".strip(". ") if themes else (body or f"Global seminar/workshop by {org}."),
                source_name="UN / ReliefWeb Seminars API",
                source_tier="official_api",
                published_at=pub_d or utc_today_iso(),
                trust_score=91,
            )
        )
    return out


def _scan_openalex_conference_venues(keywords: list[str]) -> list[ConferenceEvent]:
    """Query OpenAlex Sources API for active peer-reviewed academic conference series worldwide."""
    params: dict[str, object] = {
        "filter": "type:conference",
        "sort": "works_count:desc",
        "per-page": 18,
    }
    if keywords:
        params["search"] = keywords[0]
    url = f"https://api.openalex.org/sources?{urllib.parse.urlencode(params)}"
    data = fetch_cached_json(url, timeout=10)
    out: list[ConferenceEvent] = []
    for s in (data.get("results") or [])[:18]:
        name = strip_html(s.get("display_name") or "")
        hp = (s.get("homepage_url") or s.get("id") or "").strip()
        if not name or not hp:
            continue
        org = strip_html(s.get("host_organization_name") or "Academic Conference Series")
        cc = (s.get("country_code") or "Global").upper()
        works = int(s.get("works_count") or 0)
        cites = int(s.get("cited_by_count") or 0)
        topics = ", ".join((t.get("display_name") or "") for t in (s.get("topics") or [])[:3])
        out.append(
            ConferenceEvent(
                title=name,
                url=hp,
                organizer=org,
                event_type="conference",
                format_mode="hybrid",
                city_country=cc if len(cc) > 2 else f"International ({cc})",
                region="Global",
                fields=classify_faculties(f"{name} {topics}"),
                start_date="",
                cfp_deadline="",
                funding_or_fee=f"Peer-reviewed series · {works:,} papers · {cites:,} citations",
                summary=f"Active international academic conference series covering {topics or 'interdisciplinary research'}.",
                source_name="OpenAlex Conferences API",
                source_tier="official_api",
                published_at=utc_today_iso(),
                trust_score=88,
            )
        )
    return out


def _scan_confs_tech_feeds() -> list[ConferenceEvent]:
    """Pull live global 2026 conferences from the open-source confs.tech GitHub JSON datasets."""
    out: list[ConferenceEvent] = []

    def _one(sid: str, topic: str) -> list[ConferenceEvent]:
        def _fetch() -> list[ConferenceEvent]:
            url = f"https://raw.githubusercontent.com/tech-conferences/conference-data/main/conferences/2026/{topic}.json"
            data = fetch_cached_json(url, timeout=8)
            if not isinstance(data, list):
                return []
            rows: list[ConferenceEvent] = []
            for item in data[:16]:
                name = strip_html(item.get("name") or "")
                e_url = (item.get("url") or "").strip()
                if not name or not e_url:
                    continue
                city = strip_html(item.get("city") or "")
                country = strip_html(item.get("country") or "")
                is_online = bool(item.get("online"))
                loc = ", ".join(p for p in (city, country) if p) or ("Online / Global" if is_online else "Global")
                fmt = "hybrid" if (is_online and (city or country)) else ("online" if is_online else "in_person")
                start_d = normalize_date_iso(item.get("startDate"))
                cfp_d = normalize_date_iso(item.get("cfpEndDate"))
                rows.append(
                    ConferenceEvent(
                        title=name,
                        url=e_url,
                        organizer=f"Global {topic.title()} Community",
                        event_type="conference",
                        format_mode=fmt,
                        city_country=loc,
                        region="Global",
                        fields=classify_faculties(f"{name} {topic}"),
                        start_date=start_d,
                        cfp_deadline=cfp_d,
                        funding_or_fee="CFP Open / Check Student & Diversity Grants" if cfp_d else "Check official ticket & scholarship page",
                        summary=f"2026 {topic.title()} conference in {loc}" + (f" (CFP deadline: {cfp_d})" if cfp_d else "."),
                        source_name=f"Confs.tech ({topic.title()})",
                        source_tier="official_api",
                        published_at=start_d or utc_today_iso(),
                        trust_score=87,
                    )
                )
            return rows

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    with ThreadPoolExecutor(max_workers=len(_CONFS_TECH_TOPICS)) as pool:
        for fut in as_completed([pool.submit(_one, sid, t) for sid, t in _CONFS_TECH_TOPICS]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


def _scan_conference_news_feeds(keywords: list[str]) -> list[ConferenceEvent]:
    """Fetch live global conference, seminar & symposium announcements via RSS across all disciplines."""
    feeds = list(_CONFERENCE_NEWS_FEEDS)
    if keywords:
        q = f'("{keywords[0]}") ("conference" OR "seminar" OR "summit" OR "symposium" OR "workshop") ("2026" OR "2027") when:30d'
        feeds = [("conf_news_eng", f"Live Conference Search ({keywords[0]})", list(ALL_FACULTY_CODES), q)] + feeds[:2]

    def _one(sid: str, label: str, default_fields: list[str], query: str) -> list[ConferenceEvent]:
        def _fetch() -> list[ConferenceEvent]:
            params = urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
            url = f"https://news.google.com/rss/search?{params}"
            status, _, body = fetch_cached_raw(url, timeout=9)
            if status >= 400 or not body.strip():
                raise RuntimeError(f"HTTP {status}")
            root = ET.fromstring(body)
            rows: list[ConferenceEvent] = []
            for item in root.findall(".//item")[:10]:
                title = strip_html(item.findtext("title") or "")
                link = (item.findtext("link") or "").strip()
                desc = strip_html(item.findtext("description") or "")[:300]
                pub = normalize_date_iso(item.findtext("pubDate"))
                if not title or not link:
                    continue
                combined = f"{title} {desc}"
                rows.append(
                    ConferenceEvent(
                        title=title,
                        url=link,
                        organizer=label,
                        event_type=_classify_event_type(combined),
                        format_mode=_classify_format_mode(combined),
                        city_country="Global / See Announcement",
                        region="Global",
                        fields=classify_faculties(combined, existing=default_fields),
                        start_date=parse_deadline_iso(combined),
                        cfp_deadline="",
                        funding_or_fee="See official event announcement",
                        summary=desc or title,
                        source_name="Live Conference & Seminar Feed",
                        source_tier="rss_atom",
                        published_at=pub or utc_today_iso(),
                        trust_score=76,
                    )
                )
            return rows

        items, _ = SOURCE_REGISTRY.run_source(sid, _fetch)
        return items

    out: list[ConferenceEvent] = []
    with ThreadPoolExecutor(max_workers=len(feeds)) as pool:
        for fut in as_completed([pool.submit(_one, *f) for f in feeds]):
            try:
                out.extend(fut.result())
            except Exception:
                pass
    return out


def _register_conference_sources() -> None:
    SOURCE_REGISTRY.register_many(
        [
            SourceDescriptor("conf_curated", f"Flagship Global Conferences & Seminars ({len(OFFICIAL_CONFERENCES)})", "conferences", "curated_portal", "https://www.who.int/news-room/events", fields=("all_fields",), regions=("Global",)),
            SourceDescriptor("conf_reliefweb", "UN / ReliefWeb Global Seminars & Workshops API", "conferences", "official_api", "https://api.reliefweb.int/v1/training", fields=("all_fields",), regions=("Global",)),
            SourceDescriptor("conf_openalex", "OpenAlex Global Academic Conference Series API", "conferences", "official_api", "https://api.openalex.org/sources?filter=type:conference", fields=("all_fields",), regions=("Global",)),
        ]
    )
    for sid, topic in _CONFS_TECH_TOPICS:
        SOURCE_REGISTRY.register(
            SourceDescriptor(sid, f"Confs.tech 2026: {topic.title()}", "conferences", "official_api", f"https://raw.githubusercontent.com/tech-conferences/conference-data/main/conferences/2026/{topic}.json", fields=("engineering_cs", "design_cad_3d", "business_management"), regions=("Global",))
        )
    for sid, label, fields, _ in _CONFERENCE_NEWS_FEEDS:
        SOURCE_REGISTRY.register(
            SourceDescriptor(sid, label, "conferences", "rss_atom", "https://news.google.com/rss/search", fields=tuple(fields), regions=("Global",))
        )


_register_conference_sources()


def discover_conferences(
    *,
    keywords: list[str] | None = None,
    fields: list[str] | None = None,
    event_types: list[str] | None = None,
    format_mode: str = "",
    include_live: bool = True,
) -> tuple[list[ConferenceEvent], list[str]]:
    """Discover worldwide conferences, seminars, workshops & summits across all 10 faculties."""
    raw_kws = [k.strip().lower() for k in (keywords or []) if k.strip()]
    clean_kws = expand_multilingual_query(raw_kws)[:6] if raw_kws else []
    field_set = {f.lower() for f in (fields or []) if f and f.lower() != "all"}
    type_set = {t.lower() for t in (event_types or []) if t and t.lower() != "all"}
    fmt_filter = (format_mode or "").strip().lower()
    if fmt_filter == "all":
        fmt_filter = ""

    all_events: list[ConferenceEvent] = []
    errors: list[str] = []
    today = utc_today_iso()

    for c in OFFICIAL_CONFERENCES:
        all_events.append(
            ConferenceEvent(
                title=c["title"],
                url=c["url"],
                organizer=c["organizer"],
                event_type=c["event_type"],
                format_mode=c["format_mode"],
                city_country=c["city_country"],
                region=c["region"],
                fields=list(c["fields"]),
                start_date=c.get("start_date", ""),
                cfp_deadline=c.get("cfp_deadline", ""),
                funding_or_fee=c["funding_or_fee"],
                summary=c["summary"],
                source_name="Verified Global Event",
                source_tier="curated_portal",
                published_at=c.get("start_date") or today,
                trust_score=95,
            )
        )
    SOURCE_REGISTRY.record_success("conf_curated", len(all_events), 1)

    if include_live:
        live_tasks = [
            ("conf_reliefweb", lambda: SOURCE_REGISTRY.run_source("conf_reliefweb", lambda: _scan_reliefweb_seminars(clean_kws))[0]),
            ("conf_openalex", lambda: SOURCE_REGISTRY.run_source("conf_openalex", lambda: _scan_openalex_conference_venues(clean_kws))[0]),
            ("confs_tech", _scan_confs_tech_feeds),
            ("conf_news", lambda: _scan_conference_news_feeds(clean_kws)),
        ]
        with ThreadPoolExecutor(max_workers=len(live_tasks)) as pool:
            futs = {pool.submit(fn): name for name, fn in live_tasks}
            for fut in as_completed(futs):
                try:
                    all_events.extend(fut.result())
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{futs[fut]}: {exc}")

    deduped: dict[str, ConferenceEvent] = {}
    for ev in all_events:
        if field_set and not (field_set & {f.lower() for f in ev.fields}):
            continue
        if type_set and ev.event_type.lower() not in type_set:
            continue
        if fmt_filter and ev.format_mode.lower() != fmt_filter:
            continue
        if clean_kws:
            hay = f"{ev.title} {ev.organizer} {ev.city_country} {ev.region} {ev.event_type} {ev.funding_or_fee} {ev.summary} {' '.join(ev.fields)}".lower()
            if not any(kw in hay for kw in clean_kws):
                continue
            ev.trust_score = min(100, ev.trust_score + 4)

        fp = ev.fingerprint
        if fp not in deduped or ev.trust_score > deduped[fp].trust_score:
            deduped[fp] = ev

    ranked = sorted(deduped.values(), key=lambda e: (e.trust_score, e.start_date or e.published_at), reverse=True)
    return ranked[:200], errors
