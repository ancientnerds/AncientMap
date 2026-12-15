"""
Public API v1 — Curated endpoints for external developers.

Mounted as a sub-application at /api/v1 with its own OpenAPI docs:
  - /api/v1/docs   — Swagger UI
  - /api/v1/redoc  — ReDoc

Rate limits per IP: 10 requests/minute for standard endpoints; 60/minute
for the Knowledge-Graph read endpoints (/graph, /knowledge/activity,
/knowledge/claims), which the Knowledge page polls more frequently.
"""

import logging
import uuid
from datetime import UTC
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.build_info import BUILD_HASH
from api.cache import cache_get, cache_set
from api.schemas.public_v1 import (
    ActivityItem,
    ActivityResponse,
    ArticleDetail,
    ArticleListResponse,
    ArticleSummary,
    ArticleVideoRef,
    CardPublic,
    CardsResponse,
    ChannelPublic,
    ClaimItem,
    ClaimsResponse,
    EmpireListOut,
    EmpireOut,
    FacetSource,
    FacetsResponse,
    GraphEdge,
    GraphNode,
    GraphResponse,
    NewsFeedPublicResponse,
    NewsItemPublic,
    NewsSiteRef,
    NewsVideoPublic,
    RadarItemOut,
    RadarResponse,
    ResearchPaperDetail,
    ResearchPaperListResponse,
    ResearchPaperSummary,
    SiteDetailResponse,
    SiteImageOut,
    SiteResult,
    SiteSearchResponse,
    SourceDetailResponse,
    SourcePublic,
    SourcesResponse,
    StatsResponse,
    StatusResponse,
)
from api.services.description_provenance import description_disclosure
from api.services.lyra_tools import _escape_ilike
from api.services.rate_limiter import RateLimiter, get_client_ip
from pipeline.database import get_db
from pipeline.lyra.quality_gate import CLAIM_CHECKED_BADGE
from pipeline.research_html_renderer import PAPER_EXTRAS_COLUMNS, PaperExtras, paper_extras
from pipeline.utils.public_sites import RETIRED, is_retired, not_retired
from pipeline.utils.slugs import BASE_URL

logger = logging.getLogger(__name__)

_limiter = RateLimiter(max_requests=10, window_seconds=60, namespace="public_v1")

RATE_LIMIT = 10

# Knowledge-graph read endpoints (/graph, /knowledge/activity, /knowledge/claims)
# are polled by the Knowledge page (60s activity poll, a claims fetch per focus
# click) — the general 10/min public-API budget would throttle normal browsing.
# Dedicated namespace so this budget can never borrow from (or starve) the rest
# of the public API's 10/min limiter.
_knowledge_limiter = RateLimiter(
    max_requests=60, window_seconds=60, namespace="public_v1_knowledge"
)

KNOWLEDGE_RATE_LIMIT = 60

# Research papers are open access: reuse freely, attribution is the only
# requirement. Served as machine-readable fields on every paper response.
RESEARCH_LICENSE = "CC BY 4.0"
RESEARCH_ATTRIBUTION = "Ancient Nerds — https://ancientnerds.com"

# The five public papers that are research briefings commissioned for a novel
# ("For a cosmological novel I need a two-sided briefing ..."). SEO audit
# 2026-10-08 E1b, confirmed by owner decision D90 (2026-11-05): they stay served
# and listed in the library, but their pages are noindex and they leave
# sitemap-research.xml. Request ids, because a slug is the paper's address and
# the commission text is the one place the purpose is written down.
NOVEL_BRIEFING_IDS = frozenset(
    {
        "6c639144-47b7-4c71-b9e3-912d00733306",  # sky-figures-in-rock-art-message-or-projection
        "ad9fe380-706a-4d71-98b6-76e65a1c1447",  # the-witness-only-channel-and-what-physics-allows
        "b5bd37ec-b025-4b1c-927f-03fbae6f19b2",  # quartz-granite-and-the-hard-ceiling-on-tuned-stone
        "0a1ace5c-876b-437e-b8d1-1c122ba2cd00",  # the-watched-pot-and-the-willing-mind
        "831af2e1-ae58-48af-bcc4-c5b0bb198ff2",  # the-loosened-mind-and-what-it-reports
    }
)

# Shared row→dict mapping for research papers, used by the public JSON API
# and the SEO HTML pages (api/routes/research_html.py).
PAPER_SUMMARY_COLUMNS = """
    r.id::text AS id, r.slug, r.question, r.published_by, r.published_at, r.sites_found,
    r.result_json::jsonb->>'title' AS title,
    r.result_json::jsonb->>'card_description' AS card_description,
    r.result_json::jsonb->'quality_score'->>'badge' AS badge,
    r.result_json::jsonb->'quality_score'->'meta'->>'word_count' AS word_count,
    r.result_json::jsonb->'hero_image'->>'src' AS hero_src
"""


def paper_summary_kwargs(row) -> dict:
    """Shared row→schema mapping for research list and detail responses."""
    hero_url = None
    if row.hero_src:
        hero_url = (
            f"https://ancientnerds.com{row.hero_src}"
            if row.hero_src.startswith("/")
            else row.hero_src
        )
    attribution = (
        f"{row.published_by}, {RESEARCH_ATTRIBUTION}" if row.published_by else RESEARCH_ATTRIBUTION
    )
    return {
        "id": row.id,
        "slug": row.slug,
        "title": row.title or row.question,
        "summary": row.card_description or None,
        "author": row.published_by,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "sources_analyzed": row.sites_found or 0,
        "word_count": int(row.word_count) if row.word_count else None,
        # D86: only the studio's claim-check badge is published, never the M3 score or tier.
        "quality_badge": row.badge if row.badge == CLAIM_CHECKED_BADGE else None,
        "hero_image_url": hero_url,
        "license": RESEARCH_LICENSE,
        "attribution": attribution,
    }


def paper_detail_extras(extras: PaperExtras, slug: str) -> dict:
    """The optional parts of a Claude-written paper for GET /research/{slug}.

    Studio spec 2026-09-26 §2.7/§3.7. An older paper gets empty lists and no
    writer. A writer record also names both AI systems in ai_system (Art. 50(2)
    machine-readable marking); without one the schema default stays.
    """
    page = f"{BASE_URL}/research/{quote(slug)}"
    fields: dict = {
        "evidence": [
            {"id": e["id"], "claim": e["claim"], "url": f"{page}#{e['id']}"}
            for e in extras.evidence
        ],
        "videos": [
            {
                "youtube_id": v["youtube_id"],
                "title": v["title"],
                "published_at": v["published_at"],
                "url": f"https://www.youtube.com/watch?v={v['youtube_id']}",
                "evidence_timestamps": v["evidence_timestamps"],
                "poster": v["poster"],
            }
            for v in extras.videos
        ],
        "corrections": [
            {"date": c["date"], "text": c["text"], "evidence_id": c["evidence_id"]}
            for c in extras.corrections
        ],
        "writer": extras.writer,
    }
    if extras.writer is not None:
        w = extras.writer
        fields["ai_system"] = f"theo-research ({w['research_model']}) + {w['model']} ({w['tool']})"
    return fields


# E4 scope (migration 0020): the public API serves no retired site. Spelled once.
_SHOWN = not_retired()
_US_SHOWN = not_retired("us")
_US_RETIRED = is_retired("us")

# A knowledge-graph node the public graph shows (alias n): not the site node of a retired
# site. The node leaves with its edges (edges need both ends selected); the Knowledge page
# offers "Show on globe" for every node with a site_id, and that site answers 410. A
# nested-loop anti-join on the primary key: 40-60 ms (warm) over the 17,922 nodes of
# 2026-09-23, measured read-only with the same plan shape before the scope column existed.
_SHOWN_GRAPH_NODE = (
    "NOT EXISTS (SELECT 1 FROM unified_sites us_site "
    "WHERE us_site.id = n.site_id AND " + is_retired("us_site") + ")"
)


def _make_rate_limit_dependency(limiter: RateLimiter, limit: int):
    """Build a FastAPI dependency that enforces `limiter`'s budget and sets
    the standard X-RateLimit-* headers. Shared by the general public-API
    limiter and the knowledge-graph read endpoints' limiter — same logic,
    different namespace/budget, so the body is never copy-pasted."""

    def dependency(request: Request, response: Response):
        ip = get_client_ip(request)
        allowed, remaining, reset_seconds = limiter.check_with_info(ip)

        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(reset_seconds)

        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded. Max {limit} requests per minute.",
                headers={
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(reset_seconds),
                    "Retry-After": str(reset_seconds),
                },
            )

    return dependency


rate_limit_dependency = _make_rate_limit_dependency(_limiter, RATE_LIMIT)
knowledge_rate_limit_dependency = _make_rate_limit_dependency(
    _knowledge_limiter, KNOWLEDGE_RATE_LIMIT
)


# Default source colors (same as internal sources router)
_SOURCE_COLORS = {
    "ancient_nerds": "#FFD700",
    "lyra": "#8b5cf6",
    "ancient_nerds_community": "#22c55e",
    "pleiades": "#e74c3c",
    "dare": "#6c5ce7",
    "topostext": "#00bcd4",
    "unesco": "#ffd700",
    "wikidata": "#9966ff",
    "osm_historic": "#ff9800",
    "historic_england": "#c0392b",
    "ireland_nms": "#ff6699",
    "arachne": "#8e44ad",
    "rock_art": "#e67e22",
    "inscriptions_edh": "#5dade2",
    "coins_nomisma": "#d4af37",
    "shipwrecks_oxrep": "#0066ff",
    "volcanic_holvol": "#ff0000",
    "eamena": "#d35400",
    "open_context": "#2980b9",
    "default": "#ff00ff",
}


# ---------------------------------------------------------------------------
# Seshat polities (loaded once, served from memory)
# ---------------------------------------------------------------------------


def _load_polities() -> dict[str, dict]:
    """Load Seshat polities JSON and return {polity_id: polity_data} dict."""
    from pathlib import Path

    candidates = [
        Path("ancient-nerds-map/src/data/seshat/polities.json"),
        Path("/app/ancient-nerds-map/src/data/seshat/polities.json"),
    ]
    for path in candidates:
        if path.exists():
            import json

            data = json.loads(path.read_text(encoding="utf-8"))
            polities = data.get("polities", {})
            logger.info(f"Public API: loaded {len(polities)} Seshat polities from {path}")
            return polities
    logger.warning("Public API: polities.json not found — empire endpoints will return empty")
    return {}


_POLITIES: dict[str, dict] = _load_polities()


def _activity_items(rows) -> list[dict]:
    """Shape thinking_log rows into activity-feed items (spec §7). Pure —
    no DB access — kept as a standalone function so it's testable without
    a live Postgres connection."""
    return [
        {
            # thinking_log.created_at is naive UTC (NOW() on a tz-less
            # column, server runs Etc/UTC) — make the offset explicit for
            # the Knowledge page.
            "created_at": r.created_at.replace(tzinfo=UTC).isoformat(),
            "kind": r.kind,
            "summary": r.summary,
            "details": r.details,
        }
        for r in rows
    ]


def _claim_items(rows) -> list[dict]:
    """Shape knowledge_claims rows for the Focus-Card (spec §7). Pure."""
    return [
        {
            "text": r.text,
            "status": r.status,
            "confidence": r.confidence,
            "external_source_count": r.external_source_count,
            "paper_ids": r.paper_ids,
        }
        for r in rows
    ]


def create_public_api() -> FastAPI:
    """Create the public API v1 sub-application with its own OpenAPI docs."""

    public_app = FastAPI(
        title="Ancient Nerds Map — Public API",
        # "750K+" stood here until 2026-10-20, from before the database grew to 1.76 million
        # records (llms.txt); info.license and info.contact were empty (SEO evaluation
        # 2026-10-19, roadmap S7). The licence follows terms.html: no single licence covers
        # the aggregate, so the API points to the terms, as the homepage Dataset schema does.
        description=(
            "Access more than 1.7 million archaeological site records worldwide, about "
            "4,900 of them curated by hand.\n\n"
            "Standard endpoints are rate-limited to **10 requests per minute** per IP "
            "address. The Knowledge-Graph read endpoints (`/graph`, "
            "`/knowledge/activity`, `/knowledge/claims`) get a higher **60 requests "
            "per minute** budget, matched to how often the Knowledge page polls "
            "them.\n\n"
            "Data is sourced from Pleiades, DARE, UNESCO, OpenStreetMap, Wikidata, "
            "and other open archaeological databases.\n\n"
            "Deep-research papers (`/research`) are open access under "
            f"**{RESEARCH_LICENSE}** — attribution to Ancient Nerds is the only "
            "requirement.\n\n"
            "All news, article, and research content on this API is AI-generated "
            "and carries machine-readable `ai_generated` / `ai_system` fields "
            "(Art. 50 EU AI Act).\n\n"
            "Licensing: original Ancient Nerds content (curated site records, stories, "
            "journals, research papers) is CC BY 4.0; records from third-party databases keep "
            "their source licences."
        ),
        contact={
            "name": "Ancient Nerds",
            "url": "https://ancientnerds.com/api.html",
            # The imprint's address (imprint.html, privacy.html): the one contact the site
            # publishes as reachable. contact@ancientnerds.com had no verified alias behind
            # the ImprovMX forwarding (review 2026-10-20).
            "email": "ancient.nerds@protonmail.com",
        },
        license_info={
            "name": "CC BY 4.0 for Ancient Nerds content; source licences for third-party records",
            "url": "https://ancientnerds.com/terms.html",
        },
        version="1.2.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS: allow all origins, GET-only for public read access
    public_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    public_app.add_middleware(GZipMiddleware, minimum_size=500)

    @public_app.exception_handler(Exception)
    async def public_error_handler(request: Request, exc: Exception):
        logger.error(f"Public API error on {request.url.path}: {exc}")
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    # =========================================================================
    # 0. GET /status — Health & version info
    # =========================================================================

    @public_app.get(
        "/status",
        summary="Check API status",
        description=(
            "Returns API version, build commit, and database health.\n\n"
            "`total_sites > 0` indicates the database is healthy and serving data."
        ),
        response_model=StatusResponse,
        tags=["Status"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_status(db: Session = Depends(get_db)):
        cache_key = "pubv1:status"
        cached = cache_get(cache_key)
        if cached:
            return cached

        total = db.execute(text("SELECT COUNT(*) FROM unified_sites WHERE " + _SHOWN)).scalar_one()
        source_count = db.execute(
            text("SELECT COUNT(*) FROM source_meta WHERE enabled = true")
        ).scalar_one()

        response = StatusResponse(
            status="ok",
            version="1.2.0",
            commit=BUILD_HASH,
            total_sites=total,
            source_count=source_count,
        )
        cache_set(cache_key, response.model_dump(), ttl=60)
        return response

    # =========================================================================
    # 1. GET /sites.geojson — GeoJSON FeatureCollection
    # =========================================================================

    @public_app.get(
        "/sites.geojson",
        summary="Get sites as GeoJSON",
        description=(
            "Returns archaeological sites as a GeoJSON FeatureCollection (RFC 7946).\n\n"
            "Supports filtering by source, country, period, type, and bounding box.\n\n"
            "**Tip:** Use `/facets` to discover valid values for the `source`, `country`, and `type` filters."
        ),
        tags=["Sites"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_sites_geojson(
        response: Response,
        db: Session = Depends(get_db),
        source: list[str] | None = Query(
            None,
            description="Filter by source IDs (e.g. ancient_nerds, pleiades, dare, unesco, wikidata). Accepts multiple values. Use /facets to list all available source IDs.",
        ),
        country: str | None = Query(
            None,
            description="Filter by country name, case-insensitive (e.g. Italy, Greece, Egypt, Türkiye). Use /facets to list all countries.",
        ),
        period: int | None = Query(
            None,
            description="Max period_start year. Negative values = BC (e.g. -3000 for 3000 BC). Typical range: -5000 to 1500.",
        ),
        type: str | None = Query(
            None,
            alias="type",
            description="Filter by site type (e.g. temple, settlement, fort, tomb, theater). Use /facets to list all types (returned as 'categories').",
        ),
        bbox: str | None = Query(
            None,
            description="Bounding box: minlon,minlat,maxlon,maxlat (e.g. -10.5,35.0,45.0,72.0 for Europe)",
        ),
        limit: int = Query(10000, ge=1, le=50000, description="Max features returned"),
    ):
        parts = [
            "pubv1:geojson",
            ",".join(sorted(source)) if source else "_",
            country or "_",
            str(period) if period is not None else "_",
            type or "_",
            bbox or "_",
            str(limit),
        ]
        cache_key = ":".join(parts)
        cached = cache_get(cache_key)
        if cached:
            return cached

        bbox_parsed = None
        if bbox:
            try:
                coords = [float(c) for c in bbox.split(",")]
                if len(coords) != 4:
                    raise ValueError
                bbox_parsed = {
                    "minlon": coords[0],
                    "minlat": coords[1],
                    "maxlon": coords[2],
                    "maxlat": coords[3],
                }
            except (ValueError, IndexError):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid bbox format. Expected: minlon,minlat,maxlon,maxlat",
                ) from None

        conditions = [_SHOWN]
        params: dict = {"limit": limit}
        if source:
            conditions.append("source_id = ANY(:sources)")
            params["sources"] = source
        if country:
            conditions.append("country ILIKE :country")
            params["country"] = _escape_ilike(country)
        if period is not None:
            conditions.append("(period_start IS NULL OR period_start <= :period)")
            params["period"] = period
        if type:
            conditions.append("site_type = :site_type")
            params["site_type"] = type
        if bbox_parsed:
            conditions.append("geom && ST_MakeEnvelope(:minlon, :minlat, :maxlon, :maxlat, 4326)")
            params.update(bbox_parsed)

        where_clause = " AND ".join(conditions)
        query = text(f"""
            SELECT id::text, name, lat, lon, source_id, site_type,
                   period_start, period_name, country, description,
                   source_url, thumbnail_url
            FROM unified_sites
            WHERE {where_clause}
            LIMIT :limit
        """)
        result = db.execute(query, params)

        features = []
        for row in result:
            properties = {"id": row.id, "name": row.name, "source_id": row.source_id}
            if row.site_type:
                properties["site_type"] = row.site_type
            if row.period_start is not None:
                properties["period_start"] = row.period_start
            if row.period_name:
                properties["period_name"] = row.period_name
            if row.country:
                properties["country"] = row.country
            if row.description:
                properties["description"] = row.description
            if row.source_url:
                properties["source_url"] = row.source_url
            if row.thumbnail_url:
                properties["thumbnail_url"] = row.thumbnail_url

            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [row.lon, row.lat]},
                    "properties": properties,
                }
            )

        geojson = {
            "type": "FeatureCollection",
            "metadata": {"api": "v1", "count": len(features), "limit": limit},
            "features": features,
        }
        cache_set(cache_key, geojson, ttl=300)
        return geojson

    # =========================================================================
    # 2. GET /sites/search — Full-text site search
    # =========================================================================

    @public_app.get(
        "/sites/search",
        summary="Search for archaeological sites",
        description=(
            "Search sites by name. Matches are case-insensitive and ignore spaces/diacritics.\n\n"
            "Returns up to 50 results sorted by relevance (exact matches first)."
        ),
        response_model=SiteSearchResponse,
        tags=["Sites"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def search_sites(
        q: str = Query(..., min_length=2, max_length=200, description="Search query"),
        limit: int = Query(50, ge=1, le=200, description="Max results"),
        db: Session = Depends(get_db),
    ):
        q_clean = q.strip()
        cache_key = f"pubv1:search:{q_clean.lower()}:{limit}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        # Escape ILIKE wildcard characters in user input
        q_escaped = _escape_ilike(q_clean)

        # Spaceless matching: compare with spaces/diacritics stripped
        query = text(f"""
            SELECT id::text, name, lat, lon, source_id, site_type,
                   period_start, period_name, country, source_url
            FROM unified_sites
            WHERE unaccent(name) ILIKE unaccent(:pattern) AND {_SHOWN}
            ORDER BY
                CASE WHEN LOWER(unaccent(name)) = LOWER(unaccent(:exact)) THEN 0 ELSE 1 END,
                LENGTH(name),
                name
            LIMIT :limit
        """)
        result = db.execute(
            query,
            {
                "pattern": f"%{q_escaped}%",
                "exact": q_clean,
                "limit": limit,
            },
        )

        results = [
            SiteResult(
                id=row.id,
                name=row.name,
                latitude=row.lat,
                longitude=row.lon,
                source_id=row.source_id,
                site_type=row.site_type,
                period_start=row.period_start,
                period_name=row.period_name,
                country=row.country,
                source_url=row.source_url,
            )
            for row in result
        ]

        response = SiteSearchResponse(count=len(results), results=results)
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 3. GET /sites/{site_id} — Single site detail
    # =========================================================================

    @public_app.get(
        "/sites/{site_id}",
        summary="Get site details",
        description="Get full details for a single archaeological site by UUID.",
        response_model=SiteDetailResponse,
        tags=["Sites"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={
            404: {"description": "Site not found"},
            429: {"description": "Rate limit exceeded"},
        },
    )
    def get_site_detail(
        site_id: str,
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:site:{site_id}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        query = text("""
            SELECT id::text, name, lat, lon, source_id, site_type,
                   period_start, period_end, period_name, country,
                   description, source_url, thumbnail_url, scope_status,
                   raw_data -> '_description_provenance' AS description_provenance
            FROM unified_sites
            WHERE id::text = :site_id
            LIMIT 1
        """)
        row = db.execute(query, {"site_id": site_id}).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Site not found")
        if row.scope_status == RETIRED:
            # Withdrawn on purpose (E4) - same answer as /api/sites/{id}.
            raise HTTPException(status_code=410, detail="This site has been withdrawn.")

        # The disclosure of the description (Art. 50 EU AI Act, CC BY-SA 4.0): the one
        # derivation /api/sites/{id} and the SSR page use, for the text the provenance hashes.
        disclosure = description_disclosure(row.description_provenance, row.description)
        response = SiteDetailResponse(
            id=row.id,
            name=row.name,
            latitude=row.lat,
            longitude=row.lon,
            source_id=row.source_id,
            site_type=row.site_type,
            period_start=row.period_start,
            period_end=row.period_end,
            period_name=row.period_name,
            country=row.country,
            description=row.description,
            source_url=row.source_url,
            thumbnail_url=row.thumbnail_url,
            ai_generated=disclosure is not None and disclosure["ai"] == "generated",
            description_ai=None if disclosure is None else disclosure["ai"],
            description_ai_system=None if disclosure is None else disclosure["aiSystem"],
            description_license=None if disclosure is None else disclosure["licence"],
        )
        cache_set(cache_key, response.model_dump(), ttl=600)
        return response

    # =========================================================================
    # 4. GET /sources — List data sources
    # =========================================================================

    @public_app.get(
        "/sources",
        summary="List data sources",
        description="List all data sources with site counts and display colors.",
        response_model=SourcesResponse,
        tags=["Sources"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_sources(db: Session = Depends(get_db)):
        cache_key = "pubv1:sources"
        cached = cache_get(cache_key)
        if cached:
            return cached

        query = text(f"""
            SELECT
                sm.id as source_id,
                sm.name,
                COALESCE(site_counts.count, 0) as site_count,
                COALESCE(sm.color, :default_color) as color,
                sm.category,
                sm.description,
                sm.license,
                sd.url
            FROM source_meta sm
            LEFT JOIN (
                SELECT source_id, COUNT(*) as count
                FROM unified_sites
                WHERE {_SHOWN}
                GROUP BY source_id
            ) site_counts ON sm.id = site_counts.source_id
            LEFT JOIN source_databases sd ON sm.id = sd.id
            WHERE sm.enabled = true
            ORDER BY COALESCE(site_counts.count, 0) DESC
        """)
        result = db.execute(query, {"default_color": _SOURCE_COLORS["default"]})

        sources = [
            SourcePublic(
                id=row.source_id,
                name=row.name or row.source_id.replace("_", " ").title(),
                site_count=row.site_count,
                color=row.color or _SOURCE_COLORS.get(row.source_id, _SOURCE_COLORS["default"]),
                category=row.category,
                description=row.description,
                license=row.license,
                url=row.url,
            )
            for row in result
        ]

        response = SourcesResponse(count=len(sources), sources=sources)
        cache_set(cache_key, response.model_dump(), ttl=600)
        return response

    # =========================================================================
    # 4b. GET /sources/{source_id} — Single source detail
    # =========================================================================

    @public_app.get(
        "/sources/{source_id}",
        summary="Get source details",
        description=(
            "Detailed breakdown for a single data source.\n\n"
            "Includes site type distribution (top 20) and period distribution."
        ),
        response_model=SourceDetailResponse,
        tags=["Sources"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={
            404: {"description": "Source not found"},
            429: {"description": "Rate limit exceeded"},
        },
    )
    def get_source_detail(
        source_id: str,
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:source:{source_id}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        # Get metadata from source_meta + source_databases
        meta_query = text("""
            SELECT
                sm.id, sm.name, sm.color, sm.category, sm.description, sm.license,
                sd.url
            FROM source_meta sm
            LEFT JOIN source_databases sd ON sm.id = sd.id
            WHERE sm.id = :source_id AND sm.enabled = true
        """)
        meta = db.execute(meta_query, {"source_id": source_id}).fetchone()

        # Count sites
        count = db.execute(
            text("SELECT COUNT(*) FROM unified_sites WHERE source_id = :source_id AND " + _SHOWN),
            {"source_id": source_id},
        ).scalar_one()

        if not meta and count == 0:
            raise HTTPException(status_code=404, detail="Source not found")

        # Type breakdown (top 20)
        type_result = db.execute(
            text(f"""
            SELECT site_type, COUNT(*) as count
            FROM unified_sites
            WHERE source_id = :source_id AND site_type IS NOT NULL AND {_SHOWN}
            GROUP BY site_type
            ORDER BY count DESC
            LIMIT 20
        """),
            {"source_id": source_id},
        )
        types = {name: int(count) for name, count in type_result.all()}

        # Period breakdown
        period_result = db.execute(
            text(f"""
            SELECT
                CASE
                    WHEN period_start IS NULL THEN 'Unknown'
                    WHEN period_start < -4500 THEN '< 4500 BC'
                    WHEN period_start < -3000 THEN '4500 - 3000 BC'
                    WHEN period_start < -1500 THEN '3000 - 1500 BC'
                    WHEN period_start < -500 THEN '1500 - 500 BC'
                    WHEN period_start < 1 THEN '500 BC - 1 AD'
                    WHEN period_start < 500 THEN '1 - 500 AD'
                    WHEN period_start < 1000 THEN '500 - 1000 AD'
                    WHEN period_start < 1500 THEN '1000 - 1500 AD'
                    ELSE '1500+ AD'
                END as period,
                COUNT(*) as count
            FROM unified_sites
            WHERE source_id = :source_id AND {_SHOWN}
            GROUP BY period
            ORDER BY MIN(COALESCE(period_start, 0))
        """),
            {"source_id": source_id},
        )
        periods = {period: int(count) for period, count in period_result.all()}

        name = source_id.replace("_", " ").title()
        color = _SOURCE_COLORS.get(source_id, _SOURCE_COLORS["default"])
        if meta:
            name = meta.name or name
            color = meta.color or color

        response = SourceDetailResponse(
            id=source_id,
            name=name,
            site_count=count,
            color=color,
            category=meta.category if meta else None,
            description=meta.description if meta else None,
            license=meta.license if meta else None,
            url=meta.url if meta else None,
            types=types,
            periods=periods,
        )
        cache_set(cache_key, response.model_dump(), ttl=600)
        return response

    # =========================================================================
    # 5. GET /news — Paginated news feed
    # =========================================================================

    @public_app.get(
        "/news",
        summary="Get archaeological news",
        description=(
            "Paginated news feed from the Lyra archaeological news pipeline.\n\n"
            "Each item links to a YouTube video and optionally to an archaeological site on the map.\n\n"
            "Use the optional `q` parameter to filter by keyword (searches headline, summary, and channel name)."
        ),
        response_model=NewsFeedPublicResponse,
        tags=["News"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_news(
        page: int = Query(1, ge=1, description="Page number"),
        page_size: int = Query(20, ge=1, le=50, description="Items per page"),
        q: str | None = Query(
            None,
            min_length=2,
            max_length=200,
            description="Search keyword (filters headline, summary, channel name)",
        ),
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:news:{page}:{page_size}:{q or '_'}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        offset = (page - 1) * page_size

        # Build WHERE clause. The significance clause mirrors /api/news/feed and
        # story_page_query: without it this CC BY endpoint was the one surface
        # that still published stories the scorer had rejected — including the
        # out-of-scope medieval ones withdrawn on 2026-09-11.
        where_parts = [
            "ni.post_text IS NOT NULL",
            "ni.significance >= 2",
        ]
        params: dict = {"limit": page_size, "offset": offset}

        if q:
            q_escaped = _escape_ilike(q.strip())
            where_parts.append(
                "(ni.headline ILIKE :q_pattern OR ni.summary ILIKE :q_pattern"
                " OR nc.name ILIKE :q_pattern)"
            )
            params["q_pattern"] = f"%{q_escaped}%"

        where_clause = " AND ".join(where_parts)

        # Total count of matching items
        count_result = db.execute(
            text(f"""
                SELECT COUNT(*)
                FROM news_items ni
                JOIN news_videos nv ON ni.video_id = nv.id
                JOIN news_channels nc ON nv.channel_id = nc.id
                WHERE {where_clause}
            """),
            params,
        )
        total_count = count_result.scalar_one()

        query = text(f"""
            SELECT
                ni.id,
                ni.headline,
                ni.summary,
                ni.timestamp_seconds,
                ni.created_at,
                nv.id as video_id,
                nv.title as video_title,
                nv.published_at as video_published_at,
                nv.thumbnail_url as video_thumbnail,
                nc.name as channel_name,
                us.id::text as site_id,
                us.name as site_name,
                us.lat as site_lat,
                us.lon as site_lon
            FROM news_items ni
            JOIN news_videos nv ON ni.video_id = nv.id
            JOIN news_channels nc ON nv.channel_id = nc.id
            LEFT JOIN unified_sites us ON ni.site_id = us.id
            WHERE {where_clause}
            ORDER BY nv.published_at DESC, ni.created_at DESC
            LIMIT :limit OFFSET :offset
        """)
        result = db.execute(query, params)

        items = []
        for row in result:
            youtube_url = f"https://www.youtube.com/watch?v={row.video_id}"
            youtube_deep_url = None
            if row.timestamp_seconds:
                youtube_deep_url = (
                    f"https://www.youtube.com/watch?v={row.video_id}&t={row.timestamp_seconds}s"
                )

            site_ref = None
            if row.site_id:
                site_ref = NewsSiteRef(
                    id=row.site_id,
                    name=row.site_name,
                    latitude=row.site_lat,
                    longitude=row.site_lon,
                )

            items.append(
                NewsItemPublic(
                    id=row.id,
                    headline=row.headline,
                    summary=row.summary,
                    youtube_url=youtube_url,
                    youtube_deep_url=youtube_deep_url,
                    video=NewsVideoPublic(
                        id=row.video_id,
                        title=row.video_title,
                        channel_name=row.channel_name,
                        published_at=row.video_published_at.isoformat()
                        if row.video_published_at
                        else "",
                        thumbnail_url=row.video_thumbnail,
                    ),
                    site=site_ref,
                    created_at=row.created_at.isoformat() if row.created_at else "",
                )
            )

        response = NewsFeedPublicResponse(
            items=items,
            total_count=total_count,
            page=page,
            has_more=(offset + page_size) < total_count,
        )
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 6. GET /news/channels — List YouTube channels
    # =========================================================================

    @public_app.get(
        "/news/channels",
        summary="List news channels",
        description="List all enabled YouTube channels tracked by the news pipeline.",
        response_model=list[ChannelPublic],
        tags=["News"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_channels(db: Session = Depends(get_db)):
        cache_key = "pubv1:channels"
        cached = cache_get(cache_key)
        if cached:
            return cached

        query = text("""
            SELECT id, name
            FROM news_channels
            WHERE enabled = true
            ORDER BY name
        """)
        result = db.execute(query)
        channels = [ChannelPublic(id=row.id, name=row.name) for row in result]
        cache_set(cache_key, [c.model_dump() for c in channels], ttl=3600)
        return channels

    # =========================================================================
    # 7. GET /stats — Database statistics
    # =========================================================================

    @public_app.get(
        "/stats",
        summary="Get database statistics",
        description="Total site count and breakdown by data source.",
        response_model=StatsResponse,
        tags=["Stats"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_stats(db: Session = Depends(get_db)):
        cache_key = "pubv1:stats"
        cached = cache_get(cache_key)
        if cached:
            return cached

        total = db.execute(text("SELECT COUNT(*) FROM unified_sites WHERE " + _SHOWN)).scalar_one()
        result = db.execute(
            text(f"""
            SELECT source_id, COUNT(*) as count
            FROM unified_sites
            WHERE {_SHOWN}
            GROUP BY source_id
            ORDER BY count DESC
        """)
        )
        # .all(), a list of rows: a CursorResult has keys(), so dict(result) takes it for a mapping
        # and subscripts it - a 500 on every call until 2026-10-08.
        by_source = {source: int(count) for source, count in result.all()}

        last_updated_row = db.execute(
            text("SELECT MAX(COALESCE(updated_at, created_at)) FROM unified_sites WHERE " + _SHOWN)
        ).scalar()
        last_updated = last_updated_row.isoformat() if last_updated_row else None

        response = StatsResponse(total_sites=total, by_source=by_source, last_updated=last_updated)
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 8. GET /facets — Distinct filter facets
    # =========================================================================

    @public_app.get(
        "/facets",
        summary="Get filter facets",
        description=(
            "Discovery endpoint for all filter values.\n\n"
            "Returns distinct site types (`categories`), country names, and source metadata "
            "with site counts. Use these values as parameters in `/sites.geojson`:\n"
            "- `categories` → `type` parameter\n"
            "- `countries` → `country` parameter\n"
            "- `sources[].id` → `source` parameter"
        ),
        response_model=FacetsResponse,
        tags=["Sites"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_facets(db: Session = Depends(get_db)):
        cache_key = "pubv1:facets"
        cached = cache_get(cache_key)
        if cached:
            return cached

        # Distinct site types
        cat_result = db.execute(
            text(
                "SELECT DISTINCT site_type FROM unified_sites "
                "WHERE site_type IS NOT NULL AND site_type != '' AND "
                + _SHOWN
                + " ORDER BY site_type"
            )
        )
        categories = [row[0] for row in cat_result]

        # Distinct countries
        country_result = db.execute(
            text(
                "SELECT DISTINCT country FROM unified_sites "
                "WHERE country IS NOT NULL AND country != '' AND " + _SHOWN + " ORDER BY country"
            )
        )
        countries = [row[0] for row in country_result]

        # Sources with counts
        source_result = db.execute(
            text(f"""
            SELECT
                sm.id as source_id,
                sm.name,
                COALESCE(sm.color, :default_color) as color,
                COALESCE(sc.count, 0) as site_count,
                sm.description,
                sm.category
            FROM source_meta sm
            LEFT JOIN (
                SELECT source_id, COUNT(*) as count
                FROM unified_sites
                WHERE {_SHOWN}
                GROUP BY source_id
            ) sc ON sm.id = sc.source_id
            WHERE sm.enabled = true
            ORDER BY COALESCE(sc.count, 0) DESC
        """),
            {"default_color": _SOURCE_COLORS["default"]},
        )

        sources = [
            FacetSource(
                id=row.source_id,
                name=row.name or row.source_id.replace("_", " ").title(),
                color=row.color or _SOURCE_COLORS.get(row.source_id, _SOURCE_COLORS["default"]),
                count=row.site_count,
                description=row.description,
                category=row.category,
            )
            for row in source_result
        ]

        response = FacetsResponse(
            categories=categories,
            countries=countries,
            sources=sources,
        )
        cache_set(cache_key, response.model_dump(), ttl=600)
        return response

    # =========================================================================
    # 9. GET /cards — Card descriptions
    # =========================================================================

    RARITY_NAMES = {1: "Common", 2: "Uncommon", 3: "Rare", 4: "Epic", 5: "Legendary"}

    @public_app.get(
        "/cards",
        summary="List card descriptions",
        description=(
            "Card descriptions for archaeological sites used in the card game.\n\n"
            "Each card has a short ~200 character description, stats (antiquity, fortification, "
            "cultural influence, mystery, legacy), and a rarity tier from 1 (Common) to 5 (Legendary).\n\n"
            "Filter by country, rarity tier, category group, or specific site UUID."
        ),
        response_model=CardsResponse,
        tags=["Cards"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_cards(
        site_id: str | None = Query(None, description="Filter by site UUID"),
        country: str | None = Query(None, description="Filter by country name (case-insensitive)"),
        rarity: int | None = Query(None, ge=1, le=5, description="Filter by rarity tier (1-5)"),
        category: str | None = Query(
            None, description="Filter by category group (e.g. Settlements, Religious)"
        ),
        limit: int = Query(50, ge=1, le=200, description="Max results"),
        offset: int = Query(0, ge=0, description="Pagination offset"),
        db: Session = Depends(get_db),
    ):
        parts = [
            "pubv1:cards",
            site_id or "_",
            country or "_",
            str(rarity) if rarity is not None else "_",
            category or "_",
            str(limit),
            str(offset),
        ]
        cache_key = ":".join(parts)
        cached = cache_get(cache_key)
        if cached:
            return cached

        conditions = ["cs.card_description IS NOT NULL", _US_SHOWN]
        params: dict = {"limit": limit, "offset": offset}

        if site_id:
            conditions.append("us.id::text = :site_id")
            params["site_id"] = site_id
        if country:
            conditions.append("us.country ILIKE :country")
            params["country"] = _escape_ilike(country)
        if rarity is not None:
            conditions.append("cs.rarity_tier = :rarity")
            params["rarity"] = rarity
        if category:
            conditions.append("cs.category_group = :category")
            params["category"] = category

        where_clause = " AND ".join(conditions)

        # Count total matching
        count_query = text(f"""
            SELECT COUNT(*)
            FROM card_stats cs
            JOIN unified_sites us ON cs.site_id = us.id
            WHERE {where_clause}
        """)
        total = db.execute(count_query, params).scalar_one()

        query = text(f"""
            SELECT us.id::text as site_id, us.name, cs.card_description,
                   us.country, us.site_type, us.period_name,
                   cs.category_group, cs.rarity_tier, cs.total_power,
                   cs.antiquity, cs.fortification, cs.cultural_influence,
                   cs.mystery, cs.legacy
            FROM card_stats cs
            JOIN unified_sites us ON cs.site_id = us.id
            WHERE {where_clause}
            ORDER BY cs.rarity_tier DESC, cs.total_power DESC
            LIMIT :limit OFFSET :offset
        """)
        result = db.execute(query, params)

        cards = [
            CardPublic(
                site_id=row.site_id,
                name=row.name,
                card_description=row.card_description,
                country=row.country,
                site_type=row.site_type,
                period_name=row.period_name,
                category_group=row.category_group,
                rarity_tier=row.rarity_tier,
                rarity_name=RARITY_NAMES.get(row.rarity_tier, "Common"),
                total_power=row.total_power,
                antiquity=row.antiquity,
                fortification=row.fortification,
                cultural_influence=row.cultural_influence,
                mystery=row.mystery,
                legacy=row.legacy,
            )
            for row in result
        ]

        response = CardsResponse(count=len(cards), total=total, cards=cards)
        cache_set(cache_key, response.model_dump(), ttl=60)
        return response

    # =========================================================================
    # 10. GET /empires — List Seshat polities
    # =========================================================================

    def _polity_to_empire(pid: str, p: dict) -> EmpireOut:
        return EmpireOut(
            polity_id=pid,
            name=p.get("name", pid),
            start_year=p.get("startYear"),
            end_year=p.get("endYear"),
            capital=p.get("capital"),
            territory=p.get("peakTerritory") or p.get("territory"),
        )

    @public_app.get(
        "/empires",
        summary="List historical empires",
        description=(
            "List all Seshat historical polities (empires, kingdoms, city-states).\n\n"
            "Data sourced from the Seshat Global History Databank (~400 polities)."
        ),
        response_model=EmpireListOut,
        tags=["Empires"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_empires(
        limit: int = Query(50, ge=1, le=500, description="Max results"),
        offset: int = Query(0, ge=0, description="Pagination offset"),
    ):
        cache_key = f"pubv1:empires:{limit}:{offset}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        all_ids = list(_POLITIES.keys())
        page = all_ids[offset : offset + limit]
        empires = [_polity_to_empire(pid, _POLITIES[pid]) for pid in page]

        response = EmpireListOut(empires=empires, total=len(all_ids))
        cache_set(cache_key, response.model_dump(), ttl=3600)
        return response

    # =========================================================================
    # 11. GET /empires/search — Search polities by name
    # =========================================================================

    @public_app.get(
        "/empires/search",
        summary="Search empires by name",
        description="Search Seshat polities by name (case-insensitive substring match).",
        response_model=EmpireListOut,
        tags=["Empires"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def search_empires(
        q: str = Query(..., min_length=2, max_length=200, description="Search query"),
        limit: int = Query(20, ge=1, le=100, description="Max results"),
    ):
        q_lower = q.strip().lower()
        cache_key = f"pubv1:empires:search:{q_lower}:{limit}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        matches = []
        for pid, p in _POLITIES.items():
            name = p.get("name", "").lower()
            alt_names = [a.lower() for a in p.get("alternateNames", [])]
            if q_lower in name or q_lower in pid.lower() or any(q_lower in a for a in alt_names):
                matches.append(_polity_to_empire(pid, p))
                if len(matches) >= limit:
                    break

        response = EmpireListOut(empires=matches, total=len(matches))
        cache_set(cache_key, response.model_dump(), ttl=3600)
        return response

    # =========================================================================
    # 12. GET /empires/{polity_id} — Single polity detail
    # =========================================================================

    @public_app.get(
        "/empires/{polity_id}",
        summary="Get empire details",
        description="Get details for a single Seshat polity by its identifier.",
        response_model=EmpireOut,
        tags=["Empires"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={
            404: {"description": "Polity not found"},
            429: {"description": "Rate limit exceeded"},
        },
    )
    def get_empire(polity_id: str):
        cache_key = f"pubv1:empire:{polity_id}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        p = _POLITIES.get(polity_id)
        if not p:
            raise HTTPException(status_code=404, detail="Polity not found")

        response = _polity_to_empire(polity_id, p)
        cache_set(cache_key, response.model_dump(), ttl=3600)
        return response

    # =========================================================================
    # 13. GET /radar — Lyra auto-discovered sites
    # =========================================================================

    @public_app.get(
        "/radar",
        summary="List Lyra's discoveries",
        description=(
            "Sites auto-discovered by Lyra from YouTube archaeology channels.\n\n"
            "Filter by keyword (`q`), country, or status (`enriched`, `promoted`, `pending`)."
        ),
        response_model=RadarResponse,
        tags=["Radar"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_radar(
        q: str | None = Query(None, min_length=2, max_length=200, description="Search by name"),
        country: str | None = Query(None, description="Filter by country (case-insensitive)"),
        status: str | None = Query(
            None, description="Filter by status: enriched, promoted, pending"
        ),
        page: int = Query(1, ge=1, description="Page number"),
        page_size: int = Query(20, ge=1, le=50, description="Items per page"),
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:radar:{q or '_'}:{country or '_'}:{status or '_'}:{page}:{page_size}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        conditions = ["uc.source = 'lyra'"]
        params: dict = {"limit": page_size, "offset": (page - 1) * page_size}

        visible = ("enriched", "promoted", "pending")
        if status and status in visible:
            conditions.append("uc.enrichment_status = :status")
            params["status"] = status
        else:
            conditions.append("uc.enrichment_status IN ('enriched', 'promoted', 'pending')")

        if q:
            q_escaped = _escape_ilike(q.strip())
            conditions.append("(uc.name ILIKE :q OR uc.corrected_name ILIKE :q)")
            params["q"] = f"%{q_escaped}%"
        if country:
            c_escaped = _escape_ilike(country.strip())
            conditions.append("uc.country ILIKE :country")
            params["country"] = f"%{c_escaped}%"

        where_clause = " AND ".join(conditions)

        total = db.execute(
            # nosemgrep: semgrep.api-sql-fstring-interpolation -- where_clause is built from hardcoded fragments only; user input is bound via :params
            text(f"SELECT COUNT(*) FROM user_contributions uc WHERE {where_clause}"),
            params,
        ).scalar_one()

        query = text(f"""
            SELECT uc.id::text, uc.name, uc.corrected_name, uc.country, uc.site_type,
                   uc.period_name, uc.lat, uc.lon, uc.description,
                   uc.enrichment_status, uc.mention_count, uc.score,
                   uc.wikipedia_url, uc.thumbnail_url
            FROM user_contributions uc
            WHERE {where_clause}
            ORDER BY uc.mention_count DESC, uc.score DESC NULLS LAST
            LIMIT :limit OFFSET :offset
        """)
        result = db.execute(query, params)

        items = [
            RadarItemOut(
                id=row.id,
                name=row.corrected_name or row.name,
                country=row.country,
                site_type=row.site_type,
                period_name=row.period_name,
                latitude=row.lat,
                longitude=row.lon,
                description=(row.description or "")[:200] or None,
                status=row.enrichment_status,
                mention_count=row.mention_count or 0,
                score=row.score,
                wikipedia_url=row.wikipedia_url,
                thumbnail_url=row.thumbnail_url,
            )
            for row in result
        ]

        response = RadarResponse(items=items, total=total)
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 14. GET /articles — Paginated weekly digest articles
    # =========================================================================

    @public_app.get(
        "/articles",
        summary="List weekly digest articles",
        description=(
            "Paginated list of Lyra's weekly archaeological digest articles.\n\n"
            "Each article summarises the most significant discoveries from YouTube "
            "archaeology channels during a given week.\n\n"
            "Use the optional `q` parameter to search by keyword in title and content."
        ),
        response_model=ArticleListResponse,
        tags=["Articles"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_articles(
        page: int = Query(1, ge=1, description="Page number"),
        page_size: int = Query(20, ge=1, le=50, description="Items per page"),
        q: str | None = Query(
            None,
            min_length=2,
            max_length=200,
            description="Search keyword (filters title and content)",
        ),
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:articles:{page}:{page_size}:{q or '_'}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        offset = (page - 1) * page_size
        where_parts = ["1=1"]
        params: dict = {"limit": page_size, "offset": offset}

        if q:
            q_escaped = _escape_ilike(q.strip())
            where_parts.append("(title ILIKE :q_pattern OR content ILIKE :q_pattern)")
            params["q_pattern"] = f"%{q_escaped}%"

        where_clause = " AND ".join(where_parts)

        count_result = db.execute(
            # nosemgrep: semgrep.api-sql-fstring-interpolation -- where_clause is built from hardcoded fragments only; user input is bound via :params
            text(f"SELECT COUNT(*) FROM news_articles WHERE {where_clause}"),
            params,
        )
        total_count = count_result.scalar() or 0

        query = text(f"""
            SELECT id, title, summary, week_start, week_end,
                   published_at, video_ids
            FROM news_articles
            WHERE {where_clause}
            ORDER BY published_at DESC NULLS LAST, id DESC
            LIMIT :limit OFFSET :offset
        """)
        rows = db.execute(query, params).fetchall()

        items = [
            ArticleSummary(
                id=row.id,
                title=row.title,
                summary=row.summary,
                week_start=row.week_start.isoformat() if row.week_start else None,
                week_end=row.week_end.isoformat() if row.week_end else None,
                published_at=row.published_at.isoformat() if row.published_at else None,
                source_count=len(row.video_ids) if row.video_ids else 0,
            )
            for row in rows
        ]

        response = ArticleListResponse(
            items=items,
            total_count=total_count,
            page=page,
            has_more=(offset + page_size) < total_count,
        )
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 15. GET /articles/search — Search articles by keyword (alias)
    # =========================================================================

    @public_app.get(
        "/articles/search",
        summary="Search articles",
        description="Search weekly digest articles by keyword. Alias for GET /articles?q=...",
        response_model=ArticleListResponse,
        tags=["Articles"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def search_articles(
        q: str = Query(..., min_length=2, max_length=200, description="Search keyword"),
        limit: int = Query(20, ge=1, le=50, description="Max results"),
        db: Session = Depends(get_db),
    ):
        return list_articles(page=1, page_size=limit, q=q, db=db)

    # =========================================================================
    # 16. GET /articles/{article_id} — Full article detail
    # =========================================================================

    @public_app.get(
        "/articles/{article_id}",
        summary="Get article detail",
        description=(
            "Get the full content of a weekly digest article including Markdown body, "
            "TLDR summary, and source video references."
        ),
        response_model=ArticleDetail,
        tags=["Articles"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={
            404: {"description": "Article not found"},
            429: {"description": "Rate limit exceeded"},
        },
    )
    def get_article(
        article_id: int,
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:article:{article_id}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        query = text("""
            SELECT id, title, content, summary, week_start, week_end,
                   published_at, video_ids
            FROM news_articles
            WHERE id = :article_id
        """)
        row = db.execute(query, {"article_id": article_id}).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Article not found")

        vids = row.video_ids or []
        videos = [
            ArticleVideoRef(
                video_id=vid,
                url=f"https://www.youtube.com/watch?v={vid}",
            )
            for vid in vids
        ]

        response = ArticleDetail(
            id=row.id,
            title=row.title,
            content=row.content,
            summary=row.summary,
            week_start=row.week_start.isoformat() if row.week_start else None,
            week_end=row.week_end.isoformat() if row.week_end else None,
            published_at=row.published_at.isoformat() if row.published_at else None,
            source_count=len(vids),
            video_ids=vids,
            videos=videos,
        )
        cache_set(cache_key, response.model_dump(), ttl=600)
        return response

    # =========================================================================
    # 17. GET /research — Published research papers
    # =========================================================================

    @public_app.get(
        "/research",
        summary="List published research papers",
        description=(
            "Paginated list of deep-research papers published in the Ancient Nerds "
            "research library.\n\n"
            "Each paper is a multi-thousand-word, fully cited literature synthesis "
            "AI-generated by the **Theo research pipeline** and published after "
            "automated quality and citation checks.\n\n"
            f"**License: {RESEARCH_LICENSE}** — reuse freely; attribution to "
            "**Ancient Nerds** (https://ancientnerds.com) is the only requirement.\n\n"
            "Use the optional `q` parameter to search title and research question. "
            "Fetch the full Markdown body via `GET /research/{slug}`."
        ),
        response_model=ResearchPaperListResponse,
        tags=["Research"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def list_research_papers(
        page: int = Query(1, ge=1, description="Page number"),
        page_size: int = Query(20, ge=1, le=50, description="Items per page"),
        q: str | None = Query(
            None,
            min_length=2,
            max_length=200,
            description="Search keyword (filters title and research question)",
        ),
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:research:{page}:{page_size}:{q or '_'}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        offset = (page - 1) * page_size
        where_parts = ["r.is_public = TRUE AND r.status = 'completed'"]
        params: dict = {"limit": page_size, "offset": offset}

        if q:
            q_escaped = _escape_ilike(q.strip())
            where_parts.append(
                "(r.result_json::jsonb->>'title' ILIKE :q_pattern OR r.question ILIKE :q_pattern)"
            )
            params["q_pattern"] = f"%{q_escaped}%"

        where_clause = " AND ".join(where_parts)

        total_count = (
            db.execute(
                # nosemgrep: semgrep.api-sql-fstring-interpolation -- where_clause is built from hardcoded fragments only; user input is bound via :params
                text(f"SELECT COUNT(*) FROM research_requests r WHERE {where_clause}"),
                params,
            ).scalar()
            or 0
        )

        rows = db.execute(
            text(f"""
                SELECT {PAPER_SUMMARY_COLUMNS}
                FROM research_requests r
                WHERE {where_clause}
                ORDER BY r.published_at DESC NULLS LAST
                LIMIT :limit OFFSET :offset
            """),
            params,
        ).fetchall()

        response = ResearchPaperListResponse(
            items=[ResearchPaperSummary(**paper_summary_kwargs(row)) for row in rows],
            total_count=total_count,
            page=page,
            has_more=(offset + page_size) < total_count,
        )
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 18. GET /research/{slug} — Full research paper
    # =========================================================================

    @public_app.get(
        "/research/{slug}",
        summary="Get research paper",
        description=(
            "Full research paper as Markdown, including numbered citations and the "
            "complete reference list.\n\n"
            "Papers written by Claude from a Theo research dossier also carry "
            "`evidence` (checkable claims with deep links to `#ev-NN` on the paper "
            "page), `videos` (YouTube videos made from the paper, with the second "
            "each evidence item is shown at and the web path of our own poster "
            "image, or null), `corrections` (the public log) and "
            "`writer` (the AI disclosure record). Older papers return empty lists "
            "and `writer: null`.\n\n"
            f"**License: {RESEARCH_LICENSE}** — reuse freely; attribution to "
            "**Ancient Nerds** (https://ancientnerds.com) is the only requirement."
        ),
        response_model=ResearchPaperDetail,
        tags=["Research"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={
            404: {"description": "Paper not found"},
            429: {"description": "Rate limit exceeded"},
        },
    )
    def get_research_paper(
        slug: str,
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:research:paper:{slug}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        row = db.execute(
            text(f"""
                SELECT {PAPER_SUMMARY_COLUMNS},
                       r.result_json::jsonb->>'published_report' AS published_report,
                       r.result_json::jsonb->>'report' AS report,
                       {PAPER_EXTRAS_COLUMNS}
                FROM research_requests r
                WHERE r.slug = :slug AND r.is_public = TRUE AND r.status = 'completed'
            """),
            {"slug": slug},
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")

        # The reviewed publication (rejected blocks hidden, edits substituted)
        # is what external consumers should see — same rule as the website.
        content = row.published_report or row.report or ""

        response = ResearchPaperDetail(
            **paper_summary_kwargs(row),
            content=content,
            **paper_detail_extras(paper_extras(row), row.slug),
        )
        cache_set(cache_key, response.model_dump(), ttl=600)
        return response

    # =========================================================================
    # 19. GET /sites/{site_id}/images — Wiki images for a site
    # =========================================================================

    @public_app.get(
        "/sites/{site_id}/images",
        summary="Get site images",
        description=(
            "Wikipedia/Wikimedia Commons images for an archaeological site.\n\n"
            "Returns image URLs, attribution, and license information."
        ),
        response_model=list[SiteImageOut],
        tags=["Sites"],
        dependencies=[Depends(rate_limit_dependency)],
        responses={
            404: {"description": "Site not found or no images available"},
            429: {"description": "Rate limit exceeded"},
        },
    )
    def get_site_images(
        site_id: str,
        limit: int = Query(20, ge=1, le=50, description="Max images"),
        db: Session = Depends(get_db),
    ):
        try:
            uuid.UUID(site_id)
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid site ID format") from None

        cache_key = f"pubv1:images:{site_id}:{limit}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        query = text(f"""
            SELECT filename, original_url, commons_page_url,
                   author, license, title, is_hero, source_type,
                   width, height
            FROM wiki_images
            WHERE site_id = CAST(:site_id AS uuid)
              AND NOT EXISTS (
                  SELECT 1 FROM unified_sites us
                  WHERE us.id = wiki_images.site_id AND {_US_RETIRED}
              )
            ORDER BY sort_order
            LIMIT :limit
        """)
        result = db.execute(query, {"site_id": site_id, "limit": limit})

        rows = result.fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="No images found for this site")

        images = [
            SiteImageOut(
                title=row.title,
                original_url=row.original_url,
                commons_url=row.commons_page_url,
                author=row.author,
                license=row.license,
                is_hero=row.is_hero or False,
                width=row.width,
                height=row.height,
            )
            for row in rows
        ]
        cache_set(cache_key, [img.model_dump() for img in images], ttl=600)
        return images

    # =========================================================================
    # 20. GET /graph — Research knowledge graph
    # =========================================================================

    @public_app.get(
        "/graph",
        summary="Get the research knowledge graph",
        description=(
            "The knowledge graph behind the Ancient Nerds permanent researcher: "
            "explored topics and papers, plus the frontier of open research "
            "questions the researcher will pick up next.\n\n"
            f"**License: {RESEARCH_LICENSE}** — attribution to **Ancient Nerds** "
            "(https://ancientnerds.com) is the only requirement.\n\n"
            "Capped at the 15000 highest-value nodes (by signal + connectivity); "
            "`total_nodes` reports the uncapped count. Filter node classes with "
            "`kinds` (comma list, e.g. `kinds=site,paper,topic`)."
        ),
        response_model=GraphResponse,
        tags=["Knowledge Graph"],
        dependencies=[Depends(knowledge_rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_graph(
        kinds: str | None = Query(
            None,
            description="Comma-separated node kinds to include (default: all)",
        ),
        db: Session = Depends(get_db),
    ):
        kind_list = sorted({k.strip() for k in kinds.split(",") if k.strip()}) if kinds else []
        cache_key = f"pubv1:graph:{','.join(kind_list) or '_'}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        total_nodes = (
            db.execute(
                text("SELECT COUNT(*) FROM research_nodes n WHERE " + _SHOWN_GRAPH_NODE)
            ).scalar()
            or 0
        )

        kind_clause = "AND n.kind = ANY(:kinds)" if kind_list else ""
        node_rows = db.execute(
            text(f"""
                SELECT n.id::text AS id, n.label, n.kind, n.status,
                       n.source_signal AS signal,
                       COALESCE(deg.cnt, 0) AS degree,
                       CASE WHEN n.kind = 'country' THEN (
                           SELECT AVG(us.lon) FROM unified_sites us
                           WHERE us.country = n.label AND us.source_id = 'ancient_nerds'
                             AND {_US_SHOWN}
                       ) END AS order_hint,
                       n.site_id::text AS site_id,
                       CASE WHEN n.kind = 'paper' AND rr.is_public THEN rr.slug END AS paper_slug,
                       n.question, n.outcome
                FROM research_nodes n
                LEFT JOIN (
                    SELECT node_id, COUNT(*) AS cnt FROM (
                        SELECT src AS node_id FROM research_edges
                        UNION ALL
                        SELECT dst AS node_id FROM research_edges
                    ) both_ends
                    GROUP BY node_id
                ) deg ON deg.node_id = n.id
                LEFT JOIN research_requests rr ON rr.id = n.paper_id
                WHERE {_SHOWN_GRAPH_NODE} {kind_clause}
                ORDER BY (n.source_signal + COALESCE(deg.cnt, 0)) DESC
                LIMIT 15000
            """),
            {"kinds": kind_list} if kind_list else {},
        ).fetchall()

        nodes = [
            GraphNode(
                id=r.id,
                label=r.label,
                kind=r.kind,
                status=r.status,
                signal=float(r.signal or 0.0),
                degree=int(r.degree or 0),
                order_hint=float(r.order_hint) if r.order_hint is not None else None,
                paper_slug=r.paper_slug,
                site_id=r.site_id,
                question=r.question,
                outcome=r.outcome,
            )
            for r in node_rows
        ]

        # Filter edges in SQL against the selected node set (both endpoints
        # must be selected) — previously ALL research_edges were fetched and
        # filtered in Python. unnest + hash join instead of = ANY(...) so the
        # 15k-id list isn't linearly scanned per edge.
        edge_rows = db.execute(
            text("""
                SELECT e.src::text AS src, e.dst::text AS dst, e.kind
                FROM research_edges e
                JOIN unnest(CAST(:ids AS uuid[])) AS sel_src(id) ON sel_src.id = e.src
                JOIN unnest(CAST(:ids AS uuid[])) AS sel_dst(id) ON sel_dst.id = e.dst
            """),
            {"ids": [r.id for r in node_rows]},
        ).fetchall()
        edges = [GraphEdge(src=r.src, dst=r.dst, kind=r.kind) for r in edge_rows]

        response = GraphResponse(nodes=nodes, edges=edges, total_nodes=total_nodes)
        cache_set(cache_key, response.model_dump(), ttl=300)
        return response

    # =========================================================================
    # 21. GET /knowledge/activity — Thinking-layer activity feed
    # =========================================================================

    @public_app.get(
        "/knowledge/activity",
        summary="Thinking-layer activity feed",
        description=(
            "Chronological feed of the permanent researcher's thinking layer: "
            "nightly curator passes, miner batches, and research-run lifecycle "
            "events.\n\n"
            f"**License: {RESEARCH_LICENSE}** — attribution to **Ancient Nerds** "
            "(https://ancientnerds.com) is the only requirement."
        ),
        response_model=ActivityResponse,
        tags=["Knowledge Graph"],
        dependencies=[Depends(knowledge_rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_knowledge_activity(
        limit: int = Query(50, ge=1, le=200, description="Max activity events"),
        db: Session = Depends(get_db),
    ):
        cache_key = f"pubv1:knowledge_activity:{limit}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        rows = db.execute(
            text("""
                SELECT created_at, kind, summary, details
                FROM thinking_log
                ORDER BY created_at DESC
                LIMIT :limit
            """),
            {"limit": limit},
        ).fetchall()

        response = ActivityResponse(
            items=[ActivityItem(**item) for item in _activity_items(rows)],
            license=RESEARCH_LICENSE,
        )
        cache_set(cache_key, response.model_dump(), ttl=60)
        return response

    # =========================================================================
    # 22. GET /knowledge/claims — Claims for a research node (Focus-Card)
    # =========================================================================

    @public_app.get(
        "/knowledge/claims",
        summary="Claims for a research node",
        description=(
            "The permanent researcher's world-model claims tied to a single "
            "knowledge graph node — powers the Focus-Card on the Knowledge "
            "page.\n\n"
            f"**License: {RESEARCH_LICENSE}** — attribution to **Ancient Nerds** "
            "(https://ancientnerds.com) is the only requirement."
        ),
        response_model=ClaimsResponse,
        tags=["Knowledge Graph"],
        dependencies=[Depends(knowledge_rate_limit_dependency)],
        responses={429: {"description": "Rate limit exceeded"}},
    )
    def get_knowledge_claims(
        node_id: str = Query(..., description="research_nodes UUID"),
        db: Session = Depends(get_db),
    ):
        try:
            uuid.UUID(node_id)
        except ValueError:
            raise HTTPException(422, "node_id must be a valid UUID") from None

        cache_key = f"pubv1:knowledge_claims:{node_id}"
        cached = cache_get(cache_key)
        if cached:
            return cached

        rows = db.execute(
            text("""
                SELECT text, status, confidence, external_source_count, paper_ids
                FROM knowledge_claims
                WHERE node_id = CAST(:nid AS uuid)
                ORDER BY updated_at DESC
                LIMIT 20
            """),
            {"nid": node_id},
        ).fetchall()

        response = ClaimsResponse(
            items=[ClaimItem(**i) for i in _claim_items(rows)], license=RESEARCH_LICENSE
        )
        cache_set(cache_key, response.model_dump(), ttl=60)
        return response

    return public_app
