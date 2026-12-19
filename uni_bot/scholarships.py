"""Worldwide All-Faculty Scholarship Discovery + Live Deadline Feed + Scam Filter."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import urllib.parse
import xml.etree.ElementTree as ET

from uni_bot.config import (
    OFFICIAL_SCHOLARSHIPS,
    SCAM_SCHOLARSHIP_PATTERNS,
    SCHOLARSHIP_LIVE_QUERIES,
)
from uni_bot.http_client import check_url_live, normalize_date_iso, strip_html
from uni_bot.models import Scholarship
from uni_bot.sources import SOURCE_REGISTRY, SourceDescriptor, fetch_cached_raw
from uni_bot.taxonomy import (
    classify_faculties,
    normalize_degree_levels,
    normalize_funding_type,
    parse_deadline_iso,
)

_SCAM_RES = [re.compile(p, re.IGNORECASE) for p in SCAM_SCHOLARSHIP_PATTERNS]


def _register_scholarship_sources() -> None:
    SOURCE_REGISTRY.register(
        SourceDescriptor(
            "sch_official_catalog",
            f"Verified Official Scholarships Catalog ({len(OFFICIAL_SCHOLARSHIPS)} Programs)",
            "scholarships",
            "curated_portal",
            "https://www.daad.de/",
            fields=("all_fields",),
            regions=("Global",),
        )
    )
    for idx, (region, fields, _) in enumerate(SCHOLARSHIP_LIVE_QUERIES, 1):
        SOURCE_REGISTRY.register(
            SourceDescriptor(
                f"sch_news_{idx}",
                f"Live Scholarship Calls RSS ({region} #{idx})",
                "scholarships",
                "rss_atom",
                "https://news.google.com/rss/search",
                fields=tuple(fields),
                regions=(region,),
            )
        )


_register_scholarship_sources()


def _is_scam(text: str) -> bool:
    return any(rx.search(text or "") for rx in _SCAM_RES)


def _enrich_fields_with_legacy(canonical: list[str], raw_fields: list[str]) -> list[str]:
    """Keep canonical faculty codes AND legacy tags (`engineering`, `medical`) so existing filters work seamlessly."""
    out = list(dict.fromkeys(canonical + [f.lower() for f in raw_fields]))
    if "engineering_cs" in out and "engineering" not in out:
        out.append("engineering")
    if "medicine_health" in out and "medical" not in out:
        out.append("medical")
    return out


def _fetch_live_scholarship_news() -> tuple[list[Scholarship], list[str]]:
    found: list[Scholarship] = []
    errors: list[str] = []
    seen: set[str] = set()

    def _run_one(idx: int, region: str, default_fields: list[str], query: str) -> tuple[list[Scholarship], str]:
        sid = f"sch_news_{idx}"

        def _fetch() -> list[Scholarship]:
            params = urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
            url = f"https://news.google.com/rss/search?{params}"
            status, _, body = fetch_cached_raw(url, timeout=10)
            if status >= 400 or not body.strip():
                raise RuntimeError(f"HTTP {status}")
            root = ET.fromstring(body)
            items: list[Scholarship] = []
            for item in root.findall(".//item")[:8]:
                title = strip_html(item.findtext("title") or "")
                link = (item.findtext("link") or "").strip()
                desc = strip_html(item.findtext("description") or "")[:340]
                pub_raw = (item.findtext("pubDate") or "").strip()
                pub = normalize_date_iso(pub_raw)
                if not title or not link:
                    continue
                combined = f"{title} {desc}"
                if _is_scam(combined):
                    continue
                lower = combined.lower()
                if not any(k in lower for k in ("scholarship", "fellowship", "fully funded", "stipend", "grant")):
                    continue
                canonical = classify_faculties(combined, existing=default_fields)
                fields = _enrich_fields_with_legacy(canonical, default_fields)
                degrees = normalize_degree_levels(combined)
                funding_level = normalize_funding_type(combined)
                funding = "Fully Funded" if funding_level == "fully_funded" else "Scholarship / Grant"
                items.append(
                    Scholarship(
                        title=title,
                        url=link,
                        provider="Live Scholarship Announcement",
                        country=region,
                        region=region,
                        fields=fields,
                        degrees=degrees,
                        funding_type=funding,
                        funding_level=funding_level,
                        stipend_or_coverage="Check announcement for stipend & tuition coverage",
                        deadline_info=f"Announced: {pub}" if pub else "Recent call — check deadline",
                        deadline_at=parse_deadline_iso(combined),
                        eligibility="Check official link for country & degree criteria",
                        citizenship_notes="See announcement",
                        verification_status="live_announcement",
                        source_tier="rss_atom",
                        summary=desc or title,
                        source_name="Live Scholarship Feed",
                        published_at=pub,
                        trust_score=74,
                    )
                )
            return items

        return SOURCE_REGISTRY.run_source(sid, _fetch)

    with ThreadPoolExecutor(max_workers=len(SCHOLARSHIP_LIVE_QUERIES)) as pool:
        futs = {
            pool.submit(_run_one, idx, r, f, q): r
            for idx, (r, f, q) in enumerate(SCHOLARSHIP_LIVE_QUERIES, 1)
        }
        for fut in as_completed(futs):
            region = futs[fut]
            try:
                items, err = fut.result()
                if err:
                    errors.append(err)
                for sch in items:
                    key = sch.title.lower()
                    if key not in seen:
                        seen.add(key)
                        found.append(sch)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Live feed ({region}): {exc}")

    return found, errors


def discover_scholarships(
    *,
    fields: list[str] | None = None,
    degrees: list[str] | None = None,
    regions: list[str] | None = None,
    funding_levels: list[str] | None = None,
    check_live: bool = True,
    include_live_news: bool = True,
) -> tuple[list[Scholarship], list[str]]:
    """Return verified official worldwide all-faculty scholarships + fresh live calls."""
    raw_fields = [f.lower() for f in (fields or []) if f and f.lower() != "all"]
    field_set = set(raw_fields)
    # Also bridge canonical <-> legacy tags in the requested filter
    if "engineering" in field_set:
        field_set.add("engineering_cs")
    if "engineering_cs" in field_set:
        field_set.add("engineering")
    if "medical" in field_set:
        field_set.add("medicine_health")
    if "medicine_health" in field_set:
        field_set.add("medical")

    degree_set = {d.lower() for d in (degrees or []) if d and d.lower() != "all"}
    if "medical_fellowship" in degree_set:
        degree_set.add("fellowship")
    if "fellowship" in degree_set:
        degree_set.add("medical_fellowship")

    region_set = {r.lower() for r in (regions or []) if r and r.lower() != "all"}
    funding_set = {fl.lower() for fl in (funding_levels or []) if fl and fl.lower() != "all"}

    results: list[Scholarship] = []
    errors: list[str] = []

    for entry in OFFICIAL_SCHOLARSHIPS:
        canonical = classify_faculties(f"{entry['title']} {entry['summary']}", existing=entry["fields"])
        merged_fields = _enrich_fields_with_legacy(canonical, entry["fields"])
        merged_degrees = list(dict.fromkeys(list(entry["degrees"]) + normalize_degree_levels(entry["degrees"])))
        f_level = normalize_funding_type(f"{entry['funding_type']} {entry['stipend_or_coverage']}")
        sch = Scholarship(
            title=entry["title"],
            url=entry["url"],
            provider=entry["provider"],
            country=entry["country"],
            region=entry["region"],
            fields=merged_fields,
            degrees=merged_degrees,
            funding_type=entry["funding_type"],
            funding_level=f_level,
            stipend_or_coverage=entry["stipend_or_coverage"],
            deadline_info=entry["deadline_info"],
            deadline_at=parse_deadline_iso(entry["deadline_info"]),
            eligibility=entry["eligibility"],
            citizenship_notes=entry.get("citizenship_notes") or entry["eligibility"][:80],
            verification_status="verified_portal",
            source_tier="curated_portal",
            summary=entry["summary"],
            source_name="Verified Official Program",
            trust_score=96,
        )
        results.append(sch)
    SOURCE_REGISTRY.record_success("sch_official_catalog", len(results), 1)

    if check_live and results:
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = {pool.submit(check_url_live, s.url): s for s in results}
            for fut in as_completed(futs):
                sch = futs[fut]
                try:
                    is_live, code = fut.result()
                    sch.is_live = is_live
                    sch.http_status = code
                    if is_live:
                        sch.trust_score = 98
                        sch.verification_status = "live_verified"
                    elif code and code >= 404:
                        sch.verification_status = "check_portal"
                except Exception:
                    sch.is_live = None

    if include_live_news:
        live_items, live_errs = _fetch_live_scholarship_news()
        results.extend(live_items)
        errors.extend(live_errs)

    filtered_by_fp: dict[str, Scholarship] = {}
    for s in results:
        if field_set and not (field_set & {f.lower() for f in s.fields}):
            continue
        if degree_set and not (degree_set & {d.lower() for d in s.degrees}):
            continue
        if region_set and s.region.lower() != "global" and s.region.lower() not in region_set:
            continue
        if funding_set and s.funding_level.lower() not in funding_set:
            continue
        fp = s.fingerprint
        prev = filtered_by_fp.get(fp)
        if prev is None or (len(s.fields), s.trust_score) > (len(prev.fields), prev.trust_score):
            filtered_by_fp[fp] = s

    filtered = list(filtered_by_fp.values())
    filtered.sort(key=lambda s: (s.trust_score, s.country), reverse=True)
    return filtered, errors
