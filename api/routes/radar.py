"""
Lyra Radar API — site candidates for the curated (``ancient_nerds``) set.

A candidate is a place named in our own content that is not in the curated
5,004-site set. It may well exist under one of the bulk external sources
(osm_historic, wikidata, vici_org, geonames …), and usually does — 377 of the
553 cards live on prod on 2026-09-14 did. That is not a duplicate, it is
enrichment: the external row supplies coordinates and metadata the curated set
still lacks. `data_sources` and `external_sources` on each item say which.

Only founders see rejections and the original community submissions.
"""

import json
import logging
import os
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.cache import cache_delete_pattern, cache_get, cache_set
from api.services.jwt_auth import FOUNDER_ROLE_ID, get_optional_user, require_founder
from api.services.radar_feed import (
    LOCK_CANDIDATE,
    PROPOSAL_VERSION,
    RADAR_VERSION,
    card_fields,
    current_revision,
    evidence_refs,
    lock_review,
    mirror_review,
    position_guard,
    public_position,
    public_sites,
    published_item,
    require_no_hold,
    summaries,
)
from api.services.rate_limiter import RateLimiter, get_client_ip
from api.services.site_promotion import insert_promoted_site
from pipeline.database import DiscordUser, get_db
from pipeline.lyra.radar_policy import (
    duplicate_groups,
    news_item_ids,
    review_fingerprint,
    sources_verified,
)
from pipeline.utils.public_sites import not_retired
from pipeline.utils.text import categorize_period, normalize_name

_radar_limiter = RateLimiter(max_requests=10, window_seconds=60, namespace="heavy_radar")

logger = logging.getLogger(__name__)
router = APIRouter()

# 60s, not 300s. The Lyra pipeline cannot bust this cache — import-linter
# forbids pipeline importing api — so the TTL is the whole staleness budget. At
# 5 minutes a founder who approved a card kept seeing it come back.
CACHE_TTL = 60


def _require_uuid(value: str, status_code: int, detail: str) -> None:
    """Reject non-UUID identifiers before they hit Postgres (avoids 500s)."""
    try:
        uuid.UUID(value)
    except ValueError:
        raise HTTPException(status_code=status_code, detail=detail) from None


# The enrichment score, as ONE SQL expression. It used to be written out five
# times (here as dead Python, plus /list, /map, /sites-map, plus SCORE_WEIGHTS
# in the frontend) and the copies had drifted: two of them scored period_name
# differently, so 167 of 553 cards showed a percentage that disagreed with the
# number the list had sorted them by. `p` is the table alias to score.
def _score_sql(p: str) -> str:
    return f"""(25
     + CASE WHEN {p}.lat IS NOT NULL AND {p}.lon IS NOT NULL THEN 20 ELSE 0 END
     + CASE WHEN {p}.country IS NOT NULL AND {p}.country != '' THEN 10 ELSE 0 END
     + CASE WHEN {p}.site_type IS NOT NULL AND {p}.site_type != '' THEN 10 ELSE 0 END
     + CASE WHEN {p}.period_name IS NOT NULL AND {p}.period_name != '' THEN 10 ELSE 0 END
     + CASE WHEN LENGTH({p}.description) >= 50 THEN 10 ELSE 0 END
     + CASE WHEN {p}.wikipedia_url IS NOT NULL THEN 5 ELSE 0 END
     + CASE WHEN {p}.thumbnail_url IS NOT NULL THEN 5 ELSE 0 END
     + CASE WHEN {p}.wikidata_id IS NOT NULL THEN 5 ELSE 0 END
    )"""


def _missing_core_fields(item: dict) -> list[str]:
    """Fields required for manual promotion. Wikipedia/thumbnail/QID are score
    bonuses, not blockers — newly discovered sites rarely have them."""
    missing = []
    if item.get("lat") is None or item.get("lon") is None:
        missing.append("coordinates")
    if not item.get("country"):
        missing.append("country")
    if not item.get("site_type"):
        missing.append("site_type")
    if len(item.get("description") or "") < 50:
        missing.append("description")
    return missing


def _apply_overrides(item: dict, overrides: dict) -> dict:
    """Merge founder-supplied field overrides onto a contribution dict.

    Returns a new dict; None values in overrides are ignored (field not sent).
    """
    merged = dict(item)
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
    return merged


class PromoteOverrides(BaseModel):
    """Founder-supplied field fixes applied at promotion time only.

    Never persisted onto the un-promoted contribution — that would be
    clobbered by the next enrichment pass when the facts hash changes.
    """

    name: str | None = Field(None, min_length=2, max_length=500)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    country: str | None = Field(None, max_length=100)
    site_type: str | None = Field(None, max_length=100)
    period_name: str | None = Field(None, max_length=100)
    period_start: int | None = None
    period_end: int | None = None
    description: str | None = None

    @model_validator(mode="after")
    def require_coordinate_pair(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("Supply both coordinates together.")
        return self


def _review_entry(action: str, username: str, **extra) -> dict:
    return {
        "action": action,
        "user": username,
        "at": datetime.now(UTC).isoformat(),
        **extra,
    }


def _build_video_refs(videos_json: list[dict] | None) -> list[dict]:
    """Deduplicate and format video references from a JSON aggregate."""
    videos: list[dict[str, object]] = []
    seen = set()
    if not videos_json:
        return videos
    for v in videos_json:
        vid = v.get("video_id")
        if vid and vid not in seen:
            seen.add(vid)
            ts = v.get("timestamp_seconds")
            deep_url = f"https://www.youtube.com/watch?v={vid}"
            if ts is not None and ts >= 0:
                deep_url += f"&t={ts}s"
            videos.append(
                {
                    "video_id": vid,
                    "channel_name": v.get("channel_name", ""),
                    "timestamp_seconds": ts,
                    "deep_url": deep_url,
                }
            )
    return videos


def _flatten_facts(all_facts: list | None) -> list[str]:
    """Flatten and deduplicate nested fact arrays."""
    unique = set()
    if not all_facts:
        return []
    for fact_list in all_facts:
        if isinstance(fact_list, list):
            for fact in fact_list:
                if isinstance(fact, str) and fact.strip():
                    unique.add(fact.strip())
    return sorted(unique)


def _find_nearest_an_sites_batch(
    db: Session,
    items: list[dict],
    max_km: float = 10.0,
) -> dict[str, dict]:
    """Find closest AN Originals site within max_km for each item with coords.

    Returns dict mapping item_id -> {"name": ..., "distance_km": ...}.
    Uses a single query with a VALUES list + LATERAL JOIN.
    """
    coords = [
        (it["id"], it["lat"], it["lon"])
        for it in items
        if it.get("lat") is not None and it.get("lon") is not None
    ]
    if not coords:
        return {}

    # Build parameterized VALUES rows: (:idx_0, :lat_0, :lon_0), ...
    value_fragments = []
    params: dict = {"radius": max_km * 1000}
    for i, (_, lat, lon) in enumerate(coords):
        value_fragments.append(f"(:idx_{i}, :lat_{i}, :lon_{i})")
        params[f"idx_{i}"] = i
        params[f"lat_{i}"] = float(lat)
        params[f"lon_{i}"] = float(lon)

    values_clause = ", ".join(value_fragments)

    rows = db.execute(
        text(f"""
        WITH candidates(idx, clat, clon) AS (
            VALUES {values_clause}
        )
        SELECT DISTINCT ON (c.idx)
            c.idx,
            us.id::text AS an_site_id,
            us.name,
            ST_Distance(us.geom::geography, ST_SetSRID(ST_MakePoint(c.clon,c.clat),4326)::geography)/1000 AS dist_km
        FROM candidates c JOIN unified_sites us ON us.source_id='ancient_nerds'
         AND ST_DWithin(us.geom::geography, ST_SetSRID(ST_MakePoint(c.clon,c.clat),4326)::geography,:radius)
         AND {not_retired("us")}
        ORDER BY c.idx, dist_km, us.id
    """),
        params,
    ).fetchall()

    result: dict[str, dict] = {}
    for row in rows:
        item_id = coords[row.idx][0]
        if item_id not in result:  # DISTINCT ON handles this, but be safe
            result[item_id] = {
                "site_id": row.an_site_id,
                "name": row.name,
                "distance_km": round(row.dist_km, 1),
            }
    return result


# Even after approval this table holds the contributor's original text. Only
# the published community site contains the founder's corrections.
_PUBLIC_RADAR = """uc.source = 'lyra' AND uc.enrichment_status IN ('enriched', 'promoted')
AND uc.status IS DISTINCT FROM 'rejected'
AND NOT EXISTS (SELECT FROM site_proposals denied WHERE denied.contribution_id=uc.id AND denied.status='rejected')
AND (uc.enrichment_status='enriched' OR EXISTS (
    SELECT FROM radar_visible_sites s WHERE s.id=uc.promoted_site_id
))"""
_HOLD = "EXISTS (SELECT FROM radar_location_holds h WHERE h.contribution_id=uc.id AND h.resolved_at IS NULL)"


def _prepare_radar_read(db: Session) -> None:
    # PostgreSQL overestimates the expanded visibility views and spends seconds
    # compiling plans for small feeds. Keep the change local to this transaction.
    db.execute(text("SET LOCAL jit = off"))


@router.get("/map")
def get_radar_map_data(db: Session = Depends(get_db)):
    """Lightweight endpoint for map pins — just coords + display fields."""
    cache_key = "radar:public:map:v2:" + current_revision(db)
    cached = cache_get(cache_key)
    if cached:
        return cached

    _prepare_radar_read(db)
    rows = db.execute(
        text(f"""
        SELECT uc.id::text, uc.source, COALESCE(pub.name,uc.corrected_name, uc.name) AS display_name,
               COALESCE(uc.enrichment_status, 'pending') AS enrichment_status,
               COALESCE(pub.country,uc.country) AS country, COALESCE(pub.site_type,uc.site_type) AS site_type,
               COALESCE(pub.period_name,uc.period_name) AS period_name,COALESCE(pub.period_start,uc.period_start) AS period_start,
               COALESCE(pub.lat,uc.lat) AS lat,COALESCE(pub.lon,uc.lon) AS lon,
               COALESCE(pub.description,uc.description) AS description, uc.wikipedia_url, uc.thumbnail_url, uc.wikidata_id,
               {_score_sql("uc")} AS enrichment_score,
               uc.mention_count, {_HOLD} AS location_hold
        FROM user_contributions uc LEFT JOIN radar_visible_sites pub ON pub.id=uc.promoted_site_id
        WHERE {_PUBLIC_RADAR}
          AND COALESCE(uc.enrichment_status, 'pending') NOT IN ('matched', 'not_a_site', 'failed')
          AND (pub.id IS NOT NULL OR (uc.lat IS NOT NULL AND uc.lon IS NOT NULL))
        LIMIT 5000
    """)
    ).fetchall()

    result = []
    for row in rows:
        item = dict(row._mapping)
        if public_position(item)[0] is not None:
            item.pop("location_hold", None)
            result.append(item)
    cache_set(cache_key, result, ttl=CACHE_TTL)
    return result


_VISIBLE_CLAUSE = (
    "COALESCE(uc.enrichment_status, 'pending') NOT IN ('failed', 'not_a_site', 'matched')"
)

_STATUS_CLAUSES = {
    "all": _VISIBLE_CLAUSE,
    "enriched": "uc.enrichment_status = 'enriched'",
    "added": "uc.enrichment_status = 'promoted'",
    "rejected": "uc.enrichment_status IN ('rejected', 'dismissed')",
}


def _build_radar_query(
    status_clause: str,
    order_clause: str,
    single_id: bool = False,
    *,
    founder: bool = False,
    summary: bool = False,
) -> str:
    """The one radar item query. /list pages it; /item/{id} fetches one row.

    Both need identical fields — a dot on the map that renders a different
    shape of card than the list is how the two panes drift apart.
    """
    id_filter = "AND uc.id = CAST(:contribution_id AS uuid)" if single_id else ""
    pagination = "" if single_id or summary else "LIMIT :limit OFFSET :offset"
    sources = "uc.source IN ('lyra', 'user')" if founder else _PUBLIC_RADAR
    details = """jsonb_agg(DISTINCT jsonb_build_object(
        'video_id',ni.video_id, 'channel_name',nc.name, 'timestamp_seconds',ni.timestamp_seconds,
        'news_id',ni.id, 'published_at',nv.published_at, 'facts',ni.facts,'site_id',ni.site_id,
        'verified',radar_citable(ni)
          AND EXISTS (SELECT FROM radar_visible_sites approved WHERE approved.id=ni.site_id)
    )) AS videos, jsonb_agg(ni.facts) FILTER (WHERE ni.facts IS NOT NULL) AS all_facts"""
    if summary:
        details = "NULL AS videos, NULL AS all_facts"

    # Project badges only. The index never fetches the JSON review, reasoning,
    # source URLs or bulk research text from the enrichment record.
    def populated(path: str) -> str:
        return f"""(uc.enrichment_data #> '{{{path}}}')
            NOT IN ('null'::jsonb, 'false'::jsonb, '0'::jsonb, '""'::jsonb, '[]'::jsonb, '{{}}'::jsonb)"""

    # Legacy contribution links and pages must use the final, approved fields.
    def field(name):
        if founder or summary:
            return f"uc.{name}"
        return f"CASE WHEN approved.id IS NULL THEN uc.{name} ELSE approved.{name} END AS {name}"

    return f"""
        WITH contrib AS (
            SELECT
                uc.id,
                uc.promoted_site_id, {RADAR_VERSION if founder else "NULL"} AS review_version,
                {_HOLD} AS location_hold,
                uc.source,
                {"NULL AS source_url" if summary else "uc.source_url"},
                uc.name,
                {"uc.corrected_name" if founder or summary else "COALESCE(approved.name,uc.corrected_name) AS corrected_name"},
                uc.enrichment_status,
                uc.status AS submission_status,
                uc.mention_count,
                {field("country")},
                {field("site_type")},
                {field("period_name")},
                {field("period_start")},
                {field("period_end")},
                {field("thumbnail_url")},
                uc.wikipedia_url,
                {"NULL AS enrichment_data" if summary else "uc.enrichment_data"},
                NULLIF(trim(uc.enrichment_data->>'speculative_tag'), '') AS risk_tag,
                uc.enrichment_data #>> '{{identification,confidence}}' AS confidence,
                array_remove(ARRAY[
                    CASE WHEN {populated("wikidata")} OR uc.wikidata_id IS NOT NULL THEN 'wikidata' END,
                    CASE WHEN {populated("wikidata,wikipedia")} THEN 'wikipedia' END,
                    CASE WHEN {populated("research")} THEN 'ai_research' END,
                    CASE WHEN {populated("db_match")} THEN 'db_match' END
                ], NULL) AS data_sources,
                uc.created_at,
                {field("lat")},
                {field("lon")},
                {"left(uc.description, 280) AS description" if summary else field("description")},
                uc.wikidata_id,
                {_score_sql("uc")} AS computed_score
            FROM user_contributions uc
            {"" if founder or summary else "LEFT JOIN radar_visible_sites approved ON approved.id=uc.promoted_site_id"}
            WHERE {sources}
              AND {status_clause}
              AND COALESCE(uc.mention_count,0) >= :min_mentions
              {id_filter}
        ),
        -- Match on the raw name AND the AI-corrected one. The pipeline keys
        -- contributions on normalize_name(corrected_name or name)
        -- (site_matcher.py:_upsert_lyra_suggestion), so joining on the name
        -- alone left 25 cards with no videos, facts, screenshot or
        -- last_mentioned even though their news items existed. One row per
        -- (card, key) so the join below is an equality - a hash join. The
        -- old `... IN (<raw>, <corrected>)` planned as a nested loop over
        -- every card x every news item: 1.57 M comparisons, 2.0 of the 2.3 s
        -- a cold /radar/list took (EXPLAIN ANALYZE on prod, 2026-09-24).
        -- UNION, not UNION ALL: a name equal to its correction is one key,
        -- so that card's news items still count once.
        contrib_keys AS (
            SELECT id, lower(trim(name)) AS name_key FROM contrib
            UNION
            SELECT id, lower(trim(COALESCE(corrected_name, name))) FROM contrib
        ),
        proposal_aliases AS (
            SELECT DISTINCT ON (p.contribution_id) p.contribution_id, p.aliases
            FROM site_proposals p JOIN contrib ac ON ac.id=p.contribution_id
            WHERE p.status IN ('new','needs_decision')
            ORDER BY p.contribution_id, p.id
        ),
        -- Historical name matches can warn even if an old story belongs to
        -- another site. Only a flag crosses this boundary, never evidence.
        speculative_hints AS (
            SELECT DISTINCT ck.id
            FROM contrib_keys ck
            JOIN news_items flagged ON lower(trim(flagged.site_name_extracted)) = ck.name_key
            WHERE flagged.speculative_tag IS NOT NULL OR flagged.news_category='speculative'
        ),
        name_owners AS (
            SELECT id,lower(trim(name)) AS name_key FROM user_contributions WHERE source='lyra'
            UNION
            SELECT id,lower(trim(corrected_name)) FROM user_contributions WHERE source='lyra' AND corrected_name IS NOT NULL
        ),
        -- A legacy name join is just an unconfirmed hint. Never attach an
        -- ambiguous mention to two namesakes or override an explicit link.
        explicit_links AS (
            SELECT x.id, j.v::integer AS news_id
            FROM user_contributions x CROSS JOIN LATERAL jsonb_array_elements_text(
                CASE WHEN jsonb_typeof(x.enrichment_data->'news_item_ids')='array'
                     THEN x.enrichment_data->'news_item_ids' ELSE '[]'::jsonb END
            ) AS j(v) WHERE j.v ~ '^[1-9][0-9]{{0,8}}$' AND x.source='lyra'
        ),
        links AS (
            SELECT ck.id, ni.id AS news_id
            FROM contrib_keys ck
            JOIN news_items ni ON lower(trim(ni.site_name_extracted)) = ck.name_key
            JOIN contrib owner ON owner.id=ck.id
            WHERE owner.source='lyra' AND ni.site_id IS NULL
              AND ni.speculative_tag IS NULL AND ni.news_category IS DISTINCT FROM 'speculative'
              AND NOT EXISTS (SELECT FROM name_owners o WHERE o.name_key=ck.name_key AND o.id<>ck.id)
              AND NOT EXISTS (SELECT FROM explicit_links x WHERE x.news_id=ni.id)
            UNION
            SELECT c.id, n.id FROM contrib c JOIN news_items n ON n.site_id=c.promoted_site_id
            UNION
            SELECT x.id, x.news_id FROM explicit_links x
            JOIN contrib wanted ON wanted.id=x.id
            JOIN news_items n ON n.id=x.news_id
            WHERE (n.site_id IS NULL OR EXISTS (SELECT FROM unified_sites ext WHERE ext.id=n.site_id
                AND {not_retired("ext")} AND ext.source_id NOT IN ('ancient_nerds','lyra','ancient_nerds_community'))) AND NOT EXISTS (
                SELECT FROM explicit_links alt WHERE alt.news_id=x.news_id AND alt.id<>x.id
            )
        ),
        video_agg AS (
            SELECT
                ck.id AS contrib_id,
                {details},
                COUNT(DISTINCT ni.video_id) AS unique_videos,
                COUNT(DISTINCT nc.id) AS unique_channels,
                MAX(ni.created_at) AS last_mentioned,
                (ARRAY_AGG(ni.screenshot_url ORDER BY ni.created_at DESC) FILTER (WHERE ni.screenshot_url IS NOT NULL))[1] AS latest_screenshot_url,
                AVG(ni.significance) FILTER (WHERE ni.significance IS NOT NULL) AS avg_significance,
                MODE() WITHIN GROUP (ORDER BY ni.news_category) FILTER (WHERE ni.news_category IS NOT NULL) AS top_news_category,
                BOOL_OR(ni.speculative_tag IS NOT NULL OR ni.news_category='speculative') AS is_speculative,
                (ARRAY_AGG(ni.speculative_tag) FILTER (WHERE ni.speculative_tag IS NOT NULL))[1] AS speculative_tag
            FROM links ck
            JOIN news_items ni ON ni.id=ck.news_id
            JOIN news_videos nv ON nv.id = ni.video_id
            JOIN news_channels nc ON nc.id = nv.channel_id
            {"" if founder else "WHERE ni.post_text IS NOT NULL AND ni.significance >= 2 AND ni.news_category IS DISTINCT FROM 'unverified'"}
            GROUP BY ck.id
            -- No HAVING here: a predicate inside this CTE cannot filter the
            -- outer LEFT JOIN, it only deletes the group, which silently
            -- stripped the evidence off every non-matching card while the row
            -- count stayed at 553. The filters live in the outer WHERE now.
        )
        SELECT
            COUNT(*) OVER() AS _total_count,
            c.id::text,
            c.source,
            c.review_version, c.promoted_site_id::text AS site_id, c.location_hold, c.created_at,
            c.submission_status,
            c.source_url,
            COALESCE(c.corrected_name, c.name) AS display_name,
            CASE WHEN c.corrected_name IS NOT NULL AND c.corrected_name != c.name
                 THEN c.name ELSE NULL END AS original_name,
            COALESCE(c.enrichment_status, 'pending') AS enrichment_status,
            c.computed_score,
            c.country,
            c.site_type,
            c.period_name,
            c.period_start,
            c.period_end,
            c.thumbnail_url,
            c.wikipedia_url,
            c.lat,
            c.lon,
            c.description,
            c.wikidata_id,
            c.enrichment_data, c.confidence, c.data_sources,
            pa.aliases,
            COALESCE(va.unique_videos, 0) AS unique_videos,
            COALESCE(va.unique_channels, 0) AS unique_channels,
            c.mention_count,
            va.last_mentioned,
            va.videos,
            va.all_facts,
            va.latest_screenshot_url,
            va.avg_significance,
            va.top_news_category,
            (COALESCE(va.is_speculative, false) OR c.risk_tag IS NOT NULL OR hint.id IS NOT NULL) AS is_speculative,
            COALESCE(va.speculative_tag, c.risk_tag) AS speculative_tag
        FROM contrib c
        LEFT JOIN proposal_aliases pa ON pa.contribution_id=c.id
        LEFT JOIN speculative_hints hint ON hint.id=c.id
        LEFT JOIN video_agg va ON va.contrib_id = c.id
        WHERE (:news_category = 'all' OR va.top_news_category = :news_category)
          AND (:hide_speculative = false OR (COALESCE(va.is_speculative, false) = false
              AND c.risk_tag IS NULL AND hint.id IS NULL))
        ORDER BY {order_clause}
        {pagination}
    """


def _row_to_item(row, *, founder=False) -> dict:
    enrichment_status = row.enrichment_status
    lat, lon, conflict = public_position(row._mapping)
    if founder:
        lat, lon = row.lat, row.lon

    rejection_reason = None
    if enrichment_status == "rejected" and row.enrichment_data:
        rejected = row.enrichment_data.get("rejected_match", {})
        if rejected.get("reason") == "country_mismatch":
            rejection_reason = (
                f'Matched to "{rejected.get("site_name", "?")}" '
                f"({rejected.get('site_country', '?')}), "
                f"but video context indicates {rejected.get('contribution_country', '?')}"
            )

    period_name = row.period_name
    if row.period_start is not None:
        period_name = categorize_period(row.period_start)

    ai_reasoning = None
    external_sources = []
    if row.enrichment_data and isinstance(row.enrichment_data, dict):
        external_sources = row.enrichment_data.get("external_sources", [])
        ident = row.enrichment_data.get("identification", {})
        if isinstance(ident, dict):
            ai_reasoning = ident.get("reasoning")

    # Derive commons_url from enrichment data
    commons_url = None
    if row.enrichment_data and isinstance(row.enrichment_data, dict):
        wd = row.enrichment_data.get("wikidata", {})
        if isinstance(wd, dict):
            cc = wd.get("commons_category")
            if cc:
                commons_url = f"https://commons.wikimedia.org/wiki/Category:{cc.replace(' ', '_')}"
            elif wd.get("thumbnail_url"):
                thumb = wd["thumbnail_url"]
                # Extract filename from Wikimedia Commons thumbnail URL
                # Format: .../thumb/a/ab/Filename.jpg/300px-Filename.jpg
                parts = thumb.split("/")
                if len(parts) >= 2:
                    # The filename is the second-to-last path segment
                    commons_url = f"https://commons.wikimedia.org/wiki/File:{parts[-2]}"

    return {
        "id": row.id,
        **card_fields(row),
        "display_name": row.display_name,
        "original_name": row.original_name,
        "enrichment_status": enrichment_status,
        "enrichment_score": row.computed_score,
        "rejection_reason": rejection_reason,
        "country": row.country,
        "site_type": row.site_type,
        "period_name": period_name,
        "period_start": row.period_start,
        "period_end": row.period_end,
        "ai_reasoning": ai_reasoning if founder else None,
        "lat": lat,
        "lon": lon,
        "location_conflict": conflict,
        **(
            {
                "review_version": row.review_version,
                "source_review_eligible": bool(
                    row.source == "lyra"
                    and row.submission_status == "pending"
                    and not conflict
                    and not row.is_speculative
                    and row.enrichment_status == "enriched"
                    and news_item_ids(row.enrichment_data or {})
                    and not _identity_blocked(row.enrichment_data or {})
                ),
                "reviewed_sources": (row.enrichment_data or {}).get("verified_sources", []),
            }
            if founder
            else {}
        ),
        "site_id": row.site_id,
        "evidence": evidence_refs(row.videos),
        "description": row.description,
        "mention_count": row.mention_count,
        "facts": _flatten_facts(row.all_facts),
        "videos": _build_video_refs(row.videos),
        "unique_videos": row.unique_videos,
        "unique_channels": row.unique_channels,
        "last_mentioned": row.last_mentioned.isoformat() if row.last_mentioned else None,
        "external_sources": external_sources if founder else [],
        "commons_url": commons_url,
        "nearby_an_site": None,
    }
    # No `suggestions`/`best_match`: those were computed for status
    # 'pending'/'enriching' only, and nothing ever holds those statuses —
    # match and identify run in the same hourly cycle, so a contribution
    # goes straight to a terminal status. The frontend blocks that rendered
    # them are gone too.


def _attach_nearby(db: Session, items: list[dict]) -> list[dict]:
    nearby_map = _find_nearest_an_sites_batch(db, items)
    for item in items:
        if item["id"] in nearby_map:
            item["nearby_an_site"] = nearby_map[item["id"]]
    return items


@router.get("/list")
def get_radar(
    req: Request,
    http_response: Response,
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=100),
    # Default 0: mention_count is now derived from news_items, so a candidate
    # whose evidence sits under a different spelling legitimately has 0. A
    # floor of 1 would hide it entirely.
    min_mentions: int = Query(0, ge=0),
    sort_by: str = Query("score", pattern="^(score|mentions|recency)$"),
    status: str = Query("enriched", pattern="^(all|enriched|added|rejected)$"),
    news_category: str = Query("all"),
    hide_speculative: bool = Query(False),
    db: Session = Depends(get_db),
    user: DiscordUser | None = Depends(get_optional_user),
):
    """Page through radar candidates.

    Defaults to `enriched` — the items that are actually awaiting a decision.
    Under the old `all` default, 132 of 553 cards were already-handled
    (rejected/dismissed/promoted) work, and promotion raises an item's score,
    so approved cards floated back to the top of the queue.
    """
    if not _radar_limiter.check(get_client_ip(req)):
        raise HTTPException(status_code=429, detail="Too many requests")
    cache_key = (
        f"radar:public:list:{page}:{page_size}:{min_mentions}:{sort_by}:{status}"
        f":{news_category}:{hide_speculative}"
    )
    founder = bool(user and FOUNDER_ROLE_ID in (user.roles or []))
    http_response.headers["Vary"] = "Authorization"
    if founder:
        http_response.headers["Cache-Control"] = "private, no-store"
    else:
        cache_key += ":v3:" + current_revision(db)
        cached = cache_get(cache_key)
        if cached:
            return cached

    offset = (page - 1) * page_size

    if sort_by == "mentions":
        order_clause = "c.mention_count DESC, c.id"
    elif sort_by == "recency":
        order_clause = "va.last_mentioned DESC NULLS LAST, c.mention_count DESC, c.id"
    else:
        order_clause = "c.computed_score DESC, c.mention_count DESC, c.id"

    if founder and status == "enriched":
        order_clause = "(c.source = 'user') DESC, " + order_clause
    _prepare_radar_read(db)
    contrib_rows = db.execute(
        text(_build_radar_query(_STATUS_CLAUSES[status], order_clause, founder=founder)),
        {
            "min_mentions": min_mentions,
            "news_category": news_category,
            "hide_speculative": hide_speculative,
            "limit": page_size,
            "offset": offset,
        },
    ).fetchall()

    total_count = contrib_rows[0]._total_count if contrib_rows else 0
    page_items = _attach_nearby(db, [_row_to_item(row, founder=founder) for row in contrib_rows])
    if founder:
        for item, row in zip(page_items, contrib_rows, strict=True):
            if row.source == "user":
                item["submission_source"] = row.source_url

    response = {
        "items": page_items,
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "has_more": offset + len(page_items) < total_count,
    }

    if not founder:
        cache_set(cache_key, response, ttl=CACHE_TTL)
    return response


@router.get("/item/{contribution_id}")
def get_radar_item(
    contribution_id: str,
    response: Response,
    db: Session = Depends(get_db),
    user: DiscordUser | None = Depends(get_optional_user),
):
    """One radar candidate, in the same shape /list returns.

    The map loads every candidate with coordinates while the list holds one
    page, so clicking a dot used to hit a card that was not in the DOM and do
    nothing at all — silently, for 412 of 436 dots on first load.
    """
    _require_uuid(contribution_id, 404, "Contribution not found")
    founder = bool(user and FOUNDER_ROLE_ID in (user.roles or []))
    response.headers["Vary"] = "Authorization"
    response.headers["Cache-Control"] = "private, no-store"
    _prepare_radar_read(db)
    row = db.execute(
        text(_build_radar_query(_VISIBLE_CLAUSE, "c.id", single_id=True, founder=founder)),
        {
            "contribution_id": contribution_id,
            "min_mentions": 0,
            "news_category": "all",
            "hide_speculative": False,
        },
    ).fetchone()
    if not row:
        items = public_sites(db, contribution_id)
        if not items:
            raise HTTPException(status_code=404, detail="Contribution not found")
        return published_item(items[0])
    item = _row_to_item(row, founder=founder)
    if founder and row.source == "user":
        item["submission_source"] = row.source_url
    return _attach_nearby(db, [item])[0]


@router.get("/revision")
def get_revision(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return {
        "revision": current_revision(db),
        "globe_enabled": os.environ.get("RADAR_GLOBE_ENABLED") != "0",
    }


@router.get("/index")
def get_index(response: Response, db: Session = Depends(get_db)):
    """Public cards in two batches. Only full details and evidence need a separate request."""
    version = get_revision(response, db)["revision"]
    key = f"radar:public:index:v3:{version}"
    cached = cache_get(key)
    if cached:
        return cached
    _prepare_radar_read(db)
    rows = db.execute(
        text(_build_radar_query(_STATUS_CLAUSES["enriched"], "c.id", summary=True)),
        {"min_mentions": 0, "news_category": "all", "hide_speculative": False},
    ).fetchall()
    result = {"revision": version, "items": summaries(rows, public_sites(db))}
    cache_set(key, result, ttl=CACHE_TTL)
    return result


@router.get("/globe")
def get_globe(response: Response, db: Session = Depends(get_db)):
    state = get_revision(response, db)
    if state["globe_enabled"]:
        _prepare_radar_read(db)
        sites = public_sites(db, globe=True)
    else:
        sites = []
    return {**state, "sites": sites, "updated_at": datetime.now(UTC).isoformat()}


@router.get("/sites/{site_id}/evidence")
def site_evidence(site_id: str, response: Response, db: Session = Depends(get_db)):
    _require_uuid(site_id, 404, "Site not found")
    version = get_revision(response, db)["revision"]
    _prepare_radar_read(db)
    sites = public_sites(db, site_id)
    return {
        "revision": version,
        "published_at": sites[0]["published_at"] if sites else None,
        "evidence": evidence_refs(sites[0]["evidence"]) if sites else [],
    }


REVIEW_SQL = f"""
WITH cases AS (
    SELECT p.id::text, 'proposal' AS kind, p.name, p.status, p.country, p.lat,p.lon,
        array_remove(coalesce(p.aliases,ARRAY[]::text[]) || ARRAY[p.resolved_label,c.name,c.corrected_name],NULL) AS aliases,
        coalesce(p.wikidata_qid,c.wikidata_id) AS wikidata_id,p.evidence_count,p.first_seen_at AS created_at,
        (p.site_type IS NOT NULL AND length(p.description)>=50) AS core_fields,
        p.contribution_id,{PROPOSAL_VERSION} AS review_version,
        coalesce(c.enrichment_data ?| ARRAY['identity_conflict','ambiguous','duplicate_suspected'],false) AS blocked
    FROM site_proposals p LEFT JOIN user_contributions c ON c.id=p.contribution_id
    WHERE p.place_class='site'
    UNION ALL
    SELECT c.id::text,'radar',COALESCE(c.corrected_name,c.name),c.enrichment_status,c.country,c.lat,c.lon,
        ARRAY[c.name],c.wikidata_id,c.mention_count,c.created_at,
        (c.site_type IS NOT NULL AND length(c.description)>=50),c.id,c.xmin::text,
        coalesce(c.enrichment_data ?| ARRAY['identity_conflict','ambiguous','duplicate_suspected'],false)
    FROM user_contributions c
    WHERE c.source IN ('lyra','user') AND c.enrichment_status IN ('enriched','promoted','rejected','dismissed')
      AND NOT EXISTS (SELECT FROM site_proposals p WHERE p.contribution_id=c.id AND p.place_class='site')
)
SELECT cases.*,h.contribution_id IS NOT NULL AS location_hold
FROM cases LEFT JOIN radar_location_holds h ON h.contribution_id=cases.contribution_id AND h.resolved_at IS NULL
ORDER BY cases.created_at, cases.id
"""


@router.get("/review-index")
def get_review_index(
    response: Response, db: Session = Depends(get_db), _user: DiscordUser = Depends(require_founder)
):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Authorization"
    _prepare_radar_read(db)
    items = [dict(row._mapping) for row in db.execute(text(REVIEW_SQL)).fetchall()]
    related: dict[str, set[str]] = {}
    for group in duplicate_groups(items):
        for key in group:
            related.setdefault(key, set()).update(group - {key})
    for item in items:
        lat, _, conflict = public_position(item)
        item["related"] = sorted(related.get(item["id"], []))
        item["conflict"] = conflict
        item["ready"] = bool(
            item["status"] in ("new", "enriched")
            and not item.get("blocked")
            and item.get("core_fields")
            and item.get("evidence_count")
            and item.get("country")
            and lat is not None
            and not item["related"]
        )
    return {"items": items}


def check_version(row, version):
    if row._mapping.get("review_version") is not None and row._mapping["review_version"] != version:
        raise HTTPException(409, "The reviewed version changed. Reload this case.")


@router.get("/stats")
def get_radar_stats(db: Session = Depends(get_db)):
    """
    Get summary stats for the radar page header.
    """
    cache_key = "radar:public:stats:v2:" + current_revision(db)
    cached = cache_get(cache_key)
    if cached:
        return cached

    stats_query = text(f"""
        SELECT
            COUNT(*) FILTER (
                WHERE COALESCE(enrichment_status, 'pending') NOT IN ('failed', 'not_a_site', 'matched')
            ) AS total_radar,
            -- 'enriched' only. Counting promoted rows here too meant every
            -- approval incremented both this number and `added`, so the header
            -- read as if the queue had not shrunk.
            COUNT(*) FILTER (
                WHERE enrichment_status = 'enriched'
            ) AS enriched_count,
            COUNT(*) FILTER (
                WHERE enrichment_status IN ('rejected', 'dismissed')
            ) AS rejected_count,
            COUNT(*) FILTER (
                WHERE enrichment_status = 'promoted'
            ) AS added_count
        FROM user_contributions uc
        WHERE {_PUBLIC_RADAR}
    """)

    _prepare_radar_read(db)
    row = db.execute(stats_query).fetchone()

    # The curated set, not all 1.76M unified_sites. This number is the thing a
    # radar candidate is measured against — quoting the bulk-import total made
    # the queue look pointless next to it.
    sites_known = (
        db.execute(
            text(
                "SELECT COUNT(*) FROM unified_sites WHERE source_id = 'ancient_nerds' AND "
                + not_retired()
            )
        ).scalar()
        or 0
    )

    response = {
        "total_radar": (row.total_radar or 0) if row else 0,
        "enriched_count": (row.enriched_count or 0) if row else 0,
        "rejected_count": (row.rejected_count or 0) if row else 0,
        "added_count": (row.added_count or 0) if row else 0,
        "curated_sites": sites_known,
    }

    cache_set(cache_key, response, ttl=CACHE_TTL)
    return response


@router.post("/cache-bust")
def bust_radar_cache(_user: DiscordUser = Depends(require_founder)):
    """Clear radar cache (founders only)."""
    count = cache_delete_pattern("radar:*")
    return {"cleared": count}


class Citation(BaseModel):
    kind: Literal["register", "scholarly", "other"]
    url: HttpUrl
    locator: str = Field(min_length=1, max_length=500)
    origin_id: str = Field(min_length=1, max_length=300)


class SourceReview(BaseModel):
    confirmed: Literal[True]
    sources: list[Citation] = Field(min_length=1, max_length=2)


def _identity_blocked(data):
    return any(
        data.get(k)
        for k in (
            "identity_conflict",
            "ambiguous",
            "duplicate_suspected",
            "rejected_match",
            "location_conflict",
            "speculative_tag",
        )
    )


@router.post("/{contribution_id}/sources")
def review_sources(
    contribution_id: str,
    body: SourceReview,
    review_version: str,
    user: DiscordUser = Depends(require_founder),
    db: Session = Depends(get_db),
):
    """Attest the specific sources reviewed. The hourly worker rechecks every gate."""
    _require_uuid(contribution_id, 404, "Contribution not found")
    lock_review(db)
    row = db.execute(text(LOCK_CANDIDATE), {"id": contribution_id}).fetchone()
    if not row:
        raise HTTPException(404, "Contribution not found")
    check_version(row, review_version)
    item = dict(row._mapping)
    data = dict(item.get("enrichment_data") or {})
    if (
        item.get("source") != "lyra"
        or item.get("status") != "pending"
        or item.get("enrichment_status") != "enriched"
        or item.get("promoted_site_id")
        or not news_item_ids(data)
        or _identity_blocked(data)
    ):
        raise HTTPException(409, "This case requires individual review.")
    position_guard(db, item, contribution_id)
    version = review_fingerprint(item)
    reviewed_at = datetime.now(UTC).isoformat()
    citations = [
        dict(
            c.model_dump(mode="json"),
            verified=True,
            reliable=True,
            verified_by=user.username,
            reviewed_at=reviewed_at,
            review_fingerprint=version,
        )
        for c in body.sources
    ]
    if data.get("verified_sources"):
        data.setdefault("verified_sources_history", []).append(data["verified_sources"])
    data["verified_sources"] = citations
    if not sources_verified({**item, "enrichment_data": data}):
        raise HTTPException(
            422,
            "Use one scholarly or register entry, or two independent sources with specific locators.",
        )
    db.execute(
        text("UPDATE user_contributions SET enrichment_data=CAST(:data AS jsonb) WHERE id=:id"),
        {"data": json.dumps(data), "id": contribution_id},
    )
    db.commit()
    cache_delete_pattern("radar:*")
    return {"success": True}


@router.post("/{contribution_id}/promote")
def promote_to_db(
    contribution_id: str,
    overrides: PromoteOverrides | None = None,
    user: DiscordUser = Depends(require_founder),
    db: Session = Depends(get_db),
    review_version: str | None = None,
):
    """
    Promote an enriched radar item into unified_sites (founders only).

    Requires core fields (coords, country, site_type, description >= 50 chars)
    after applying optional founder overrides. Wikipedia/thumbnail/QID are
    score bonuses, not blockers.
    """
    _require_uuid(contribution_id, 404, "Contribution not found")

    lock_review(db)
    # Fetch the contribution
    row = db.execute(text(LOCK_CANDIDATE), {"id": contribution_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Contribution not found")
    check_version(row, review_version)

    item = dict(row._mapping)

    # Must be enriched
    if item.get("enrichment_status") != "enriched":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot promote: status is '{item.get('enrichment_status')}', expected 'enriched'",
        )

    # Must not already be promoted
    if item.get("promoted_site_id") is not None:
        raise HTTPException(status_code=409, detail="Already promoted")

    override_dict = overrides.model_dump(exclude_none=True) if overrides else {}
    effective = _apply_overrides(item, override_dict)

    missing = _missing_core_fields(effective)
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Missing core fields: {', '.join(missing)}",
                "missing": missing,
            },
        )

    display_name = override_dict.get("name") or effective.get("corrected_name") or effective["name"]

    # Determine source_id for the new unified_sites row
    source_id = "lyra" if effective.get("source") == "lyra" else "ancient_nerds_community"

    # Compute period_name from period_start if available
    period_name = effective.get("period_name")
    if effective.get("period_start") is not None:
        period_name = categorize_period(effective["period_start"])

    if source_id == "lyra":
        position_guard(db, effective, contribution_id)
    new_site_id = insert_promoted_site(
        db,
        name=display_name,
        lat=effective["lat"],
        lon=effective["lon"],
        site_type=effective.get("site_type"),
        period_start=effective.get("period_start"),
        period_end=effective.get("period_end"),
        period_name=period_name,
        country=effective.get("country"),
        description=effective.get("description"),
        thumbnail_url=effective.get("thumbnail_url"),
        source_url=effective.get("source_url")
        if effective.get("source") == "user"
        else effective.get("wikipedia_url"),
        source_id=source_id,
        source_record_id=str(item["id"]),
        edited_by="radar_promote",
    )

    mirror_review(db, contribution_id, "approved", user, new_site_id)
    # UPDATE the contribution: status + audit entry (overrides recorded, not applied)
    enrichment_data = dict(item.get("enrichment_data") or {})
    enrichment_data["review"] = _review_entry(
        "promote", user.username, overrides=override_dict, site_id=str(new_site_id)
    )
    db.execute(
        text("""
        UPDATE user_contributions
        SET enrichment_status = 'promoted', promoted_site_id = :site_id,
            status = CASE WHEN source = 'user' THEN 'approved' ELSE status END,
            enrichment_data = CAST(:ed AS JSONB)
        WHERE id = :id
    """),
        {"site_id": new_site_id, "id": contribution_id, "ed": json.dumps(enrichment_data)},
    )

    db.commit()

    # Bust caches
    cache_delete_pattern("radar:*")
    cache_delete_pattern("sites:*")
    cache_delete_pattern("api:sources:*")
    cache_delete_pattern("search:*")

    return {"success": True, "site_id": str(new_site_id)}


@router.post("/{contribution_id}/dismiss")
def dismiss_contribution(
    contribution_id: str,
    user: DiscordUser = Depends(require_founder),
    db: Session = Depends(get_db),
    review_version: str | None = None,
):
    """
    Founder-reject a radar candidate (founders only).

    Uses status 'dismissed' (NOT 'rejected') — the enrichment pipeline
    re-processes 'rejected' rows each cycle, which would resurrect the card.
    'dismissed' is excluded from the pipeline work query.
    """
    _require_uuid(contribution_id, 404, "Contribution not found")
    lock_review(db)
    row = db.execute(text(LOCK_CANDIDATE), {"id": contribution_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Contribution not found")
    check_version(row, review_version)

    if row.enrichment_status != "enriched":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot dismiss: status is '{row.enrichment_status}', expected 'enriched'",
        )

    enrichment_data = dict(row.enrichment_data or {})
    mirror_review(db, contribution_id, "rejected", user)
    enrichment_data["review"] = _review_entry("dismiss", user.username)
    db.execute(
        text("""
        UPDATE user_contributions
        SET enrichment_status = 'dismissed', enrichment_data = CAST(:ed AS JSONB),
            status = CASE WHEN source = 'user' THEN 'rejected' ELSE status END
        WHERE id = :id
    """),
        {"id": contribution_id, "ed": json.dumps(enrichment_data)},
    )
    db.commit()

    cache_delete_pattern("radar:*")
    return {"success": True}


class MergeRequest(BaseModel):
    site_id: str


@router.post("/{contribution_id}/merge")
def merge_into_site(
    contribution_id: str,
    body: MergeRequest,
    user: DiscordUser = Depends(require_founder),
    db: Session = Depends(get_db),
    review_version: str | None = None,
):
    """
    Merge a radar candidate into an existing unified_sites row (founders only).

    Stores the candidate's name(s) as aliases so future news mentions match
    the existing site directly and this card never regenerates.
    """
    _require_uuid(contribution_id, 404, "Contribution not found")
    _require_uuid(body.site_id, 422, "Invalid site_id format")
    lock_review(db)
    row = db.execute(text(LOCK_CANDIDATE), {"id": contribution_id}).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Contribution not found")
    check_version(row, review_version)

    if row.enrichment_status != "enriched":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot merge: status is '{row.enrichment_status}', expected 'enriched'",
        )

    site = db.execute(
        text("SELECT id, name FROM unified_sites WHERE id = :sid"),
        {"sid": body.site_id},
    ).fetchone()
    if not site:
        raise HTTPException(status_code=404, detail="Target site not found")

    require_no_hold(db, contribution_id)
    mirror_review(db, contribution_id, "merged", user, body.site_id)
    # Store candidate name(s) as aliases (idempotent per normalized name)
    aliases = {row.name}
    if row.corrected_name:
        aliases.add(row.corrected_name)
    for alias in aliases:
        alias_norm = normalize_name(alias)
        if not alias_norm:
            continue
        db.execute(
            text("""
            INSERT INTO unified_site_names (site_id, name, name_normalized, name_type)
            SELECT :site_id, :name, :name_normalized, 'alias'
            WHERE NOT EXISTS (
                SELECT 1 FROM unified_site_names
                WHERE site_id = :site_id AND name_normalized = :name_normalized
            )
        """),
            {"site_id": body.site_id, "name": alias, "name_normalized": alias_norm},
        )

    enrichment_data = dict(row.enrichment_data or {})
    enrichment_data["review"] = _review_entry(
        "merge", user.username, site_id=body.site_id, site_name=site.name
    )
    db.execute(
        text("""
        UPDATE user_contributions
        SET enrichment_status = 'matched', enrichment_data = CAST(:ed AS JSONB),
            status = CASE WHEN source = 'user' THEN 'approved' ELSE status END
        WHERE id = :id
    """),
        {"id": contribution_id, "ed": json.dumps(enrichment_data)},
    )
    db.commit()

    cache_delete_pattern("radar:*")
    return {"success": True, "site_id": body.site_id, "site_name": site.name}
