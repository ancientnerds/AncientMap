"""One publication policy for the visitor feed, deep links and the globe."""

from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from pipeline.lyra.config import VALID_SPECULATIVE_TAGS
from pipeline.lyra.radar_policy import location_conflict, site_name, valid_pair
from pipeline.normalizers.dates import viking_subjects

# Even after approval this table holds the contributor's original text. Only
# the published community site contains the founder's corrections.
PUBLIC_RADAR = """uc.source = 'lyra' AND uc.enrichment_status IN ('enriched', 'promoted')
AND uc.status IS DISTINCT FROM 'rejected'
AND NOT EXISTS (SELECT FROM site_proposals denied WHERE denied.contribution_id=uc.id AND denied.status='rejected')
AND (uc.enrichment_status='enriched' OR EXISTS (
    SELECT FROM radar_visible_sites s WHERE s.id=uc.promoted_site_id
))"""
LOCATION_HOLD = "EXISTS (SELECT FROM radar_location_holds h WHERE h.contribution_id=uc.id AND h.resolved_at IS NULL)"


def approved_field(name: str) -> str:
    """Public contribution fields come from the approved row, including its nulls."""
    return f"CASE WHEN approved.id IS NULL THEN uc.{name} ELSE approved.{name} END AS {name}"


def current_revision(db: Session) -> str:
    return str(db.execute(text("SELECT revision FROM radar_revision")).scalar_one())


def iso(value):
    if not value:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def public_position(item):
    lat, lon = item.get("lat"), item.get("lon")
    conflict = bool(item.get("location_hold") or location_conflict(lat, lon, item.get("country")))
    if conflict or not valid_pair(lat, lon):
        return None, None, conflict
    return lat, lon, False


def evidence_refs(videos):
    by_key: dict[tuple[str, int | None], dict] = {}
    for v in videos or []:
        vid = v.get("video_id")
        if not vid:
            continue
        ts = v.get("timestamp_seconds")
        if type(ts) is not int or ts < 0:
            ts = None
        key = (vid, ts)
        url = "https://www.youtube.com/watch?v=" + quote(vid, safe="")
        if ts is not None:
            url += f"&t={ts}s"
        verified = ts is not None and v.get("verified") is True
        facts = v.get("facts")
        entry = by_key.setdefault(
            key,
            {
                "video_id": vid,
                "channel_name": v.get("channel_name"),
                "timestamp_seconds": ts,
                "verified": False,
                "published_at": iso(v.get("published_at")),
                "facts": [],
                "news_ids": [],
                "event_id": f"{v.get('site_id') or 'hint'}:{vid}:{ts if ts is not None else 'unknown'}",
                "deep_url": url,
            },
        )
        if v.get("news_id") is not None and v["news_id"] not in entry["news_ids"]:
            entry["news_ids"].append(v["news_id"])
        # An unreviewed duplicate must never add facts to an accepted citation.
        if verified and not entry["verified"]:
            entry.update(verified=True, facts=[])
        if verified == entry["verified"] and isinstance(facts, list):
            entry["facts"] = sorted(
                set(entry["facts"]).union(f for f in facts if isinstance(f, str))
            )
    return list(by_key.values())


def public_sites(db, site_id=None, *, globe=False):
    """Select publications and existing originals with new evidence. No historical opt-in."""
    condition = "s.id=CAST(:id AS uuid)" if site_id else "TRUE"
    # Only images from citable references may accompany a published place.
    # The globe does not need the extra join or the card-specific fields.
    media = """
          (array_agg(n.screenshot_url ORDER BY e.first_seen DESC,e.news_id)
             FILTER (WHERE n.screenshot_url IS NOT NULL))[1] AS screenshot_url,
          avg(n.significance) AS avg_significance,"""
    if globe:
        condition += " AND s.source_id='lyra'"
    rows = db.execute(
        text(f"""
      WITH refs AS (
        SELECT e.site_id,max(e.first_seen) AS latest, count(distinct e.video_id) AS videos,
          count(distinct e.channel_id) AS channels,
          (array_agg(e.news_category ORDER BY e.first_seen DESC,e.news_id))[1] AS category,
          {"" if globe else media}
          {"jsonb_agg(to_jsonb(e) || jsonb_build_object('verified',true) ORDER BY e.first_seen DESC,e.news_id)" if site_id else "NULL"} AS evidence
        FROM radar_visible_evidence e
        {"" if globe else "JOIN news_items n ON n.id=e.news_id"}
        {"WHERE e.site_id=CAST(:id AS uuid)" if site_id else ""}
        GROUP BY e.site_id
      )
      SELECT s.*, r.latest,r.videos,r.channels,r.category,r.evidence,
        {"" if globe else "r.screenshot_url,r.avg_significance,"}
        ARRAY(SELECT name FROM unified_site_names WHERE site_id=s.id AND name_type='alias') AS aliases
      FROM radar_visible_sites s LEFT JOIN refs r ON s.id=r.site_id
      WHERE {condition} AND (s.published_at IS NOT NULL OR r.latest IS NOT NULL)
      ORDER BY s.id
    """),
        {"id": site_id},
    ).fetchall()
    return [
        dict(row._mapping)
        for row in rows
        if row.source_id == "ancient_nerds" or public_position(row._mapping)[0] is not None
    ]


def _significance(value):
    return round(float(value), 1) if value is not None else None


def card_fields(row):
    """Public badge and media fields shared by visitor cards and individual details."""
    return {
        "source": row.source,
        "thumbnail_url": row.thumbnail_url,
        "screenshot_url": row.latest_screenshot_url,
        "wikipedia_url": row.wikipedia_url,
        "wikidata_id": row.wikidata_id,
        "is_speculative": row.is_speculative,
        "speculative_tag": row.speculative_tag
        if row.speculative_tag in VALID_SPECULATIVE_TAGS
        else None,
        "top_news_category": row.top_news_category,
        "avg_significance": _significance(row.avg_significance),
        "confidence": row.confidence if row.confidence in ("low", "medium", "high") else None,
        "data_sources": row.data_sources,
    }


def published_item(site):
    published, latest = iso(site["published_at"]), iso(site["latest"])
    site_id = str(site["id"])
    evidence = evidence_refs(site["evidence"])
    return {
        "id": site_id,
        "site_id": site_id,
        "display_name": site["name"],
        "original_name": None,
        "source": site["source_id"],
        "country": site["country"],
        "lat": site["lat"],
        "lon": site["lon"],
        "site_type": site["site_type"],
        "period_name": site["period_name"],
        "period_start": site["period_start"],
        "period_end": site["period_end"],
        "enrichment_status": "promoted",
        "enrichment_score": None,
        "location_conflict": False,
        "aliases": [name for name in site["aliases"] if site_name(name)],
        "is_speculative": False,
        "speculative_tag": None,
        "mention_count": site["videos"] or 0,
        "unique_channels": site["channels"] or 0,
        "unique_videos": site["videos"] or 0,
        "top_news_category": site["category"],
        "source_count": site["videos"] or 0,
        "last_mentioned": latest,
        "first_seen": published or latest,
        "updated_at": max(published or "", latest or ""),
        "event_kind": "new_evidence"
        if latest and (not published or latest > published)
        else "new_place",
        "evidence": evidence,
        "videos": evidence,
        "description": site["description"],
        "thumbnail_url": site["thumbnail_url"],
        "screenshot_url": site["screenshot_url"],
        "avg_significance": _significance(site["avg_significance"]),
        "wikidata_id": None,
        "facts": [],
        "external_sources": [],
        "data_sources": [site["source_id"]],
        "confidence": None,
        "nearby_an_site": None,
        "wikipedia_url": site["source_url"]
        if "wikipedia.org/" in (site["source_url"] or "")
        else None,
    }


def summaries(rows, sites):
    items = []
    for row in rows:
        if row.enrichment_status == "promoted":
            continue  # use the approved name, coordinates and public site ID below
        lat, lon, conflict = public_position(row._mapping)
        first, last = iso(row.created_at), iso(row.last_mentioned)
        items.append(
            {
                "id": row.id,
                **card_fields(row),
                "display_name": row.display_name,
                "original_name": row.original_name,
                "country": row.country,
                "site_type": row.site_type,
                "period_start": row.period_start,
                "period_end": row.period_end,
                "period_name": row.period_name,
                "enrichment_status": row.enrichment_status,
                "enrichment_score": row.computed_score,
                "mention_count": row.mention_count,
                "lat": lat,
                "lon": lon,
                "description": row.description[:280] if row.description else None,
                "unique_channels": row.unique_channels,
                "unique_videos": row.unique_videos,
                "last_mentioned": last,
                "aliases": list(filter(None, [row.original_name, *(row.aliases or [])])),
                "location_conflict": conflict,
                "first_seen": first,
                "updated_at": first,
                "event_kind": "new_place",
                "site_id": None,
                "source_count": row.unique_videos,
            }
        )
    for site in sites:
        item = published_item(site)
        if item["description"]:
            item["description"] = item["description"][:280]
        for key in (
            "evidence",
            "videos",
            "facts",
            "external_sources",
            "nearby_an_site",
        ):
            item.pop(key)
        items.append(item)
    return sorted(items, key=lambda i: (i["updated_at"] or "", i["id"]), reverse=True)


# Row versions cover both halves of a linked case. Changes to a proposal's
# citations also invalidate an already open review dialog.
PROPOSAL_VERSION = """concat_ws('/',p.xmin::text,
    (SELECT u.xmin::text FROM user_contributions u WHERE u.id=p.contribution_id),
    (SELECT md5(string_agg(ev.id::text || ':' || ev.xmin::text, ',' ORDER BY ev.id))
       FROM site_proposal_evidence ev WHERE ev.proposal_id=p.id))"""
RADAR_VERSION = f"""concat_ws('/',uc.xmin::text,
    (SELECT md5(string_agg(p.id::text || ':' || {PROPOSAL_VERSION},',' ORDER BY p.id))
       FROM site_proposals p WHERE p.contribution_id=uc.id))"""
LOCK_CANDIDATE = f"""SELECT uc.*,{RADAR_VERSION} AS review_version
    FROM user_contributions uc WHERE uc.id=:id FOR UPDATE"""


def lock_review(db):
    db.execute(text("SELECT pg_advisory_xact_lock(52425032)"))


def position_problem(effective) -> HTTPException | None:
    """Why this subject or position stops an approval. A hold on the case is separate."""
    if viking_subjects((effective.get("wikidata_id"), effective.get("wikidata_qid"))):
        return HTTPException(422, "Out of scope under the Viking subject rule.")
    lat, lon = effective.get("lat"), effective.get("lon")
    if not valid_pair(lat, lon) or location_conflict(lat, lon, effective.get("country")):
        return HTTPException(409, "Verify this coordinate pair and country before approving.")
    return None


def position_approvable(item) -> bool:
    """position_guard's answer for a listed case, which carries its hold as a column."""
    return not item["location_hold"] and position_problem(item) is None


def position_guard(db, effective, cid):
    problem = position_problem(effective)
    if problem:
        raise problem
    require_no_hold(db, cid)


def require_no_hold(db, cid):
    if (
        cid
        and db.execute(
            text(
                "SELECT 1 FROM radar_location_holds WHERE contribution_id=:id AND resolved_at IS NULL"
            ),
            {"id": cid},
        ).scalar()
    ):
        raise HTTPException(
            409, "This location needs an individual, documented correction before approval."
        )


def mirror_review(db, cid, status, user, site_id=None):
    """Serialize linked decisions with the prospector and automated worker."""
    db.execute(
        text("""UPDATE site_proposals SET status=:status,reviewed_by=:by,
      reviewed_at=now(),updated_at=now(), promoted_site_id=:promoted,merged_into_site_id=:merged
      WHERE contribution_id=:cid AND status IN ('new','needs_decision')"""),
        {
            "status": status,
            "by": user.username,
            "cid": cid,
            "promoted": site_id if status == "approved" else None,
            "merged": site_id if status == "merged" else None,
        },
    )
