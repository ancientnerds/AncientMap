"""Stage 1c: absorb the radar backlog — zero LLM, one queue.

Every lyra contribution that is still undecided (enriched) or was refused
by an LLM (rejected — the site is real, a proposed MATCH was rejected)
enters the proposals queue carrying `contribution_id`. What the radar already
enriched (QID, coordinates, country, type, description) is used as a
prefilled resolution so no Wikipedia call is repeated; the dedup ladder
runs as for any other candidate. A prior LLM rejection demotes rank and
shows a badge; only a founder dismissal is a human verdict and stays out.

Evidence is the contribution's own news items: the headline, deep-linked
to the video. The name is located in the headline when it is there; when
the headline was worded without it, the evidence row starts at 0 with the
whole headline as the quote — still a real sighting, just not a substring.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import text as sql

from pipeline.lyra.prospector.corpus import StoryUnit, story_text
from pipeline.lyra.prospector.mentions import Mention, phrase_pattern
from pipeline.lyra.prospector.pipeline import EvidenceRef, Prefill
from pipeline.lyra.prospector.resolve import Resolution
from pipeline.lyra.radar_policy import duplicate_ids, location_conflict, news_item_ids, site_name
from pipeline.normalizers.dates import label_scope
from pipeline.utils.text import normalize_name

logger = logging.getLogger(__name__)

EXTRACTOR_TAG = "prospector_radar_v1"


@dataclass
class RadarUnit:
    contribution_id: str
    name: str
    status: str
    wikidata_id: str | None
    lat: float | None
    lon: float | None
    country: str | None
    site_type: str | None
    period_start: int | None
    period_end: int | None
    description: str | None
    thumbnail_url: str | None
    wikipedia_url: str | None
    items: list[StoryUnit]


def load_radar_units(session) -> list[RadarUnit]:
    rows = session.execute(
        sql("""
        SELECT id::text AS id, name, corrected_name, enrichment_status, wikidata_id,
               lat, lon, country, site_type, period_start, period_end,
               description, thumbnail_url, wikipedia_url,
               enrichment_data->'news_item_ids' AS news_item_ids,
               EXISTS (SELECT 1 FROM radar_location_holds h
                       WHERE h.contribution_id=c.id AND h.resolved_at IS NULL) AS held,
               enrichment_data ?| ARRAY['identity_conflict','ambiguous','location_conflict',
                                          'duplicate_suspected'] AS disputed
        FROM user_contributions c
        WHERE source = 'lyra' AND promoted_site_id IS NULL
          AND status = 'pending' AND reviewed_at IS NULL
          AND enrichment_status IN ('enriched', 'rejected')
        ORDER BY created_at
        """)
    ).fetchall()
    collisions = duplicate_ids(r._mapping for r in rows)
    units: list[RadarUnit] = []
    for r in rows:
        # prepare() groups by normalized name. Never combine cases that the
        # Radar queue must present separately for a founder's decision.
        name = site_name(r.corrected_name) or site_name(r.name)
        if (
            not name
            or r.id in collisions
            or r.held
            or r.disputed
            or location_conflict(r.lat, r.lon, r.country)
        ):
            continue
        items = session.execute(
            sql("""
            SELECT id, video_id, timestamp_seconds, headline, summary, facts
            FROM news_items
            WHERE id = ANY(:ids) AND speculative_tag IS NULL
              AND news_category IS DISTINCT FROM 'unverified'
            ORDER BY created_at
            """),
            {"ids": news_item_ids(r._mapping)},
        ).fetchall()
        units.append(
            RadarUnit(
                contribution_id=r.id,
                name=name,
                status=r.enrichment_status,
                wikidata_id=r.wikidata_id,
                lat=r.lat,
                lon=r.lon,
                country=r.country,
                site_type=r.site_type,
                period_start=r.period_start,
                period_end=r.period_end,
                description=r.description,
                thumbnail_url=r.thumbnail_url,
                wikipedia_url=r.wikipedia_url,
                items=[
                    StoryUnit(
                        i.id,
                        i.video_id,
                        i.timestamp_seconds,
                        story_text(i.headline, i.summary, i.facts),
                    )
                    for i in items
                ],
            )
        )
    return units


def prefill_for(unit: RadarUnit) -> Prefill:
    """Turn what the radar enriched into a Resolution — or None when it has
    no coordinates, in which case the normal resolver runs."""
    resolution = None
    if unit.lat is not None and unit.lon is not None:
        resolution = Resolution(
            name=unit.name,
            path="contribution",
            verdict="resolved",
            qid=unit.wikidata_id,
            label=unit.name,
            lat=float(unit.lat),
            lon=float(unit.lon),
            country=unit.country,
            site_type=unit.site_type,
            period_start=unit.period_start,
            period_end=unit.period_end,
            description=unit.description,
            thumbnail_url=unit.thumbnail_url,
            wikipedia_url=unit.wikipedia_url,
            scope=label_scope(
                {
                    "period_start": unit.period_start,
                    "period_end": unit.period_end,
                    "lat": unit.lat,
                    "lon": unit.lon,
                    "country": unit.country,
                },
                (unit.wikidata_id,),
            ),
            note="coordinates and metadata from the radar's own enrichment",
        )
    return Prefill(
        resolution=resolution,
        contribution_id=unit.contribution_id,
        prior_verdict="llm_match_rejected" if unit.status == "rejected" else None,
    )


def mentions_for(unit: RadarUnit) -> list[tuple[Mention, EvidenceRef]]:
    out: list[tuple[Mention, EvidenceRef]] = []
    for item in unit.items:
        headline = item.text.split("\n", 1)[0]
        match = re.search(phrase_pattern(unit.name), headline, re.IGNORECASE)
        start, end = match.span() if match else (0, 0)
        out.append(
            (
                Mention(
                    name=unit.name,
                    place_class="site",
                    char_start=start,
                    char_end=end,
                    quote=headline,
                    quote_start=0,
                ),
                EvidenceRef("radar", "news_items", str(item.item_id), item.locator, EXTRACTOR_TAG),
            )
        )
    if not out:
        # A contribution whose news items were renamed away still exists as a
        # sighting; record the contribution itself so the card has a source.
        out.append(
            (
                Mention(
                    name=unit.name,
                    place_class="site",
                    char_start=0,
                    char_end=len(unit.name),
                    quote=unit.name,
                    quote_start=0,
                ),
                EvidenceRef(
                    "radar",
                    "user_contributions",
                    unit.contribution_id,
                    "/radar.html",
                    EXTRACTOR_TAG,
                ),
            )
        )
    return out


def group_key(unit: RadarUnit) -> str:
    return normalize_name(unit.name)
