"""Enriched Professor & Research Lab discovery powered by OpenAlex API (ROR, OA, Co-Authors & All Faculties)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.parse

from uni_bot.config import COUNTRY_CODE_NAMES
from uni_bot.models import ProfessorLead
from uni_bot.sources import SOURCE_REGISTRY, SourceDescriptor, fetch_cached_json
from uni_bot.taxonomy import classify_faculties

SOURCE_REGISTRY.register(
    SourceDescriptor(
        "prof_openalex",
        "OpenAlex Scholarly Graph API (Professors & Labs)",
        "professors",
        "official_api",
        "https://api.openalex.org/works",
        fields=("all_fields",),
        regions=("Global",),
    )
)


def _infer_field_tag(topic: str, inst_name: str, concepts_text: str) -> str:
    combined = f"{topic} {inst_name} {concepts_text}".lower()
    is_med = any(
        k in combined
        for k in ("medicine", "medical", "clinical", "hospital", "cancer", "oncology", "cardiology", "neuro", "genomics", "biomedical", "surgery", "health", "pharma")
    )
    is_eng = any(
        k in combined
        for k in ("engineering", "robotics", "machine learning", "artificial intelligence", "computer", "electrical", "mechanical", "autonomous", "energy", "cyber", "signal")
    )
    if is_med and is_eng:
        return "biomedical"
    if is_med:
        return "medical"
    if is_eng:
        return "engineering"
    faculties = classify_faculties(combined)
    return faculties[0] if faculties else "research"


def _build_faculty_search_url(prof_name: str, institution: str) -> str:
    q = urllib.parse.quote_plus(f'"{prof_name}" "{institution}" email faculty lab')
    return f"https://www.google.com/search?q={q}"


def _fetch_author_stats(author_id: str) -> dict:
    short_id = author_id.rstrip("/").split("/")[-1]
    url = (
        f"https://api.openalex.org/authors/{short_id}"
        "?select=id,display_name,orcid,works_count,cited_by_count,summary_stats,last_known_institutions"
    )
    try:
        return fetch_cached_json(url, timeout=12)
    except Exception:
        return {}


def find_matching_professors(
    topics: list[str],
    *,
    countries_iso2: list[str] | None = None,
    max_per_topic: int = 8,
    min_year: int = 2024,
) -> tuple[list[ProfessorLead], list[str]]:
    """Query OpenAlex for active PIs/Professors across ALL disciplines with ROR, OA & co-author clusters."""
    errors: list[str] = []
    profs_by_id: dict[str, ProfessorLead] = {}

    country_filter = ""
    if countries_iso2:
        clean_codes = [c.strip().upper() for c in countries_iso2 if len(c.strip()) == 2]
        if clean_codes:
            country_filter = f",authorships.institutions.country_code:{'|'.join(clean_codes)}"

    for topic in topics:
        topic = topic.strip()
        if not topic:
            continue
        params = urllib.parse.urlencode(
            {
                "search": topic,
                "filter": f"publication_year:{min_year}-2026,type:article{country_filter}",
                "sort": "cited_by_count:desc",
                "per-page": 25,
                "select": "id,title,publication_year,doi,cited_by_count,open_access,primary_location,authorships,primary_topic",
            }
        )
        url = f"https://api.openalex.org/works?{params}"
        try:
            data = fetch_cached_json(url, timeout=16)
            SOURCE_REGISTRY.record_success("prof_openalex", len(data.get("results") or []), 200)
        except Exception as exc:  # noqa: BLE001
            SOURCE_REGISTRY.record_failure("prof_openalex", str(exc))
            errors.append(f"OpenAlex ({topic}): {exc}")
            continue

        added_for_topic = 0
        for work in data.get("results") or []:
            if added_for_topic >= max_per_topic:
                break
            paper_title = (work.get("title") or "").strip()
            pub_year = int(work.get("publication_year") or 0)
            if not paper_title:
                continue

            primary_loc = work.get("primary_location") or {}
            source_obj = primary_loc.get("source") or {}
            venue = (source_obj.get("display_name") or "").strip()
            doi_url = (work.get("doi") or primary_loc.get("landing_page_url") or "").strip()
            paper_cites = int(work.get("cited_by_count") or 0)
            is_oa = bool((work.get("open_access") or {}).get("is_oa"))
            topic_meta = (work.get("primary_topic") or {}).get("display_name") or ""

            authorships = work.get("authorships") or []
            if not authorships:
                continue

            pi_entry = next((a for a in authorships if a.get("is_corresponding")), None)
            if pi_entry is None:
                pi_entry = authorships[-1]

            author = pi_entry.get("author") or {}
            author_id = (author.get("id") or "").strip()
            author_name = (author.get("display_name") or "").strip()
            orcid = (author.get("orcid") or "").strip()
            if not author_id or not author_name:
                continue

            institutions = pi_entry.get("institutions") or []
            inst = next(
                (i for i in institutions if (i.get("type") or "") in ("education", "healthcare", "nonprofit")),
                None,
            )
            if not inst:
                continue

            inst_name = (inst.get("display_name") or "").strip()
            ror_id = (inst.get("ror") or "").strip()
            cc = (inst.get("country_code") or "").upper()
            if countries_iso2 and cc and cc not in {c.upper() for c in countries_iso2}:
                continue
            country_name = COUNTRY_CODE_NAMES.get(cc, cc or "International")

            # Extract co-author cluster (lab collaborators excluding the PI)
            coauthors = [
                (a.get("author") or {}).get("display_name", "").strip()
                for a in authorships
                if (a.get("author") or {}).get("id") != author_id
            ]
            coauthors = [c for c in coauthors if c][:5]

            paper_info = {
                "title": paper_title,
                "year": pub_year,
                "venue": venue or "Peer-Reviewed Journal",
                "doi_url": doi_url,
                "cited_by": paper_cites,
                "is_oa": is_oa,
            }

            if author_id in profs_by_id:
                existing = profs_by_id[author_id]
                if not any(p["title"] == paper_title for p in existing.recent_papers):
                    existing.recent_papers.append(paper_info)
                if is_oa:
                    existing.open_access_count += 1
                for ca in coauthors:
                    if ca not in existing.coauthor_cluster and len(existing.coauthor_cluster) < 6:
                        existing.coauthor_cluster.append(ca)
                continue

            field_tag = _infer_field_tag(topic, inst_name, topic_meta)
            lead = ProfessorLead(
                openalex_id=author_id,
                name=author_name,
                institution=inst_name,
                country_code=cc,
                country_name=country_name,
                field_tag=field_tag,
                matched_topic=topic,
                orcid=orcid,
                ror_id=ror_id,
                open_access_count=1 if is_oa else 0,
                coauthor_cluster=coauthors,
                faculty_search_url=_build_faculty_search_url(author_name, inst_name),
                recent_papers=[paper_info],
                relevance_score=min(98, 70 + min(20, paper_cites // 5) + (6 if pub_year >= 2025 else 2)),
            )
            profs_by_id[author_id] = lead
            added_for_topic += 1

    leads = list(profs_by_id.values())

    if leads:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = {pool.submit(_fetch_author_stats, p.openalex_id): p for p in leads}
            for fut in as_completed(futs):
                prof = futs[fut]
                stats = fut.result() or {}
                if stats:
                    prof.works_count = int(stats.get("works_count") or 0)
                    prof.cited_by_count = int(stats.get("cited_by_count") or 0)
                    prof.h_index = int((stats.get("summary_stats") or {}).get("h_index") or 0)
                    if not prof.orcid and stats.get("orcid"):
                        prof.orcid = stats["orcid"]
                    if not prof.ror_id:
                        lki = stats.get("last_known_institutions") or []
                        if lki and isinstance(lki[0], dict):
                            prof.ror_id = (lki[0].get("ror") or "").strip()
                    if prof.h_index >= 15:
                        prof.relevance_score = min(100, prof.relevance_score + 6)

    leads.sort(key=lambda p: (p.relevance_score, p.h_index, p.cited_by_count), reverse=True)
    return leads, errors
