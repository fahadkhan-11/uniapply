"""Data models for scholarships, professors, research grants, jobs, tasks, and applicant profile."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib


@dataclass
class Scholarship:
    title: str
    url: str
    provider: str
    country: str
    region: str
    fields: list[str]  # canonical faculties + legacy tags ("engineering", "medical", "law_policy", etc.)
    degrees: list[str]  # ["bachelors", "masters", "phd", "postdoc", "fellowship", "vocational"]
    funding_type: str = "Fully Funded"
    stipend_or_coverage: str = "Tuition + Monthly Stipend + Airfare"
    deadline_info: str = "Check official portal"
    eligibility: str = "International applicants"
    summary: str = ""
    source_name: str = "Official Catalog"
    published_at: str = ""
    trust_score: int = 85
    is_live: bool | None = None
    http_status: int | None = None
    status: str = "saved"  # saved, in_progress, applied
    is_new: bool = True
    # Structured expansion fields (backward-compatible defaults)
    deadline_at: str = ""
    funding_level: str = "fully_funded"
    citizenship_notes: str = "Open globally"
    verification_status: str = "verified_portal"
    source_tier: str = "curated_portal"

    @property
    def fingerprint(self) -> str:
        norm = self.url.strip().lower().rstrip("/")
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "title": self.title,
            "url": self.url,
            "provider": self.provider,
            "country": self.country,
            "region": self.region,
            "fields": self.fields,
            "degrees": self.degrees,
            "funding_type": self.funding_type,
            "funding_level": self.funding_level,
            "stipend_or_coverage": self.stipend_or_coverage,
            "deadline_info": self.deadline_info,
            "deadline_at": self.deadline_at,
            "eligibility": self.eligibility,
            "citizenship_notes": self.citizenship_notes,
            "summary": self.summary,
            "source_name": self.source_name,
            "source_tier": self.source_tier,
            "verification_status": self.verification_status,
            "published_at": self.published_at,
            "trust_score": self.trust_score,
            "is_live": self.is_live,
            "http_status": self.http_status,
            "status": self.status,
            "is_new": self.is_new,
        }


@dataclass
class ResearchGrant:
    title: str
    url: str
    funder: str
    country: str = "Global"
    region: str = "Global"
    fields: list[str] = field(default_factory=lambda: ["engineering_cs", "medicine_health"])
    grant_type: str = "Research Fellowship / Grant"
    amount_info: str = "See official call"
    deadline_at: str = ""
    eligibility: str = "International researchers & PhD/Postdoc applicants"
    summary: str = ""
    source_name: str = "Official Funder"
    source_tier: str = "official_api"
    published_at: str = ""
    trust_score: int = 90
    status: str = "saved"  # saved, in_progress, applied
    is_new: bool = True

    @property
    def fingerprint(self) -> str:
        norm = f"{self.url.strip().lower().rstrip('/')}|{self.title.strip().lower()}"
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "title": self.title,
            "url": self.url,
            "funder": self.funder,
            "country": self.country,
            "region": self.region,
            "fields": self.fields,
            "grant_type": self.grant_type,
            "amount_info": self.amount_info,
            "deadline_at": self.deadline_at,
            "eligibility": self.eligibility,
            "summary": self.summary,
            "source_name": self.source_name,
            "source_tier": self.source_tier,
            "published_at": self.published_at,
            "trust_score": self.trust_score,
            "status": self.status,
            "is_new": self.is_new,
        }


@dataclass
class PaperRef:
    title: str
    year: int
    venue: str = ""
    doi_url: str = ""
    cited_by: int = 0


@dataclass
class ProfessorLead:
    openalex_id: str
    name: str
    institution: str
    country_code: str
    country_name: str
    field_tag: str
    matched_topic: str
    works_count: int = 0
    cited_by_count: int = 0
    h_index: int = 0
    orcid: str = ""
    institution_homepage: str = ""
    faculty_search_url: str = ""
    recent_papers: list[dict] = field(default_factory=list)
    email_subject: str = ""
    email_body: str = ""
    gmail_compose_url: str = ""
    eml_path: str = ""
    relevance_score: int = 0
    status: str = "drafted"  # drafted, emailed, replied
    discovered_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    # Enriched OpenAlex & email grounding metadata
    ror_id: str = ""
    open_access_count: int = 0
    coauthor_cluster: list[str] = field(default_factory=list)
    email_template: str = "phd"
    followup_day7: str = ""
    followup_day14: str = ""
    citation_verified: bool = True

    @property
    def fingerprint(self) -> str:
        key = f"{self.openalex_id}|{self.matched_topic}".lower()
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "openalex_id": self.openalex_id,
            "name": self.name,
            "institution": self.institution,
            "country_code": self.country_code,
            "country_name": self.country_name,
            "field_tag": self.field_tag,
            "matched_topic": self.matched_topic,
            "works_count": self.works_count,
            "cited_by_count": self.cited_by_count,
            "h_index": self.h_index,
            "orcid": self.orcid,
            "ror_id": self.ror_id,
            "open_access_count": self.open_access_count,
            "coauthor_cluster": self.coauthor_cluster,
            "institution_homepage": self.institution_homepage,
            "faculty_search_url": self.faculty_search_url,
            "recent_papers": self.recent_papers,
            "email_subject": self.email_subject,
            "email_body": self.email_body,
            "email_template": self.email_template,
            "followup_day7": self.followup_day7,
            "followup_day14": self.followup_day14,
            "citation_verified": self.citation_verified,
            "gmail_compose_url": self.gmail_compose_url,
            "eml_path": self.eml_path,
            "relevance_score": self.relevance_score,
            "status": self.status,
            "discovered_at": self.discovered_at,
        }


@dataclass
class JobLead:
    title: str
    url: str
    company: str
    source_name: str
    track: str
    location: str = "Remote / Worldwide"
    is_remote: bool = True
    visa_friendly: bool = False
    salary: str = "Not listed"
    summary: str = ""
    published_at: str = ""
    match_score: int = 70
    status: str = "saved"  # saved, in_progress, applied, interview
    is_new: bool = True
    discipline: str = "general_worldwide"
    work_mode: str = "remote"  # remote | hybrid | on_site
    currency: str = ""
    source_tier: str = "aggregator"

    @property
    def fingerprint(self) -> str:
        norm = self.url.strip().lower().rstrip("/")
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "title": self.title,
            "url": self.url,
            "company": self.company,
            "source_name": self.source_name,
            "source_tier": self.source_tier,
            "track": self.track,
            "discipline": self.discipline,
            "location": self.location,
            "is_remote": self.is_remote,
            "work_mode": self.work_mode,
            "visa_friendly": self.visa_friendly,
            "salary": self.salary,
            "currency": self.currency,
            "summary": self.summary,
            "published_at": self.published_at,
            "match_score": self.match_score,
            "status": self.status,
            "is_new": self.is_new,
        }


@dataclass
class TaskLead:
    title: str
    url: str
    platform: str
    category: str
    payout: str = "Per-task / See listing"
    location: str = "Worldwide / Remote"
    summary: str = ""
    published_at: str = ""
    is_verified_platform: bool = False
    match_score: int = 75
    status: str = "saved"  # saved, in_progress, completed, paid
    is_new: bool = True
    discipline: str = "general_worldwide"
    payout_model: str = "per_deliverable"
    trust_note: str = ""
    source_tier: str = "aggregator"

    @property
    def fingerprint(self) -> str:
        norm = self.url.strip().lower().rstrip("/")
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "title": self.title,
            "url": self.url,
            "platform": self.platform,
            "source_tier": self.source_tier,
            "category": self.category,
            "discipline": self.discipline,
            "payout": self.payout,
            "payout_model": self.payout_model,
            "trust_note": self.trust_note,
            "location": self.location,
            "summary": self.summary,
            "published_at": self.published_at,
            "is_verified_platform": self.is_verified_platform,
            "match_score": self.match_score,
            "status": self.status,
            "is_new": self.is_new,
        }


@dataclass
class ConferenceEvent:
    title: str
    url: str
    organizer: str
    event_type: str = "conference"  # conference | seminar | workshop | summit | symposium
    format_mode: str = "hybrid"     # in_person | hybrid | online
    city_country: str = "Global / Check Portal"
    region: str = "Global"
    fields: list[str] = field(default_factory=lambda: ["engineering_cs"])
    start_date: str = ""            # YYYY-MM-DD
    cfp_deadline: str = ""          # YYYY-MM-DD
    funding_or_fee: str = "Student / Travel Grants Available"
    summary: str = ""
    source_name: str = "Official Event Portal"
    source_tier: str = "curated_portal"
    published_at: str = ""
    trust_score: int = 90
    status: str = "saved"  # saved | in_progress | registered | submitted
    is_new: bool = True

    @property
    def fingerprint(self) -> str:
        norm = f"{self.url.strip().lower().rstrip('/')}|{self.title.strip().lower()}"
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict:
        return {
            "fingerprint": self.fingerprint,
            "title": self.title,
            "url": self.url,
            "organizer": self.organizer,
            "event_type": self.event_type,
            "format_mode": self.format_mode,
            "city_country": self.city_country,
            "region": self.region,
            "fields": self.fields,
            "start_date": self.start_date,
            "cfp_deadline": self.cfp_deadline,
            "funding_or_fee": self.funding_or_fee,
            "summary": self.summary,
            "source_name": self.source_name,
            "source_tier": self.source_tier,
            "published_at": self.published_at,
            "trust_score": self.trust_score,
            "status": self.status,
            "is_new": self.is_new,
        }
