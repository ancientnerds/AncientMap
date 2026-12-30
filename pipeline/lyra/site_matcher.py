"""Match extracted site names from news items to unified_sites in the database."""

import json
import logging
import re
import uuid
from datetime import datetime

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from pipeline.database import (
    NewsItem,
    NewsVideo,
    SourceMeta,
    UnifiedSite,
    UserContribution,
    get_session,
)
from pipeline.lyra.radar_policy import (
    location_conflict,
    news_item_ids,
    site_name,
    valid_pair,
    within_10km,
)
from pipeline.lyra.site_key import site_key_sql
from pipeline.utils.country_lookup import normalize_country
from pipeline.utils.text import (
    categorize_period,
    extract_period_from_text,
    normalize_name,
    normalize_transliteration,
)

logger = logging.getLogger(__name__)

# Module-level cache for lyra contribution lookup (built once per match_sites_for_pending_items call)
_lyra_contrib_cache: dict[str, list[UserContribution]] | None = None


def _build_lyra_contrib_cache(session: Session) -> dict[str, list[UserContribution]]:
    """Build a normalize_name → UserContribution lookup for all lyra contributions."""
    all_lyra = (
        session.query(UserContribution)
        .filter(
            UserContribution.source == "lyra",
        )
        .all()
    )
    cache: dict[str, list[UserContribution]] = {}
    for contrib in all_lyra:
        for key in {normalize_name(contrib.name), normalize_name(contrib.corrected_name or "")}:
            if key:
                cache.setdefault(key, []).append(contrib)
    return cache


def _load_source_priority(session: Session) -> dict[str, int]:
    """Load source priorities from source_meta. Lower priority = better source."""
    rows = (
        session.query(SourceMeta.id, SourceMeta.priority).filter(SourceMeta.enabled.is_(True)).all()
    )
    return {row.id: row.priority for row in rows}


# Country/region names that should never match as archaeological sites
_GENERIC_NAME_BLOCKLIST = {
    "egypt",
    "peru",
    "turkey",
    "greece",
    "italy",
    "spain",
    "france",
    "germany",
    "england",
    "scotland",
    "ireland",
    "wales",
    "india",
    "china",
    "japan",
    "mexico",
    "brazil",
    "colombia",
    "bolivia",
    "chile",
    "argentina",
    "iran",
    "iraq",
    "syria",
    "jordan",
    "israel",
    "palestine",
    "lebanon",
    "libya",
    "tunisia",
    "morocco",
    "algeria",
    "ethiopia",
    "kenya",
    "tanzania",
    "sudan",
    "cambodia",
    "indonesia",
    "thailand",
    "vietnam",
    "australia",
    "canada",
    "iceland",
    "norway",
    "sweden",
    "denmark",
    "finland",
    "russia",
    "ukraine",
    "portugal",
    "croatia",
    "serbia",
    "africa",
    "europe",
    "asia",
    "americas",
    "sahara",
    "sahara desert",
    "mediterranean",
    "atlantic",
    "pacific",
    "siberia",
    "anatolia",
    "mesopotamia",
    "levant",
    "balkans",
    "scandinavia",
    "polynesia",
    "melanesia",
    "micronesia",
    "north america",
    "south america",
    "central america",
    "middle east",
    "near east",
    "far east",
    "north africa",
    "west africa",
    "east africa",
}


# The key is computed on the database side, with the expression the columns
# are built with — see pipeline/lyra/site_key.py for why normalize_name() is
# the wrong tool here (124 curated sites were unreachable from a Python key).
_KEY_SQL = site_key_sql(":raw")


def _match_site_ids(session: Session, extracted_name: str) -> set:
    """Site ids whose name or alias keys to the same string as `extracted_name`.

    Exact key first (both columns are btree-indexed on name_normalized); the
    spaceless variant only runs on a miss, because `replace(name_normalized,
    ' ', '')` has no functional index and costs a parallel sequential scan of
    1.76M rows — measured at ~125 ms per lookup on prod.
    """
    extracted_name = site_name(extracted_name)
    if not extracted_name:
        return set()
    exact = session.execute(
        text(f"""
        WITH k AS (SELECT {_KEY_SQL} AS key)
        SELECT us.id FROM unified_sites us, k WHERE us.name_normalized = k.key
        UNION
        SELECT usn.site_id FROM unified_site_names usn, k WHERE usn.name_normalized = k.key
        """),
        {"raw": extracted_name},
    ).fetchall()
    if exact:
        return {r[0] for r in exact}

    spaceless = session.execute(
        text(f"""
        WITH k AS (SELECT replace({_KEY_SQL}, ' ', '') AS key)
        SELECT us.id FROM unified_sites us, k
        WHERE replace(us.name_normalized, ' ', '') = k.key
        UNION
        SELECT usn.site_id FROM unified_site_names usn, k
        WHERE replace(usn.name_normalized, ' ', '') = k.key
        """),
        {"raw": extracted_name},
    ).fetchall()
    return {r[0] for r in spaceless}


def _find_site_by_name(
    session: Session,
    extracted_name: str,
    matchable_sources: list[str],
    source_priority: dict[str, int],
    ambiguous: set | None = None,
) -> UnifiedSite | None:
    """Try to find a single matching UnifiedSite for an extracted site name.

    Strategy:
    1. Exact match on unified_sites.name_normalized
    1.5. Spaceless match on unified_sites.name_normalized
    2. Exact match on unified_site_names.name_normalized (alternate names)
    2.5. Spaceless match on unified_site_names.name_normalized
    Multiple sites sharing a key need review, regardless of source priority.

    Steps 2/2.5 treat every unified_site_names row as authoritative evidence,
    so only name types that are themselves authoritative may live in that
    table: ``label`` (the site's own name), ``wikidata_alias`` (Wikidata
    "also known as") and ``alias`` (written by a founder merge). The
    ``caption_garble`` type violated that rule — site_identifier wrote the
    *unverified* contribution name onto whichever site a 0.35-threshold
    trigram search had picked, and this function then promoted that guess to
    an exact match forever. 597 such rows mislinked 588 news items and, via
    _correct_text_fields() below, rewrote 206 published headlines with the
    wrong site name ("Jiahu" → "Kahu-Jo-Darro"). Writer and rows removed
    2026-09-14; do not reintroduce a memoized fuzzy match here.
    """
    normalized = normalize_name(site_name(extracted_name) or "")
    if not normalized or len(normalized) < 3:
        return None
    # The blocklist holds plain ASCII country and region names, so the Python
    # key is adequate here. It is NOT adequate for the DB comparison below.
    if normalized in _GENERIC_NAME_BLOCKLIST:
        return None

    site_ids = _match_site_ids(session, extracted_name)
    if not site_ids:
        return None

    combined = {
        s.id: s
        for s in session.query(UnifiedSite)
        .filter(UnifiedSite.id.in_(site_ids), UnifiedSite.source_id.in_(matchable_sources))
        .all()
    }
    if len(combined) > 1 and ambiguous is not None:
        ambiguous.update(combined)
    return next(iter(combined.values())) if len(combined) == 1 else None


def _is_same_name(extracted: str, canonical: str) -> bool:
    """True when two names are spellings of the same name, not two names.

    Containment covers expansions ("Hawara" / "Pyramid of Amenemhat III at
    Hawara"); normalize_transliteration covers spelling variants ("Osireion" /
    "Osirion"). Anything else is two different places and must not drive a
    rewrite of published text.
    """
    a, b = normalize_name(site_name(extracted) or ""), normalize_name(site_name(canonical) or "")
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    return normalize_transliteration(extracted) == normalize_transliteration(canonical)


def _correct_text_fields(item: NewsItem, canonical_name: str) -> None:
    """Replace a garbled site_name_extracted with the canonical spelling.

    Case-insensitive replacement, and only between two spellings of the SAME
    name. Before the _is_same_name gate this rewrote on any match at all, so a
    wrong match rewrote the story itself: 206 published headlines carried the
    matched site's name instead of the one the video said ("Jiahu" appeared as
    "Kahu-Jo-Darro", a different site 4,000 km away). The site_id link already
    carries the identification — the text must keep saying what the source said.
    """
    extracted = item.site_name_extracted
    if not extracted or extracted == canonical_name:
        return
    if not _is_same_name(extracted, canonical_name):
        logger.debug(
            f"Not rewriting text for item {item.id}: '{extracted}' and "
            f"'{canonical_name}' are different names"
        )
        return

    pattern = re.compile(re.escape(extracted), re.IGNORECASE)

    if item.headline and pattern.search(item.headline):
        item.headline = pattern.sub(canonical_name, item.headline)
    if item.post_text and pattern.search(item.post_text):
        item.post_text = pattern.sub(canonical_name, item.post_text)
    if item.summary and pattern.search(item.summary):
        item.summary = pattern.sub(canonical_name, item.summary)
    if item.facts:
        corrected = [pattern.sub(canonical_name, f) if pattern.search(f) else f for f in item.facts]
        if corrected != item.facts:
            item.facts = corrected


#: Stories created from here on (UTC; the column is naive, the DB runs in UTC)
#: are also read by the story-text matcher (story_site_matcher.py). The stock
#: before it - the proposal run of 2026-10-20 17:01 UTC read every story up to
#: the newest, created 13:33 - gets a proposal list that a person checks line
#: by line and writes through story_site_link.py (owner decision C1). Without
#: the cutoff the first cycle after the deploy would link the 840 public
#: stories without an extracted name unreviewed: none of them was ever tried.
TEXT_MATCH_SINCE = datetime(2026, 10, 20, 17, 0)


def match_sites_for_pending_items() -> int:
    """Link new stories to sites.

    A story with an extracted name: its name by the exact key against every
    source (_find_site_by_name). A story created since TEXT_MATCH_SINCE is also
    read by the story-text matcher, which knows only curated sites: it decides
    where the exact key found nothing, and it replaces a bulk-imported site
    when the extracted name itself is a curated site's name under the
    matcher's tolerance ("Great Pyramid of Giza" is "The Great Pyramid of
    Giza": 105 public stories sat on a bulk-imported or retired site that way
    on 2026-10-20). A story without an extracted name is read by the text
    matcher alone. A story created since TEXT_MATCH_SINCE waits until the
    'posts' step has written its post_text.

    Returns number of items matched.
    """
    global _lyra_contrib_cache
    _lyra_contrib_cache = None  # Rebuild cache fresh each cycle
    matched = 0

    with get_session() as session:
        source_priority = _load_source_priority(session)
        matchable_sources = list(source_priority.keys())

        # Preload promoted site IDs so we know which radar items are already "ours"
        promoted_ids = {
            row.promoted_site_id
            for row in session.query(UserContribution.promoted_site_id).filter(
                UserContribution.promoted_site_id.isnot(None)
            )
        }

        # Match untried items first. Already-tried items only retry if new sites
        # were recently promoted (checked via promoted_ids changing).
        #
        # A story the text matcher reads waits for its post_text. This step runs
        # before 'posts' (STEP_ORDER), so a new story arrives here with post_text
        # NULL, and site_match_tried would end it before the text existed. The
        # matcher's guards read post_text (a lower-case use anywhere, an unsettled
        # second name in the body): over the 2,869 public stories on 2026-10-20,
        # 68 of those without a site matched without post_text against 78 with
        # it (review, measured read-only), and 4 of the 68 were links the full text refuses ("second Sphinx
        # ... unsubstantiated" -> Great Sphinx of Giza). The story is picked up
        # the cycle after 'posts' wrote its text; one that never gets a post has
        # no public page and stays untried.
        has_text = or_(NewsItem.created_at < TEXT_MATCH_SINCE, NewsItem.post_text.isnot(None))
        items = (
            session.query(NewsItem)
            .filter(
                NewsItem.site_name_extracted.isnot(None),
                NewsItem.site_id.is_(None),
                NewsItem.site_match_tried.is_(False),
                has_text,
            )
            .all()
        )
        unnamed = (
            session.query(NewsItem)
            .filter(
                NewsItem.site_name_extracted.is_(None),
                NewsItem.site_id.is_(None),
                NewsItem.site_match_tried.is_(False),
                NewsItem.created_at >= TEXT_MATCH_SINCE,
                NewsItem.post_text.isnot(None),
            )
            .all()
        )

        if not items and not unnamed:
            return 0

        total = len(items) + len(unnamed)
        logger.info(f"Attempting site matching for {total} news items")
        # Imported here: story_site_matcher reads this module's blocklist.
        from pipeline.lyra.story_site_matcher import StorySiteMatcher

        text_matcher = (
            StorySiteMatcher(session)
            if any(i.created_at >= TEXT_MATCH_SINCE for i in [*items, *unnamed])
            else None
        )

        for item in unnamed:
            if _link_by_text(item, None, text_matcher):
                matched += 1
            item.site_match_tried = True

        for item in items:
            if not site_name(item.site_name_extracted):
                item.site_match_tried = True
                continue
            ambiguous: set = set()
            site = _find_site_by_name(
                session, item.site_name_extracted, matchable_sources, source_priority, ambiguous
            )
            metadata = _extract_topic_metadata(session, item) if item.video_id else {}
            if site and item.video_id:
                country = metadata.get("country")
                if (
                    country
                    and site.country
                    and normalize_country(country) != normalize_country(site.country)
                ) or location_conflict(site.lat, site.lon, country or site.country):
                    ambiguous.add(site.id)
            if ambiguous or metadata.get("ambiguous"):
                # The text matcher must never pick a winner after an exact-key tie.
                _upsert_lyra_suggestion(session, item, ambiguous=True)
                item.site_match_tried = True
                continue
            found = _link_by_text(item, site, text_matcher)
            if found:
                matched += 1
                if found.reason != "extracted_name":
                    # The curated site is where the story is, not what it
                    # names: the named place still goes to the Radar.
                    _upsert_lyra_suggestion(session, item)
                item.site_match_tried = True
                continue
            if site:
                item.site_id = site.id
                _correct_text_fields(item, site.name)
                matched += 1

                if site.source_id == "ancient_nerds" or site.id in promoted_ids:
                    # AN Originals or already-promoted radar item — no radar card needed
                    logger.info(
                        f"Matched item {item.id} '{item.site_name_extracted}' -> "
                        f"site '{site.name}' ({site.id}) [AN/promoted, no radar]"
                    )
                else:
                    # External source match — still create a radar card enriched with metadata
                    logger.info(
                        f"Matched item {item.id} '{item.site_name_extracted}' -> "
                        f"site '{site.name}' ({site.id}) [external: {site.source_id}, creating radar card]"
                    )
                    _upsert_lyra_suggestion(session, item, matched_site=site)
            else:
                logger.debug(f"No match for item {item.id} '{item.site_name_extracted}'")
                _upsert_lyra_suggestion(session, item)
            item.site_match_tried = True

        session.flush()
        recount_mentions(session)

    logger.info(f"Site matching complete: {matched}/{total} items matched")
    return matched


def _link_by_text(item: NewsItem, site: UnifiedSite | None, text_matcher):
    """Set the curated site the story-text matcher finds, and return its match;
    None leaves the item to the exact-key path. Only for stories created since
    TEXT_MATCH_SINCE, never over a curated exact-key hit, and over a
    bulk-imported one only when the extracted name is the curated site's name."""
    if item.created_at < TEXT_MATCH_SINCE:
        return None
    if site is not None and site.source_id == "ancient_nerds":
        return None
    found = text_matcher.match_item(item)
    if found is None or (site is not None and found.reason != "extracted_name"):
        return None
    item.site_id = uuid.UUID(found.site_id)
    logger.info(
        f"Matched item {item.id} '{item.site_name_extracted}' by its text -> "
        f"site '{found.site_name}' ({found.site_id}) [{found.reason}: {found.via}]"
    )
    return found


def recount_mentions(session: Session) -> int:
    """Set every lyra contribution's mention_count to its true news-item count.

    mention_count used to be accumulated with ``+= 1`` per processed item, so
    every re-match cycle (and every v8/v9 status reset that cleared
    site_match_tried) counted the same news item again. On 2026-09-14 prod
    carried 34,061 accumulated mentions against 2,464 news items with a name —
    one card claimed 1,047 mentions with 21 real items, while the radar UI
    used that number as a filter, a sort key and a badge.

    Counts under BOTH the raw and the AI-corrected name, deduplicated by news
    item id: the evidence for "Göbekli Tepe" sits on items whose extracted name
    is still the garbled "Kekili Tepe". Keying on the corrected name alone put
    252 contributions at zero. This mirrors the evidence join in
    api/routes/radar.py:_build_radar_query — keep the two in step.

    The count is derivable, so derive it. Returns the number of rows changed.
    """
    items_by_name: dict[str, set] = {}
    for item_id, extracted in session.query(NewsItem.id, NewsItem.site_name_extracted).filter(
        NewsItem.site_name_extracted.isnot(None)
    ):
        key = normalize_name(extracted)
        if key:
            items_by_name.setdefault(key, set()).add(item_id)

    changed = 0
    for contrib in session.query(UserContribution).filter(
        UserContribution.source == "lyra",
        text("""NOT EXISTS (SELECT 1 FROM radar_location_holds h
                WHERE h.contribution_id=user_contributions.id AND h.resolved_at IS NULL)"""),
    ):
        keys = {normalize_name(contrib.name), normalize_name(contrib.corrected_name or "")}
        matched: set = set()
        for key in keys:
            if key:
                matched |= items_by_name.get(key, set())
        if "news_item_ids" in (contrib.enrichment_data or {}):
            matched.intersection_update(news_item_ids(contrib.enrichment_data))
        if contrib.mention_count != len(matched):
            contrib.mention_count = len(matched)
            changed += 1

    if changed:
        logger.info(f"Recounted mention_count on {changed} lyra contributions")
    return changed


def _extract_topic_metadata(session: Session, item: NewsItem) -> dict:
    """Extract country, site_type, period from summary_json for the matching topic."""
    video = session.get(NewsVideo, item.video_id)
    if not video or not video.summary_json:
        return {}

    topics = []
    for topic in video.summary_json.get("key_topics", []):
        if not isinstance(topic, dict):
            continue
        primary = topic.get("primary_site")
        if not isinstance(primary, dict):
            continue
        name = site_name(primary.get("name"))
        if name and normalize_name(name) == normalize_name(item.site_name_extracted):
            topics.append(topic)
    if not topics:
        return {}
    if len(topics) > 1:
        topics = [
            t
            for t in topics
            if item.timestamp_range and t.get("timestamp_range") == item.timestamp_range
        ]
        if len(topics) != 1:
            return {"ambiguous": True}
    primary = topics[0]["primary_site"]
    period = primary.get("period")
    start = extract_period_from_text(period) if period else None
    return {
        "country": primary.get("country"),
        "site_type": primary.get("site_type"),
        "period_name": categorize_period(start) if start is not None else period,
        "period_start": start,
    }


def _upsert_lyra_suggestion(
    session: Session,
    item: NewsItem,
    matched_site: UnifiedSite | None = None,
    *,
    ambiguous: bool = False,
) -> None:
    """Anchor a candidate to actual item IDs, retaining timestamps on NewsItem."""
    global _lyra_contrib_cache
    normalized = normalize_name(site_name(item.site_name_extracted) or "")
    if not normalized or len(normalized) < 3 or item.id is None:
        return
    if _lyra_contrib_cache is None:
        _lyra_contrib_cache = _build_lyra_contrib_cache(session)
    candidates = _lyra_contrib_cache.get(normalized, [])
    metadata = _extract_topic_metadata(session, item)
    ambiguous_topic = metadata.pop("ambiguous", False)
    country = metadata.get("country") or (matched_site.country if matched_site else None)

    for candidate in candidates:
        if item.id in news_item_ids(candidate.enrichment_data or {}):
            return  # A retry cannot override a decision or count the same evidence twice.
    compatible = [
        c
        for c in candidates
        if not country
        or not c.country
        or normalize_country(c.country) == normalize_country(country)
    ]
    if len(compatible) == 1 and not ambiguous_topic:
        contrib = compatible[0]
        if (
            contrib.status not in (None, "pending")
            or contrib.reviewed_at
            or contrib.promoted_site_id
            or contrib.enrichment_status in ("matched", "rejected", "not_a_site", "dismissed")
        ):
            return
        if (
            contrib.id
            and session.execute(
                text("""
            SELECT EXISTS (SELECT 1 FROM radar_location_holds
                           WHERE contribution_id=:id AND resolved_at IS NULL)
        """),
                {"id": contrib.id},
            ).scalar_one()
            is not False
        ):
            return
        if contrib.enrichment_status == "enriched" and not ambiguous:
            contrib.enrichment_status = "pending"
    else:
        contrib = UserContribution(
            name=item.site_name_extracted, source="lyra", status="pending", mention_count=1
        )
        session.add(contrib)
        _lyra_contrib_cache.setdefault(normalized, []).append(contrib)

    data = dict(contrib.enrichment_data or {})
    data["news_item_ids"] = sorted({*news_item_ids(data), item.id})
    if ambiguous or ambiguous_topic or len(compatible) > 1 or len(candidates) > 1:
        data["ambiguous"] = True
    if item.speculative_tag:
        data["speculative_tag"] = item.speculative_tag
    contrib.enrichment_data = data
    values = {
        **metadata,
        "name": item.site_name_extracted,
        "description": item.headline,
        "source_url": f"https://www.youtube.com/watch?v={item.video_id}" if item.video_id else None,
    }
    if len(data["news_item_ids"]) == 1:
        record_fields(contrib, f"news_item:{item.id}", ["name"])
    if data.get("identity_conflict"):
        return
    fill_fields(contrib, values, f"news_item:{item.id}")
    if matched_site and not data.get("ambiguous"):
        fill_contrib_from_site(contrib, matched_site)


def record_fields(contrib: UserContribution, origin: str, fields) -> None:
    """Assign a fresh JSON value so SQLAlchemy observes each provenance change."""
    data = dict(contrib.enrichment_data or {})
    origins = dict(data.get("field_sources") or {})
    for field in fields:
        if getattr(contrib, field) is not None:
            origins[field] = origin
        else:
            origins.pop(field, None)
    contrib.enrichment_data = {**data, "field_sources": origins}


def fill_fields(contrib: UserContribution, values: dict, origin: str) -> None:
    changed = []
    for field, value in values.items():
        if value is not None and value != "" and getattr(contrib, field) in (None, ""):
            setattr(contrib, field, value)
            changed.append(field)
    if changed:
        record_fields(contrib, origin, changed)


def conflicts_with(contrib: UserContribution, country, lat, lon, qid=None) -> bool:
    """Never use a country lookup to repair a disagreement between two sources."""
    return bool(
        (
            country
            and contrib.country
            and normalize_country(country) != normalize_country(contrib.country)
        )
        or (qid and contrib.wikidata_id and qid != contrib.wikidata_id)
        or location_conflict(contrib.lat, contrib.lon, contrib.country or country)
        or location_conflict(lat, lon, country or contrib.country)
        or (
            valid_pair(lat, lon)
            and valid_pair(contrib.lat, contrib.lon)
            and not within_10km(lat, lon, contrib.lat, contrib.lon)
        )
    )


def _site_qid(raw: dict) -> str | None:
    """The one Wikidata item a site's `raw_data` names.

    `wikidata_id` comes from the wikidata source. `wikidata` is an object with a `qid` for lyra and
    plain text for osm_historic and topostext. OpenStreetMap's text may also hold several items or
    an address: those name no single item.
    """
    tag = raw.get("wikidata")
    qid = raw.get("wikidata_id") or (tag.get("qid") if isinstance(tag, dict) else tag)
    return qid if qid and re.fullmatch(r"Q[1-9]\d*", qid) else None


def fill_contrib_from_site(contrib: UserContribution, site: UnifiedSite) -> None:
    """Only copy fields from one identified match. Coordinates are indivisible."""
    data = dict(contrib.enrichment_data or {})
    previous = data.get("matched_site_id") or (data.get("db_match") or {}).get("site_id")
    url = site.source_url or ""
    qid = _site_qid(site.raw_data or {})
    if not qid and "wikidata.org" in url and (match := re.search(r"Q\d+", url)):
        qid = match.group()
    if (
        not site.id
        or (previous and previous != str(site.id))
        or data.get("identity_conflict")
        or conflicts_with(contrib, site.country, site.lat, site.lon, qid)
    ):
        contrib.enrichment_data = {**data, "identity_conflict": True}
        return
    contrib.enrichment_data = {**data, "matched_site_id": str(site.id)}
    fields = (
        "country",
        "site_type",
        "period_name",
        "period_start",
        "period_end",
        "description",
        "thumbnail_url",
    )
    values = {field: getattr(site, field) for field in fields}
    if contrib.lat is None and contrib.lon is None and valid_pair(site.lat, site.lon):
        values.update(lat=site.lat, lon=site.lon)
    if qid:
        values["wikidata_id"] = qid
    if "wikipedia.org" in url:
        values["wikipedia_url"] = url
    fill_fields(contrib, values, f"site:{site.id}")
