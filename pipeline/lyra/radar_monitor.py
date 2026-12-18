"""Read-only operator report. Run python -m pipeline.lyra.radar_monitor on a migrated DB.

The simulation compares the old score/confidence/scope prefilter to today's
stricter review. Counts are upper bounds. Only the publisher can recheck every
live item and site under lock. A transcript already trimmed at ingestion cannot
tell us which mentions were lost. Known early mentions are a lower bound.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from sqlalchemy import text

from pipeline.database import get_session
from pipeline.lyra.config import LyraSettings
from pipeline.lyra.radar_policy import automatic_eligibility, duplicate_ids, news_item_ids
from pipeline.normalizers.dates import LABEL_IN_SCOPE, label_scope

_METRICS = Path(__file__).with_suffix(".sql")
_SETTINGS = (
    "min_video_minutes",
    "transcript_trim_start",
    "max_identifications_per_cycle",
    "min_score_for_promotion",
    "lookup_days",
)


def simulate(rows, threshold: int) -> dict:
    duplicates = duplicate_ids(rows)
    counts = Counter()
    held = Counter()
    for row in rows:
        if row["promoted_site_id"] or row["status"] != "pending":
            continue
        data = row.get("enrichment_data") or {}
        if row.get("location_hold"):
            counts["open_location_holds"] += 1
        if not news_item_ids(data):
            counts["no_item_anchor"] += 1
        if row["enrichment_status"] not in ("pending", "enriched", "enriching", "failed"):
            continue
        counts["pending"] += 1
        if (
            (row["score"] or 0) < threshold
            or (data.get("identification") or {}).get("confidence") != "high"
            or row["lat"] is None
            or row["lon"] is None
            or label_scope(dict(row), (row["wikidata_id"],)) != LABEL_IN_SCOPE
        ):
            continue
        counts["old_prefilter"] += 1
        reasons = automatic_eligibility(
            row, duplicate=str(row["id"]) in duplicates, threshold=threshold
        )
        if reasons:
            counts["newly_blocked"] += 1
            held.update(reasons)
        else:
            counts["potential_promotions_before_live_checks"] += 1
    return {"counts": dict(counts), "blockers": dict(held)}


def report(session, settings: LyraSettings) -> dict:
    """Use one consistent snapshot. Never print environment or credential fields."""
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    rows = (
        session.execute(
            text(_METRICS.read_text(encoding="utf-8")),
            {
                "minimum": settings.min_video_minutes,
                "trim": settings.transcript_trim_start,
            },
        )
        .mappings()
        .all()
    )
    queue = (
        session.execute(
            text("""
        SELECT c.id, c.name, c.corrected_name, c.status, c.source, c.reviewed_at,
               c.lat, c.lon, c.country, c.period_start, c.period_end, c.period_name,
               c.site_type, c.description, c.source_url, c.thumbnail_url, c.wikipedia_url,
               c.wikidata_id, c.enrichment_status, c.promoted_site_id, c.score, c.last_facts_hash,
               c.enrichment_data, h.contribution_id IS NOT NULL AS location_hold
        FROM user_contributions c
        LEFT JOIN radar_location_holds h ON c.id=h.contribution_id AND h.resolved_at IS NULL
        WHERE c.source='lyra'
    """)
        )
        .mappings()
        .all()
    )
    return {
        "settings": {
            key: {
                "default": LyraSettings.model_fields[key].default,
                "effective": getattr(settings, key),
            }
            for key in _SETTINGS
        },
        "channels": [dict(row) for row in rows],
        "simulation": simulate(queue, settings.min_score_for_promotion),
    }


if __name__ == "__main__":
    with get_session() as session:
        print(json.dumps(report(session, LyraSettings()), default=str, indent=2))
