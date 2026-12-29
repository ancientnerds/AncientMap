"""Shared Radar gates. No SQL, model calls, repairs or network access.

Only *reviewed* citations belong in enrichment_data.verified_sources.
The review binds the identity, fields and original news-item ids to a version.
An origin_id identifies the underlying publication (even on another host).
Search results, the number of videos and model outputs never grant this status.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from urllib.parse import urlsplit

from pipeline.normalizers.dates import LABEL_IN_SCOPE, label_scope
from pipeline.utils.country_lookup import NAME_TO_ISO, lookup_country, normalize_country
from pipeline.utils.geo import haversine_distance, is_valid_coordinates
from pipeline.utils.text import clean_llm_name, normalize_name

_COUNTRY_CODES = frozenset(NAME_TO_ISO.values())
_FIELDS = (
    "name",
    "corrected_name",
    "wikidata_id",
    "country",
    "lat",
    "lon",
    "period_start",
    "period_end",
    "period_name",
    "site_type",
    "description",
    "source_url",
    "wikipedia_url",
    "thumbnail_url",
)


def _mapping(value) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _string(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def site_name(value) -> str | None:
    """Discard whole placeholders, preserving real names such as Castell de Nulles."""
    name = clean_llm_name(_string(value))
    if not name or name.strip().casefold() in {
        "not specified",
        "not available",
        "not known",
        "no name",
        "unnamed",
        "n.a.",
        "unknown site",
        "unknown location",
        "nan",
        "—",
        "–",
        "?",
        "(null)",
        "[null]",
    }:
        return None
    return clean_llm_name(name.strip())


def valid_pair(lat, lon) -> bool:
    return (
        type(lat) in (float, int) and type(lon) in (float, int) and is_valid_coordinates(lat, lon)
    )


def within_10km(lat, lon, other_lat, other_lon) -> bool:
    if not valid_pair(lat, lon) or not valid_pair(other_lat, other_lon):
        return False
    if abs(lat - other_lat) > 1:
        return False
    return haversine_distance(lat, lon, other_lat, other_lon) <= 10


def _location(lat, lon, country) -> bool | None:
    """False = demonstrable mismatch, None = insufficient evidence."""
    if lat is None or lon is None:
        return None
    if not valid_pair(lat, lon):
        return False
    wanted = normalize_country(_string(country))
    if wanted not in _COUNTRY_CODES:
        return None
    try:
        actual = normalize_country(lookup_country(lat, lon))
    except (OSError, ValueError, ImportError, RuntimeError, KeyError, TypeError):
        # A missing GeoJSON, an LFS pointer or a broken optional GIS backend.
        return None
    return wanted == actual if actual in _COUNTRY_CODES else None


def location_conflict(lat, lon, country) -> bool:
    return _location(lat, lon, country) is False


def location_verified(lat, lon, country) -> bool:
    return _location(lat, lon, country) is True


def duplicate_groups(items: Iterable[Mapping]) -> list[set[str]]:
    """Group by raw, corrected or alternate name and QID, independent of order."""
    groups = defaultdict(set)
    for row in items:
        if row.get("id") is None:
            continue
        key = str(row["id"])
        aliases = row.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        for name in (
            row.get("name"),
            row.get("corrected_name"),
            row.get("display_name"),
            row.get("resolved_label"),
            *aliases,
        ):
            normalized = normalize_name(site_name(name) or "").replace(" ", "")
            if normalized:
                groups[("name", normalized)].add(key)
        for field in ("wikidata_id", "wikidata_qid"):
            qid = _string(row.get(field)).upper()
            if re.fullmatch(r"Q[1-9]\d*", qid):
                groups[("qid", qid)].add(key)

    # A name may join two cases and a QID connect one of them to a third.
    # Link each group as a star to avoid allocating all pairs of a common name.
    links = defaultdict(set)
    for group in groups.values():
        if len(group) < 2:
            continue
        first = next(iter(group))
        links[first].update(group)
        for member in group:
            links[member].add(first)
    result = []
    for key in sorted(links):
        if key not in links:
            continue
        group, pending = set(), {key}
        while pending:
            current = pending.pop()
            group.add(current)
            pending.update(links.pop(current) - group)
        result.append(group)
    return result


def duplicate_ids(items: Iterable[Mapping]) -> set[str]:
    return {key for group in duplicate_groups(items) for key in group}


def news_item_ids(data: Mapping) -> list[int]:
    ids = data.get("news_item_ids")
    if not isinstance(ids, list) or not all(type(i) is int and i > 0 for i in ids):
        return []
    return sorted(set(ids))


def review_fingerprint(item: Mapping) -> str:
    """For trusted source review only. Never copy a decision to a changed case."""
    data = _mapping(item.get("enrichment_data"))
    snapshot = {k: item.get(k) for k in _FIELDS}
    snapshot.update(
        id=str(item.get("id")),
        news_item_ids=news_item_ids(data),
        facts_hash=item.get("last_facts_hash"),
        field_sources=data.get("field_sources"),
    )
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def _citation_url(value) -> str:
    try:
        url = urlsplit(_string(value))
        if url.scheme in ("https", "http") and url.hostname and not url.username:
            return url.hostname + url.path.rstrip("/") + "?" + url.query
    except ValueError:
        pass
    return ""


def sources_verified(item: Mapping) -> bool:
    citations = _mapping(item.get("enrichment_data")).get("verified_sources")
    if not isinstance(citations, list) or not citations:
        return False
    version = review_fingerprint(item)
    origins, urls = set(), set()
    for citation in citations:
        c = _mapping(citation)
        origin = _string(c.get("origin_id")).casefold()
        url = _citation_url(c.get("url"))
        if (
            c.get("verified") is not True
            or c.get("reliable") is not True
            or c.get("review_fingerprint") != version
            or not _string(c.get("verified_by"))
            or not _string(c.get("locator"))
            or not origin
            or not url
        ):
            continue
        if c.get("kind") in ("register", "scholarly"):
            return True
        origins.add(origin)
        urls.add(url)
    return len(origins) >= 2 and len(urls) >= 2


def promotion_floor(threshold: int) -> int:
    """The score a find needs to publish without a founder. A setting can only raise it."""
    return max(100, threshold)


def automatic_eligibility(
    item: Mapping, *, duplicate: bool, threshold: int = 100
) -> tuple[str, ...]:
    """Return blockers. Callers must also check live holds, duplicates and item links."""
    data = _mapping(item.get("enrichment_data"))
    ident = _mapping(data.get("identification"))
    reasons = []
    if (
        item.get("source") != "lyra"
        or item.get("status") != "pending"
        or item.get("enrichment_status") != "enriched"
        or item.get("promoted_site_id")
        or item.get("reviewed_at")
    ):
        reasons.append("status")
    if (item.get("score") or 0) < promotion_floor(threshold):
        reasons.append("score")
    if (
        not all(_string(item.get(k)) for k in ("name", "country", "site_type", "period_name"))
        or type(item.get("period_start")) is not int
        or not _citation_url(item.get("wikipedia_url"))
        or not _citation_url(item.get("thumbnail_url"))
        or len(_string(item.get("description"))) < 50
        or not re.fullmatch(r"Q[1-9]\d*", _string(item.get("wikidata_id")))
    ):
        reasons.append("incomplete")
    if ident.get("confidence") != "high" or ident.get("is_site") is not True:
        reasons.append("identification")
    if (
        not site_name(item.get("name"))
        or (item.get("corrected_name") and not site_name(item.get("corrected_name")))
        or not item.get("id")
        or not news_item_ids(data)
        or data.get("identity_conflict")
        or data.get("rejected_match")
        or data.get("ambiguous")
        or item.get("speculative_tag")
        or data.get("speculative_tag")
    ):
        reasons.append("identity")
    if duplicate or data.get("duplicate_suspected"):
        reasons.append("duplicate")
    location = _location(item.get("lat"), item.get("lon"), item.get("country"))
    if location is False or item.get("location_hold") or data.get("location_conflict"):
        reasons.append("location_conflict")
    elif location is None:
        reasons.append("location_unknown")
    if (
        location is True
        and type(item.get("period_start")) is int
        and label_scope(dict(item), (item.get("wikidata_id"),)) != LABEL_IN_SCOPE
    ):
        reasons.append("scope")
    if not sources_verified(item):
        reasons.append("sources")
    return tuple(reasons)
