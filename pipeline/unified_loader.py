"""
Unified Data Loader for Ancient Nerds Map.

Loads all raw data files from data/raw/ into the unified_sites PostgreSQL table.
Each source has a custom schema mapping to normalize fields.

Usage:
    python -m pipeline.unified_loader
    python -m pipeline.unified_loader --source pleiades
    python -m pipeline.unified_loader --status
"""

import csv
import hashlib
import html
import json
import re
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path


def strip_html(text: str) -> str:
    """Strip HTML tags and decode entities from text."""
    if not text:
        return text
    # Remove HTML tags
    text = re.sub(r"<[^>]+>", " ", text)
    # Decode HTML entities like &#39; &amp; etc
    text = html.unescape(text)
    # Normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


from loguru import logger
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from pipeline.config import settings
from pipeline.database import SourceMeta, UnifiedSite, affected_rows, get_session
from pipeline.normalizers.dates import LABEL_IN_SCOPE, LABEL_QUESTION, label_scope, parse_year
from pipeline.normalizers.site_type import normalize_site_type
from pipeline.utils import (
    get_centroid as _get_centroid,
)
from pipeline.utils import (
    normalize_name,
)
from pipeline.utils import (
    parse_wkt_point as _parse_wkt_point,
)
from pipeline.utils.country_lookup import lookup_country

# Curated records cannot be rebuilt from a downloaded source file.
PROTECTED_SOURCES = frozenset({"ancient_nerds", "community", "ancient_nerds_community", "lyra"})

# The API owns this policy. Pipeline cannot import api.boot_schema, so
# test_loader_inputs checks this mirror against FK_POLICY.satisfied_sql.
SITE_OWNED_CASCADE_TABLES = frozenset(
    {
        "unified_site_names",
        "site_content_links",
        "wiki_images",
        "card_stats",
        "site_external_ids",
        "research_paper_sites",
        "radar_evidence_events",
        "radar_publications",
    }
)

# Source configurations with metadata and parsing info
SOURCE_CONFIG = {
    # Priority 0: PRIMARY SOURCE - Ancient Nerds Originals (manually curated)
    "ancient_nerds": {
        "name": "ANCIENT NERDS Originals",
        "description": "Manually researched and curated archaeological sites",
        "color": "#FFD700",  # Gold - primary source
        "icon": "star",
        "category": "Primary",
        "file_pattern": "ancient_nerds_original.geojson",
        "format": "geojson_ancient_nerds",
        "license": "CC BY 4.0",
        "attribution": "Ancient Nerds (ancientnerds.com)",
        "is_primary": True,
        "enabled_by_default": True,
        "priority": 0,  # Highest priority
    },
    # Priority 1: Core ancient world databases
    "pleiades": {
        "name": "Pleiades",
        "description": "Gazetteer of ancient places",
        "color": "#e74c3c",  # Red
        "icon": "landmark",
        "category": "Archaeological Databases",
        "file_pattern": "pleiades-places.csv",
        "format": "csv",
        "license": "CC BY 3.0",
        "attribution": "Pleiades Project",
    },
    "dare": {
        "name": "DARE",
        "description": "Digital Atlas of the Roman Empire",
        "color": "#6c5ce7",  # Violet-blue (Roman purple)
        "icon": "empire",
        "category": "Archaeological Databases",
        "file_pattern": "dare.json",
        "format": "geojson",
        "license": "CC BY-SA 3.0",
        "attribution": "DARE Project, Lund University",
    },
    "topostext": {
        "name": "ToposText",
        "description": "Ancient texts linked to places",
        "color": "#00bcd4",  # Cyan (different from teal coastlines)
        "icon": "scroll",
        "category": "Archaeological Databases",
        "file_pattern": "topostext.json",
        "format": "json_places",
        "license": "CC BY-NC-SA 4.0",
        "attribution": "ToposText Project",
    },
    # Priority 2: Global databases
    "unesco": {
        "name": "UNESCO World Heritage",
        "description": "World Heritage cultural sites",
        "color": "#ffd700",  # Gold/Yellow (UNESCO)
        "icon": "globe",
        "category": "Archaeological Databases",
        "file_pattern": "unesco-whs.json",
        "format": "geojson",
        "license": "Public Domain",
        "attribution": "UNESCO World Heritage Centre",
    },
    "wikidata": {
        "name": "Wikidata",
        "description": "Archaeological sites from Wikidata",
        "color": "#9966ff",  # Purple (no greens - coastlines are teal)
        "icon": "database",
        "category": "Archaeological Databases",
        "file_pattern": "wikidata.json",
        "format": "wikidata",
        "license": "CC0",
        "attribution": "Wikidata",
    },
    "geonames": {
        "name": "GeoNames",
        "description": "Archaeological features from GeoNames gazetteer",
        "color": "#607d8b",  # Blue-gray
        "icon": "map-pin",
        "category": "Archaeological Databases",
        "file_pattern": "geonames.txt",
        "format": "geonames_tsv",
        "license": "CC BY 4.0",
        "attribution": "GeoNames",
    },
    # Priority 3: Regional databases
    "osm_historic": {
        "name": "OpenStreetMap Historic",
        "description": "Historic sites from OpenStreetMap",
        "color": "#ff9800",  # Orange (no greens - coastlines are teal)
        "icon": "map",
        "category": "Archaeological Databases",
        "file_pattern": "osm_historic.json",
        "format": "osm",
        "license": "ODbL",
        "attribution": "OpenStreetMap contributors",
    },
    "historic_england": {
        "name": "Historic England",
        "description": "Scheduled monuments of England",
        "color": "#c0392b",  # Dark red
        "icon": "castle",
        "category": "Regional Surveys",
        "file_pattern": "historic_england.json",
        "format": "geojson",
        "license": "Open Government Licence",
        "attribution": "Historic England",
    },
    "ireland_nms": {
        "name": "Ireland National Monuments",
        "description": "Archaeological sites of Ireland",
        "color": "#ff6699",  # Pink (no greens - coastlines are teal)
        "icon": "celtic",
        "category": "Regional Surveys",
        "file_pattern": "ireland_nms.json",
        "format": "geojson",
        "license": "Open Data",
        "attribution": "National Monuments Service, Ireland",
    },
    "arachne": {
        "name": "Arachne",
        "description": "Archaeological objects database",
        "color": "#8e44ad",  # Dark purple
        "icon": "amphora",
        "category": "Regional Surveys",
        "file_pattern": "arachne.json",
        "format": "arachne",
        "license": "CC BY-NC-SA 3.0",
        "attribution": "DAI & CoDArchLab",
    },
    # Priority 4: Specialized databases
    "rock_art": {
        "name": "Rock Art",
        "description": "Rock art and petroglyphs",
        "color": "#e67e22",  # Dark orange
        "icon": "paint",
        "category": "Regional Surveys",
        "file_pattern": "rock_art.json",
        "format": "json_sites",
        "license": "Various",
        "attribution": "Rock Art Database",
    },
    # Vici.org Roman sites
    "vici_org": {
        "name": "Vici.org",
        "description": "Roman archaeological sites across Europe",
        "color": "#B8860B",  # Goldenrod (Roman)
        "icon": "roman",
        "category": "Regional Surveys",
        "file_pattern": "vici_org.json",
        "format": "geojson",
        "license": "CC BY-SA 3.0",
        "attribution": "Vici.org",
    },
    # Inscriptions (replaces EDH)
    "list_inscriptions": {
        "name": "LIST Latin Inscriptions",
        "description": "Latin inscriptions from the ancient world",
        "color": "#DAA520",  # Goldenrod
        "icon": "inscription",
        "category": "Inscriptions & Coins",
        "file_pattern": "list_inscriptions.geojson",
        "format": "geojson",
        "license": "CC BY 4.0",
        "attribution": "LIST - Linking Inscriptions to the Scientific Tradition",
    },
    # Radiocarbon Paleolithic
    "radiocarbon_paleo": {
        "name": "Radiocarbon Paleolithic Europe",
        "description": "Paleolithic radiocarbon-dated sites in Europe",
        "color": "#8B4513",  # Sienna
        "icon": "archaeology",
        "category": "Regional Surveys",
        "file_pattern": "radiocarbon_paleo.json",
        "format": "json_sites",
        "license": "CC BY 4.0",
        "attribution": "ROCEEH ROAD Database",
    },
    # Canmore Scotland
    "canmore_scotland": {
        "name": "Canmore Scotland",
        "description": "Archaeological sites of Scotland",
        "color": "#4169E1",  # Royal blue
        "icon": "site",
        "category": "Regional Surveys",
        "file_pattern": "canmore_scotland.json",
        "format": "geojson",
        "license": "Open Government Licence",
        "attribution": "Historic Environment Scotland",
    },
    # Mycenaean Atlas
    "mycenaean_atlas": {
        "name": "Mycenaean Atlas Project",
        "description": "Bronze Age Aegean archaeological sites",
        "color": "#FFD700",  # Gold
        "icon": "site",
        "category": "Regional Surveys",
        "file_pattern": "mycenaean_atlas.csv",
        "format": "csv",
        "license": "CC BY-SA 4.0",
        "attribution": "Mycenaean Atlas Project / Robert Consoli",
    },
    # Coflein Wales
    "coflein_wales": {
        "name": "Coflein Wales",
        "description": "Archaeological sites of Wales",
        "color": "#228B22",  # Forest green
        "icon": "site",
        "category": "Regional Surveys",
        "file_pattern": "coflein_wales.json",
        "format": "geojson",
        "license": "Open Government Licence",
        "attribution": "Royal Commission on Ancient Monuments of Wales",
    },
    # Luwian Studies
    "luwian_atlas": {
        "name": "Luwian Studies Site Atlas",
        "description": "Bronze Age Anatolia archaeological sites",
        "color": "#DC143C",  # Crimson
        "icon": "site",
        "category": "Regional Surveys",
        "file_pattern": "luwian_atlas.csv",
        "format": "csv",
        "license": "CC BY 4.0",
        "attribution": "Luwian Studies Foundation",
    },
    # Pre-Columbian Amazon — Peripato et al. 2023 (Science)
    "peru_amazon": {
        "name": "Pre-Columbian Amazon Sites",
        "description": "Pre-Columbian earthworks in the Amazon",
        "color": "#32CD32",  # Lime green
        "icon": "site",
        "category": "Regional Surveys",
        "file_pattern": "peru_amazon_raw.rds",
        "format": "rds",
        "license": "CC BY 4.0",
        "attribution": "Peripato et al. 2023 / Science",
    },
    # Maritime & Shipwrecks
    "shipwrecks_oxrep": {
        "name": "OXREP Shipwrecks",
        "description": "Ancient Mediterranean shipwrecks",
        "color": "#0066ff",  # Ocean Blue (shipwrecks)
        "icon": "ship",
        "category": "Maritime",
        "file_pattern": "shipwrecks_oxrep.json",
        "format": "json_sites",
        "license": "CC BY 4.0",
        "attribution": "Oxford Roman Economy Project",
    },
    # Numismatics
    "coins_nomisma": {
        "name": "Nomisma Coins",
        "description": "Ancient coin mints and finds",
        "color": "#d4af37",  # Gold
        "icon": "coin",
        "category": "Inscriptions & Coins",
        "file_pattern": "coins_nomisma.json",
        "format": "nomisma",
        "license": "CC BY 4.0",
        "attribution": "Nomisma.org",
    },
    # Environmental
    "volcanic_holvol": {
        "name": "HolVol Volcanic",
        "description": "Holocene volcanic eruptions",
        "color": "#ff0000",  # Bright Red (volcanic)
        "icon": "volcano",
        "category": "Natural Events",
        "file_pattern": "volcanic_holvol.json",
        "format": "json_sites",
        "license": "CC BY 4.0",
        "attribution": "HolVol Database",
    },
    "earth_impacts": {
        "name": "Earth Impact Database",
        "description": "Confirmed meteorite impact craters",
        "color": "#FF6B35",  # Orange-red (impact/explosion)
        "icon": "crater",
        "category": "Natural Events",
        "file_pattern": "earth_impacts.geojson",
        "format": "geojson_impacts",
        "license": "Public Domain",
        "attribution": "Earth Impact Database / Planetary and Space Science Centre",
        "priority": 26,
    },
    # NCEI Natural Hazards
    "ncei_earthquakes": {
        "name": "NCEI Significant Earthquakes",
        "description": "Significant earthquakes with impact data",
        "color": "#FF6347",  # Tomato red
        "icon": "shake",
        "category": "Natural Events",
        "file_pattern": "ncei_earthquakes.json",
        "format": "json_sites",
        "license": "Public Domain",
        "attribution": "NOAA NCEI Natural Hazards",
    },
    "ncei_tsunamis": {
        "name": "NCEI Tsunami Events",
        "description": "Tsunami source events",
        "color": "#1E90FF",  # Dodger blue (water)
        "icon": "wave",
        "category": "Natural Events",
        "file_pattern": "ncei_tsunamis.json",
        "format": "json_sites",
        "license": "Public Domain",
        "attribution": "NOAA NCEI Natural Hazards",
    },
    "ncei_tsunami_obs": {
        "name": "NCEI Tsunami Observations",
        "description": "Tsunami observation points",
        "color": "#4169E1",  # Royal blue
        "icon": "wave",
        "category": "Natural Events",
        "file_pattern": "ncei_tsunami_observations.json",
        "format": "json_sites",
        "license": "Public Domain",
        "attribution": "NOAA NCEI Natural Hazards",
    },
    "ncei_volcanoes": {
        "name": "NCEI Significant Volcanic Eruptions",
        "description": "Volcanic eruptions with impact data",
        "color": "#FF4500",  # Orange red
        "icon": "volcano",
        "category": "Natural Events",
        "file_pattern": "ncei_volcanoes.json",
        "format": "json_sites",
        "license": "Public Domain",
        "attribution": "NOAA NCEI Natural Hazards",
    },
    # 3D Models
    # Middle East & Africa
    "eamena": {
        "name": "EAMENA",
        "description": "Endangered archaeology MENA region",
        "color": "#d35400",  # Dark orange
        "icon": "pyramid",
        "category": "Archaeological Databases",
        "file_pattern": "eamena.json",
        "format": "eamena",  # Custom parser for nested geometry
        "license": "CC BY 4.0",
        "attribution": "EAMENA Database",
    },
    # Open Context
    "open_context": {
        "name": "Open Context",
        "description": "Open archaeological data",
        "color": "#2980b9",  # Strong blue
        "icon": "dig",
        "category": "Archaeological Databases",
        "file_pattern": "open_context.json",
        "format": "json_sites",
        "license": "CC BY 4.0",
        "attribution": "Open Context",
    },
    # Museum Collections (content sources - may have limited geo data)
    # Historical Maps (content source - bbox, not points)
}

# Site types to EXCLUDE from Wikidata and OSM (mostly medieval/modern)
# These are "historic" but not ancient (pre-1500 AD)
EXCLUDED_MODERN_TYPES = {
    # Religious buildings (mostly medieval/modern)
    "church",
    "cathedral",
    "chapel",
    "monastery",
    "abbey",
    "priory",
    "mosque",
    "synagogue",
    # Modern memorials
    "memorial",
    "cenotaph",
    "war_memorial",
    # Cemeteries (mostly modern)
    "cemetery",
    "grave_yard",
    "graveyard",
    # Industrial heritage
    "mine",
    "mill",
    "factory",
    "industrial",
    # Transportation
    "railway",
    "railway_station",
    "station",
    "bridge",  # Many modern bridges tagged historic
    # Misc modern
    "cannon",
    "tank",
    "aircraft",
    "ship",  # Modern ships as monuments
    "milestone",
    "boundary_stone",
    "wayside_cross",
    "wayside_shrine",
}

# Site types that ARE ancient (whitelist for when we want to be strict)
ANCIENT_SITE_TYPES = {
    "archaeological_site",
    "ruin",
    "ruins",
    "tomb",
    "tumulus",
    "barrow",
    "dolmen",
    "menhir",
    "stone_circle",
    "megalith",
    "fort",
    "hillfort",
    "castle",  # Medieval but often on ancient sites
    "temple",
    "settlement",
    "city",
    "amphitheatre",
    "theatre",
    "aqueduct",
    "roman",
    "celtic",
    "prehistoric",
    "neolithic",
    "bronze_age",
    "iron_age",
    "ancient",
}


def parse_wkt_point(wkt: str) -> tuple[float | None, float | None]:
    """Parse WKT Point string like 'Point(lon lat)' -> (lat, lon).

    Uses shared utility but swaps order to return (lat, lon) for compatibility.
    """
    lon, lat = _parse_wkt_point(wkt)
    if lon is not None and lat is not None:
        return lat, lon
    return None, None


def extract_id_from_uri(uri: str) -> str:
    """Extract ID from URI like 'http://wikidata.org/entity/Q123' -> 'Q123'."""
    if not uri:
        return ""
    return uri.rstrip("/").split("/")[-1]


def get_centroid(geometry: dict) -> tuple[float | None, float | None]:
    """Get centroid from GeoJSON geometry -> (lat, lon).

    Uses shared utility but swaps order to return (lat, lon) for compatibility.
    """
    lon, lat = _get_centroid(geometry)
    if lon is not None and lat is not None:
        return lat, lon
    return None, None


def enrich_country(record: dict) -> dict:
    """Add country field if missing, using coordinates for reverse geocoding.

    Args:
        record: Site record dict with lat/lon fields

    Returns:
        Record with country field populated (if it was missing and could be determined)
    """
    # Ensure country is a valid string or None (fix SQLAlchemy binding issues)
    existing_country = record.get("country")
    if existing_country is not None:
        if isinstance(existing_country, str) and existing_country.strip():
            record["country"] = existing_country.strip()[:100]
            return record
        else:
            # Invalid country value (empty string, non-string) - try enrichment
            record["country"] = None

    lat = record.get("lat")
    lon = record.get("lon")

    if lat is not None and lon is not None:
        country = lookup_country(lat, lon)
        if country and isinstance(country, str):
            record["country"] = country[:100]  # Limit to field size

    return record


def record_qids(record: dict) -> list[str]:
    """The Wikidata items a parsed record carries in `raw_data`: `wikidata_id` (the Wikidata
    source) and `wikidata` (OpenStreetMap's tag, ToposText's field) - what `label_scope` reads for
    a Viking subject."""
    raw = record.get("raw_data") or {}
    return [str(raw[key]) for key in ("wikidata_id", "wikidata") if raw.get(key)]


def _check_site_foreign_keys(session) -> None:
    """Refuse an unsafe replacement. Only the API boot and migrations own the schema."""
    constraints = session.execute(
        text("""
            SELECT child.relname AS child_table, column_info.attname AS child_column,
                   child.relnamespace = parent.relnamespace AS same_schema,
                   fk.confdeltype AS delete_action, column_info.attnotnull AS required
            FROM pg_constraint fk
            JOIN pg_class child ON child.oid = fk.conrelid
            JOIN pg_class parent ON parent.oid = fk.confrelid
            JOIN pg_attribute column_info ON column_info.attrelid = fk.conrelid
                AND column_info.attnum = ANY(fk.conkey)
            WHERE fk.contype = 'f' AND fk.confrelid = 'unified_sites'::regclass
        """)
    )
    for fk in constraints:
        owned = (
            fk.same_schema
            and fk.child_table in SITE_OWNED_CASCADE_TABLES
            and fk.child_column == "site_id"
        )
        if owned and fk.delete_action == "c":
            continue
        if not owned and fk.delete_action == "n" and not fk.required:
            continue
        expected = "ON DELETE CASCADE" if owned else "a nullable column with ON DELETE SET NULL"
        raise RuntimeError(
            f"Unsafe FK to unified_sites from {fk.child_table}.{fk.child_column}: "
            f"expected {expected}. Resolve via the API schema policy (api/boot_schema.py) "
            "and migrations before reloading."
        )


def _file_pattern(config: dict) -> str:
    return config.get("file_pattern", "*.json")


def _switched_off_sources() -> dict[str, str]:
    """Every source whose ingester is switched off, with the reason. Nothing downloads its file."""
    # Imported here: only a full load needs the ingesters and their packages.
    from pipeline import ingesters

    exported = [getattr(ingesters, name) for name in ingesters.__all__]
    return {
        cls.source_id: cls.unavailable_reason
        for cls in exported
        if issubclass(cls, ingesters.BaseIngester) and not cls.available
    }


class UnifiedLoader:
    """Loads all raw data sources into the unified_sites table."""

    def __init__(self, skip_backup: bool = False):
        self.raw_dir = settings.pipeline.data_raw_dir
        self.stats = {}
        self.skip_backup = skip_backup

    def load_all(
        self, source_filter: str | None = None, batch_size: int = 5000, skip_loaded: bool = False
    ):
        """Load all ingestable sources or a specific unprotected source."""
        self.stats.clear()
        if source_filter is None:
            switched_off = _switched_off_sources()
            sources_to_load = []
            for source_id, config in SOURCE_CONFIG.items():
                if source_id in PROTECTED_SOURCES:
                    continue
                if source_id in switched_off and self._raw_file(source_id, config) is None:
                    logger.warning(
                        f"Left out, stored records stay: {source_id} is switched off and has no "
                        f"raw file ({switched_off[source_id]})"
                    )
                    continue
                sources_to_load.append(source_id)
        elif source_filter in PROTECTED_SOURCES:
            raise ValueError(f"Cannot reload protected source: {source_filter}")
        elif source_filter not in SOURCE_CONFIG:
            raise ValueError(f"Unknown source: {source_filter!r}")
        else:
            sources_to_load = [source_filter]

        # Check the requested files before starting any replacement.
        # With --skip-loaded only a source actually selected needs a file.
        if not skip_loaded:
            for source_id in sources_to_load:
                self._source_input(source_id, SOURCE_CONFIG[source_id])

        # Create backup before any destructive operations
        if not self.skip_backup:
            from pipeline.backup import create_backup

            logger.info("Creating backup before loading sources...")
            backup = create_backup(include_db=True, include_contributions=True)
            if not backup.success:
                raise RuntimeError(f"Backup failed - aborting: {backup.error}")
            logger.info(f"Backup created: {backup.backup_id}")

        with get_session() as session:
            metadata_only = set(SOURCE_CONFIG).difference(sources_to_load)
            # Get existing record counts if skip_loaded is enabled
            existing_counts = {}
            if skip_loaded:
                result = session.execute(
                    text(
                        "SELECT source_id, COUNT(*) as count FROM unified_sites GROUP BY source_id"
                    )
                )
                existing_counts = {row.source_id: row.count for row in result}

            for source_id in sources_to_load:
                # Skip if already loaded
                if skip_loaded and source_id in existing_counts and existing_counts[source_id] > 0:
                    metadata_only.add(source_id)
                    logger.info(
                        f"Skipping {source_id} - already has {existing_counts[source_id]:,} records"
                    )
                    self.stats[source_id] = {
                        "success": True,
                        "count": existing_counts[source_id],
                        "skipped": True,
                    }
                    continue

                config = SOURCE_CONFIG[source_id]
                logger.info(f"\n{'=' * 60}")
                logger.info(f"Loading {config['name']} ({source_id})")
                logger.info(f"{'=' * 60}")

                _check_site_foreign_keys(session)
                try:
                    # The definition, rows, effects on related tables and count
                    # become visible together, including during a full rebuild.
                    self._init_source_meta(session, {source_id})
                    count = self._load_source(session, source_id, config, batch_size)
                    updated = session.execute(
                        text(
                            "UPDATE source_meta SET record_count = :count, last_loaded = NOW() WHERE id = :id"
                        ),
                        {"count": count, "id": source_id},
                    )
                    if affected_rows(updated) != 1:
                        raise RuntimeError(f"Missing metadata update for {source_id}")
                    session.commit()
                    self.stats[source_id] = {"success": True, "count": count}
                    logger.info(f"Loaded {count:,} records from {source_id}")

                except Exception as e:
                    logger.error(f"Failed to load {source_id}: {e}")
                    self.stats[source_id] = {"success": False, "error": str(e)}
                    session.rollback()

            # Keep the source catalogue complete even for a partial import.
            if metadata_only and all(status["success"] for status in self.stats.values()):
                self._init_source_meta(session, metadata_only)

        self._print_summary()
        failures = [source for source, status in self.stats.items() if not status["success"]]
        if failures:
            raise RuntimeError(f"Failed to load sources: {', '.join(failures)}")

    def _init_source_meta(self, session, source_ids: set[str] | None = None):
        """Initialize source definitions inside the caller's transaction."""
        for source_id, config in SOURCE_CONFIG.items():
            if source_ids is not None and source_id not in source_ids:
                continue
            # Determine if this is the primary source
            is_primary = config.get("is_primary", False)
            enabled_by_default = config.get("enabled_by_default", False)
            priority = config.get("priority", list(SOURCE_CONFIG.keys()).index(source_id) + 1)

            stmt = (
                insert(SourceMeta)
                .values(
                    id=source_id,
                    name=config["name"],
                    description=config.get("description"),
                    color=config.get("color"),
                    icon=config.get("icon"),
                    category=config.get("category"),
                    license=config.get("license"),
                    attribution=config.get("attribution"),
                    enabled=True,
                    is_primary=is_primary,
                    enabled_by_default=enabled_by_default,
                    priority=priority,
                )
                .on_conflict_do_update(
                    index_elements=["id"],
                    set_={
                        "name": config["name"],
                        "description": config.get("description"),
                        "color": config.get("color"),
                        "icon": config.get("icon"),
                        "category": config.get("category"),
                        "is_primary": is_primary,
                        "enabled_by_default": enabled_by_default,
                        "priority": priority,
                    },
                )
            )
            session.execute(stmt)

    def _raw_file(self, source_id: str, config: dict) -> Path | None:
        """The downloaded file of a source."""
        files = (self.raw_dir / source_id).glob(_file_pattern(config))
        return next((path for path in files if path.is_file()), None)

    def _source_input(
        self, source_id: str, config: dict
    ) -> tuple[Path, Callable[[Path, str, dict], Iterator[dict]]]:
        """Resolve the input file and parser before deleting any stored records."""
        data_file = self._raw_file(source_id, config)
        if data_file is None:
            source_dir = self.raw_dir / source_id
            raise FileNotFoundError(f"No files matching {_file_pattern(config)} in {source_dir}")
        if data_file.stat().st_size == 0:
            raise ValueError(f"Empty source file: {data_file}")
        format_type = config.get("format", "json_sites")
        parser = getattr(self, f"_parse_{format_type}", None)
        if parser is None:
            raise ValueError(f"{source_id}: no parser for format {format_type}")
        return data_file, parser

    def _load_source(self, session, source_id: str, config: dict, batch_size: int) -> int:
        """Load a single source into unified_sites."""
        data_file, parser = self._source_input(source_id, config)
        logger.info(f"Reading {data_file}")

        # Deleting a large source takes longer than the connection's statement limit: every row
        # is checked against each foreign key onto unified_sites. Until the commit that limit
        # bounds only the wait for another session's lock. A blocked delete, parser error or
        # failed metadata update rolls back the entire replacement.
        session.execute(
            text("SELECT set_config('lock_timeout', current_setting('statement_timeout'), true)")
        )
        session.execute(text("SET LOCAL statement_timeout = 0"))
        session.execute(
            text(
                "UPDATE unified_sites SET parent_site_id = NULL WHERE source_id = :sid AND parent_site_id IS NOT NULL"
            ),
            {"sid": source_id},
        )
        session.execute(
            text("DELETE FROM unified_sites WHERE source_id = :sid"),
            {"sid": source_id},
        )

        # Load records in batches
        batch = []
        total = 0
        enriched_count = 0
        filtered_by_date = 0
        held_by_label = 0

        for record in parser(data_file, source_id, config):
            if record:
                # Normalize site_type to lowercase for consistent filtering
                if record.get("site_type"):
                    record["site_type"] = normalize_site_type(record["site_type"])

                # Enrich country field via reverse geocoding if missing
                if not record.get("country"):
                    original_country = record.get("country")
                    record = enrich_country(record)
                    if record.get("country") and record.get("country") != original_country:
                        enriched_count += 1

                # GLOBAL SCOPE RULE - Applied to ALL sources (the label rule D58,
                # pipeline/normalizers/dates.py): the medieval Old World (Europe,
                # Byzantium) <= 500 AD, every other region <= 1500 AD, a Viking
                # subject out. A record the label decides (a borderline country,
                # dated 500-1500) is held: the loader asks no verdict on its subject.
                scope = label_scope(record, record_qids(record))
                if scope != LABEL_IN_SCOPE:
                    if scope == LABEL_QUESTION:
                        held_by_label += 1
                    else:
                        filtered_by_date += 1
                    continue  # Skip this record entirely

                batch.append(record)

            if len(batch) >= batch_size:
                total += self._insert_batch(session, batch)
                logger.info(f"  Inserted {total:,} records...")
                batch = []

        # Insert remaining
        if batch:
            total += self._insert_batch(session, batch)

        if enriched_count > 0:
            logger.info(f"  Enriched {enriched_count:,} records with country data")

        if filtered_by_date > 0:
            logger.info(
                f"  Filtered {filtered_by_date:,} records by the scope rule "
                "(>500 AD in Europe and Byzantium, >1500 AD elsewhere, Viking subjects)"
            )
        if held_by_label > 0:
            logger.info(
                f"  Held {held_by_label:,} records the label decides "
                "(a borderline country, dated 500-1500 AD: no verdict on the subject)"
            )

        if total == 0:
            raise ValueError(f"{source_id}: no eligible rows inserted, refusing empty replacement")
        return total

    def _insert_batch(self, session, records: list[dict]) -> int:
        """Insert a batch of records using bulk insert."""
        if not records:
            return 0

        # Sanitize records to fix SQLAlchemy binding issues
        # All records must have the same keys for bulk insert
        # Explicitly set missing optional fields to None
        optional_string_fields = [
            "country",
            "description",
            "thumbnail_url",
            "source_url",
            "period_name",
        ]
        sanitized = []
        for record in records:
            clean = dict(record)  # Copy the record
            for field in optional_string_fields:
                value = clean.get(field)
                # Convert empty/invalid strings to None, and ensure field exists
                if value is not None and isinstance(value, str) and value.strip():
                    clean[field] = value.strip()
                else:
                    clean[field] = None  # Explicitly set to None (including missing fields)
            sanitized.append(clean)

        stmt = insert(UnifiedSite).values(sanitized)
        stmt = stmt.on_conflict_do_nothing(index_elements=["source_id", "source_record_id"])
        inserted = affected_rows(session.execute(stmt))
        if inserted < 0:
            raise RuntimeError("Database did not report how many rows the batch inserted")
        return inserted

    # ===== PARSERS FOR EACH FORMAT =====

    def _parse_csv(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse CSV format with auto-detected column mapping."""
        LAT_COLS = ["reprLat", "latitude", "lat", "y"]
        LON_COLS = ["reprLong", "longitude", "lon", "lng", "x"]
        NAME_COLS = ["title", "name", "site_name", "sitename", "label"]
        ID_COLS = ["id", "uid", "place_key", "record_id", "site_id"]

        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []

            lat_col = next((c for c in LAT_COLS if c in headers), None)
            lon_col = next((c for c in LON_COLS if c in headers), None)
            name_col = next((c for c in NAME_COLS if c in headers), None)
            id_col = next((c for c in ID_COLS if c in headers), None)

            if not lat_col or not lon_col:
                logger.warning(f"{source_id}: No lat/lon columns found in {headers}")
                return

            for row in reader:
                try:
                    lat = float(row.get(lat_col, ""))
                    lon = float(row.get(lon_col, ""))
                except (ValueError, TypeError):
                    continue

                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    continue

                name = row.get(name_col, "").strip() if name_col else ""
                if not name:
                    continue

                record_id = row.get(id_col, "") if id_col else ""
                if not record_id:
                    record_id = hashlib.md5(f"{source_id}:{name}:{lat}:{lon}".encode()).hexdigest()[
                        :12
                    ]

                period_end = parse_year(
                    row.get("maxDate", row.get("period_end", row.get("date_end")))
                )
                period_start = parse_year(
                    row.get("minDate", row.get("period_start", row.get("date_start")))
                )

                # Build source_url from row or source-specific pattern
                source_url = row.get("full_url", row.get("url", row.get("source_url", "")))
                if source_id == "pleiades" and row.get("path"):
                    source_url = f"https://pleiades.stoa.org{row['path']}"

                yield {
                    "source_id": source_id,
                    "source_record_id": str(record_id),
                    "name": name[:500],
                    "name_normalized": normalize_name(name)[:500],
                    "lat": lat,
                    "lon": lon,
                    "site_type": self._normalize_type(
                        row.get("featureTypes", row.get("site_type", row.get("type", "")))
                    ),
                    "period_start": period_start,
                    "period_end": period_end,
                    "period_name": (
                        row.get("timePeriods", row.get("period_name", ""))[:100] or None
                    ),
                    "country": (
                        row.get("province", row.get("region", row.get("country", "")))[:100] or None
                    ),
                    "description": (row.get("description", "")[:2000] or None),
                    "source_url": source_url[:500] if source_url else None,
                }

    def _parse_geojson(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse GeoJSON FeatureCollection."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        features = data.get("features", [])

        for feature in features:
            props = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}

            lat, lon = get_centroid(geometry)
            if lat is None or lon is None:
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            # Extract name based on source
            if source_id == "dare":
                name = props.get("name") or props.get("ancient", "")
                record_id = props.get("id", "")
                site_type = self._normalize_type(props.get("type", ""))
                source_url = f"https://dare.ht.lu.se/places/{record_id}"
            elif source_id == "unesco":
                name = props.get("name_en") or props.get("full_name", "")
                record_id = str(props.get("id_no", props.get("OBJECTID", "")))
                site_type = "heritage_site"
                source_url = f"https://whc.unesco.org/en/list/{record_id}" if record_id else ""
            elif source_id == "historic_england":
                name = props.get("Name", "")
                record_id = str(props.get("ListEntry", props.get("OBJECTID", "")))
                site_type = "scheduled_monument"
                source_url = props.get(
                    "hyperlink",
                    f"https://historicengland.org.uk/listing/the-list/list-entry/{record_id}",
                )
            elif source_id == "ireland_nms":
                name = props.get("MONUMENT_CLASS", props.get("TOWNLAND", ""))
                record_id = props.get("ENTITY_ID", props.get("SMRS", ""))
                site_type = self._normalize_type(props.get("MONUMENT_CLASS", ""))
                source_url = props.get("WEBSITE_LINK", "")
            elif source_id == "canmore_scotland":
                name = props.get("NMRSNAME", "")
                record_id = str(props.get("CANMOREID", ""))
                site_type = self._normalize_type(props.get("SITETYPE", ""))
                source_url = f"https://canmore.org.uk/site/{record_id}" if record_id else ""
            elif source_id == "coflein_wales":
                name = props.get("name", "")
                record_id = str(feature.get("id", ""))
                site_type = self._normalize_type(props.get("site_type", ""))
                source_url = ""
            elif source_id == "vici_org":
                name = props.get("title", "")
                record_id = str(feature.get("id", ""))
                site_type = self._normalize_type(str(props.get("kind", "")))
                vici_url = props.get("url", "")
                source_url = f"https://vfreitag.de{vici_url}" if vici_url else ""
            elif source_id == "list_inscriptions":
                name = props.get("place", props.get("province", "Unknown inscription"))
                record_id = str(props.get("LIST-ID", ""))
                site_type = "inscription"
                source_url = (
                    f"https://www.inscriptions.info/inscription/{record_id}" if record_id else ""
                )
            else:
                name = props.get("name", props.get("title", "Unknown"))
                record_id = str(props.get("id", props.get("OBJECTID", "")))
                site_type = self._normalize_type(props.get("type", ""))
                source_url = props.get("hyperlink", props.get("url", ""))

            if not name:
                continue

            yield {
                "source_id": source_id,
                "source_record_id": str(record_id),
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": site_type,
                "country": props.get("country", props.get("COUNTY", ""))[:100]
                if props.get("country") or props.get("COUNTY")
                else None,
                "description": props.get("description", props.get("short_description_en", ""))[
                    :2000
                ]
                if props.get("description") or props.get("short_description_en")
                else None,
                "source_url": source_url[:500] if source_url else None,
                "raw_data": {k: v for k, v in props.items() if k not in ("name", "description")},
            }

    def _parse_geojson_impacts(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse Earth Impact Database GeoJSON format."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        features = data.get("features", [])
        logger.info(f"Parsing {len(features)} impact craters")

        for idx, feature in enumerate(features):
            props = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}

            lat, lon = get_centroid(geometry)
            if lat is None or lon is None:
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            name = props.get("crater_name", "").strip()
            if not name:
                continue

            # Build location string
            state = props.get("state", "")
            country = props.get("country", "")
            location = f"{state}, {country}" if state else country

            # Build description with crater details
            diameter = props.get("diameter_km")
            age = props.get("age_millions_years_ago", "")
            target_rock = props.get("target_rock", "")
            bolid_type = props.get("bolid_type", "")

            desc_parts = []
            if diameter:
                desc_parts.append(f"Diameter: {diameter} km")
            if age:
                desc_parts.append(f"Age: {age} million years ago")
            if target_rock:
                desc_parts.append(f"Target rock: {target_rock}")
            if bolid_type:
                desc_parts.append(f"Meteorite type: {bolid_type}")
            description = "; ".join(desc_parts) if desc_parts else None

            yield {
                "source_id": source_id,
                "source_record_id": f"impact_{idx:04d}",
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": "impact_crater",
                "country": location[:100] if location else None,
                "description": description[:2000] if description else None,
                "source_url": props.get("url", "")[:500] if props.get("url") else None,
                # No period_start/period_end - geological timescales don't fit archaeological filtering
                "raw_data": {
                    "diameter_km": diameter,
                    "age_millions_years_ago": age,
                    "target_rock": target_rock,
                    "bolid_type": bolid_type,
                    "exposed": props.get("exposed"),
                    "drilled": props.get("drilled"),
                },
            }

    def _parse_geojson_ancient_nerds(
        self, path: Path, source_id: str, config: dict
    ) -> Iterator[dict]:
        """Parse Ancient Nerds original GeoJSON format with rich descriptions."""
        # Period mapping from text to numeric years
        PERIOD_MAPPING = {
            "< 4500 BC": (-10000, -4500),
            "before 4500 BC": (-10000, -4500),
            "4500 - 3000 BC": (-4500, -3000),
            "3000 - 1500 BC": (-3000, -1500),
            "1500 - 500 BC": (-1500, -500),
            "500 BC - 1 AD": (-500, 1),
            "1 - 500 AD": (1, 500),
            "500 - 1000 AD": (500, 1000),
            "1000 - 1500 AD": (1000, 1500),
            "> 1500 AD": (1500, 2100),
        }

        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        features = data.get("features", [])
        logger.info(f"Parsing {len(features)} Ancient Nerds original sites")

        for idx, feature in enumerate(features):
            props = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}

            lat, lon = get_centroid(geometry)
            if lat is None or lon is None:
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            # Extract fields from the original schema
            name = props.get("Title", "").strip()
            if not name:
                continue

            # Generate stable ID
            record_id = f"an_{idx:05d}"

            # Get rich description (the key feature!)
            description = props.get("Description", "")

            # Get period and parse to years
            period_name = props.get("Period", "")
            period_start, period_end = PERIOD_MAPPING.get(period_name, (None, None))

            # Fallback: parse Year field when Period bucket didn't give a start date
            if period_start is None:
                year_text = props.get("Year", "")
                if year_text:
                    parsed = parse_year(year_text)
                    if parsed is not None:
                        period_start = parsed

            # Get category/site type - preserve original compound category names
            category = props.get("Category", "")
            site_type = self._clean_ancient_nerds_category(category)

            # Get location (country)
            country = props.get("Location", "")

            # Get source URL (Wikipedia)
            source_url = props.get("Source", "")

            # Get image URL - store in raw_data
            image_url = props.get("Images", "")

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": site_type,
                "period_start": period_start,
                "period_end": period_end,
                "period_name": period_name[:100] if period_name else None,
                "country": country[:100] if country else None,
                "description": description[:5000]
                if description
                else None,  # Allow longer descriptions
                "thumbnail_url": image_url[:500] if image_url else None,
                "source_url": source_url[:500] if source_url else None,
                "raw_data": {
                    "title": name,
                    "description": description,
                    "category": category,
                    "category_multi": props.get("Category (multi)", ""),
                    "location": country,
                    "year": props.get("Year", ""),
                    "period": period_name,
                    "source": source_url,
                    "image": image_url,
                },
            }

    def _parse_wikidata(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse Wikidata SPARQL results."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        results = data.get("results", [])
        seen_ids = set()  # Dedupe

        for item in results:
            item_uri = item.get("item", {}).get("value", "")
            record_id = extract_id_from_uri(item_uri)

            if not record_id or record_id in seen_ids:
                continue
            seen_ids.add(record_id)

            coord = item.get("coord", {}).get("value", "")
            lat, lon = parse_wkt_point(coord)

            if lat is None or lon is None:
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            name = item.get("itemLabel", {}).get("value", "")
            if not name:
                continue

            # Get site type and filter out modern types
            site_type = self._normalize_type(item.get("_type_name", ""))
            if site_type and site_type.lower() in EXCLUDED_MODERN_TYPES:
                continue  # Skip modern heritage sites

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": site_type,
                "country": item.get("countryLabel", {}).get("value", "")[:100]
                if item.get("countryLabel")
                else None,
                "description": item.get("itemDescription", {}).get("value", "")[:2000]
                if item.get("itemDescription")
                else None,
                "source_url": item_uri,
                "raw_data": {"wikidata_id": record_id},
            }

    def _parse_osm(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse OpenStreetMap historic elements."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        elements = data.get("elements", [])

        for elem in elements:
            lat = elem.get("lat")
            lon = elem.get("lon")

            # For ways/relations, try center
            if lat is None and "center" in elem:
                lat = elem["center"].get("lat")
                lon = elem["center"].get("lon")

            if lat is None or lon is None:
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            tags = elem.get("tags", {})
            name = tags.get("name", tags.get("name:en", ""))
            if not name:
                continue

            record_id = f"{elem.get('type', 'node')}_{elem.get('id', '')}"
            historic_type = tags.get("historic", tags.get("historic_type", ""))
            site_type = self._normalize_type(historic_type)

            # Filter out modern heritage types (churches, memorials, etc.)
            if site_type and site_type.lower() in EXCLUDED_MODERN_TYPES:
                continue  # Skip modern historic sites

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": site_type,
                "description": tags.get("description", "")[:2000]
                if tags.get("description")
                else None,
                "source_url": f"https://www.openstreetmap.org/{elem.get('type', 'node')}/{elem.get('id', '')}",
                "raw_data": {
                    "osm_type": elem.get("type"),
                    "osm_id": elem.get("id"),
                    "wikidata": tags.get("wikidata"),
                    "wikipedia": tags.get("wikipedia"),
                    "historic": historic_type,
                },
            }

    def _parse_json_places(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse ToposText places JSON."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        places = data.get("places", [])

        for place in places:
            lat = place.get("lat")
            lon = place.get("lon")

            if lat is None or lon is None:
                # Try geometry
                geom = place.get("geometry") or {}
                if geom:
                    lat, lon = get_centroid(geom)

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (ValueError, TypeError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            name = place.get("name", "")
            if not name:
                continue

            # Extract ToposText ID from URL
            tt_url = place.get("ToposText", "")
            record_id = tt_url.split("/")[-1] if tt_url else place.get("id", str(uuid.uuid4())[:8])

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": self._normalize_type(place.get("type", "")),
                "country": place.get("country", place.get("region", ""))[:100]
                if place.get("country") or place.get("region")
                else None,
                "description": place.get("description", "")[:2000]
                if place.get("description")
                else None,
                "source_url": tt_url or f"https://topostext.org/place/{record_id}",
                "raw_data": {
                    "pleiades": place.get("Pleiades"),
                    "wikidata": place.get("Wikidata"),
                    "references": place.get("references"),
                    "greek": place.get("Greek"),
                },
            }

    def _parse_json_sites(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse generic JSON sites format."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        # Find the array of sites (could be under different keys)
        sites = []
        for key in [
            "sites",
            "records",
            "items",
            "features",
            "results",
            "objects",
            "data",
            "inscriptions",
            "models",
            "boundaries",
            "eruptions",
            "shipwrecks",
            "wrecks",
            "earthquakes",
            "tsunamis",
            "volcanoes",
            "observations",
        ]:
            if key in data:
                sites = data[key]
                break

        if not sites and isinstance(data, list):
            sites = data

        for site in sites:
            # Handle GeoJSON features: merge properties into site for easier access
            if "properties" in site and isinstance(site.get("properties"), dict):
                props = site["properties"]
                # Merge properties but keep geometry at top level
                site = {**props, "geometry": site.get("geometry")}

            lat = site.get("lat", site.get("latitude", site.get("localityY")))
            lon = site.get("lon", site.get("lng", site.get("longitude", site.get("localityX"))))

            # Try geometry
            if lat is None or lon is None:
                geom = site.get("geometry") or {}
                if geom:
                    lat, lon = get_centroid(geom)

            # Try coordinates array
            if lat is None or lon is None:
                coords = site.get("coordinates", site.get("coords", []))
                if coords and len(coords) >= 2:
                    lat, lon = coords[1], coords[0]  # GeoJSON order

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (ValueError, TypeError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            name = (
                site.get("name")
                or site.get("title")
                or site.get("label")
                or site.get("volcano_name")
                or site.get("site_name")
                or site.get("location_name")
                or site.get("localityName")
                or ""
            )
            if not name:
                continue

            record_id = (
                site.get("id")
                or site.get("_id")
                or site.get("uid")
                or hashlib.md5(f"{source_id}:{name}:{lat}:{lon}".encode()).hexdigest()[:12]
            )
            record_id = str(record_id)

            # Determine site_type - special handling for NCEI sources that don't have type in records
            raw_type = site.get(
                "type", site.get("site_type", site.get("category", site.get("localityType", "")))
            )
            if not raw_type:
                # Derive type from source_id for NCEI sources
                ncei_type_map = {
                    "ncei_earthquakes": "earthquake",
                    "ncei_tsunamis": "tsunami",
                    "ncei_tsunami_obs": "tsunami_observation",
                    "ncei_volcanoes": "volcanic_eruption",
                }
                raw_type = ncei_type_map.get(source_id, "")
            site_type = self._normalize_type(raw_type)

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": site_type,
                "period_start": self._derive_period_start(source_id, site),
                "period_end": parse_year(
                    site.get(
                        "date_end",
                        site.get("period_end", site.get("year_end", site.get("date_sunk_end"))),
                    )
                ),
                "country": site.get("country", site.get("region", ""))[:100]
                if site.get("country") or site.get("region")
                else None,
                "description": self._build_description(site),
                "source_url": site.get("url", site.get("source_url", site.get("link", "")))[:500]
                if site.get("url") or site.get("source_url") or site.get("link")
                else None,
                "thumbnail_url": self._extract_thumbnail(site),
                "raw_data": {
                    k: v for k, v in site.items() if k not in ("name", "lat", "lon", "description")
                },
            }

    def _parse_arachne(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse Arachne results."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        results = data.get("results", [])

        for item in results:
            # Get location from places array
            places = item.get("places", [])
            if not places:
                continue

            loc = places[0].get("location", {})
            lat = loc.get("lat")
            lon = loc.get("lon")

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (ValueError, TypeError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            name = item.get("title", "")
            if not name:
                continue

            record_id = str(item.get("entityId", ""))

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": self._normalize_type(item.get("type", "")),
                "country": places[0].get("country", "")[:100] if places[0].get("country") else None,
                "description": item.get("subtitle", "")[:2000] if item.get("subtitle") else None,
                "source_url": item.get("@id", f"https://arachne.dainst.org/entity/{record_id}"),
                "thumbnail_url": f"https://arachne.dainst.org/data/image/thumb/{item.get('thumbnailId')}"
                if item.get("thumbnailId")
                else None,
                "raw_data": {
                    "entity_id": record_id,
                    "type": item.get("type"),
                    "locality": places[0].get("locality"),
                },
            }

    def _parse_eamena(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse EAMENA (Endangered Archaeology of MENA) data with nested geometry."""

        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        results = data.get("results", [])

        for item in results:
            record_id = item.get("resourceinstanceid", "")
            if not record_id:
                continue

            name = item.get("displayname", "")
            if not name:
                continue

            # Extract geometry from nested resource structure
            resource = item.get("resource", {})
            geometry_list = resource.get("Geometry", [])

            lat, lon = None, None
            for geom_entry in geometry_list:
                geom_expr = geom_entry.get("Geometric Place Expression", {})
                geom_str = geom_expr.get("@value", "")

                if geom_str:
                    try:
                        # Parse stringified GeoJSON — data uses Python dict syntax (single quotes)
                        try:
                            geom_data = json.loads(geom_str)
                        except (ValueError, json.JSONDecodeError):
                            # Arches API sometimes returns Python dict syntax (single quotes)
                            geom_data = json.loads(geom_str.replace("'", '"'))
                        features = geom_data.get("features", [])
                        if features:
                            geometry = features[0].get("geometry", {})
                            lat, lon = get_centroid(geometry)
                            if lat is not None:
                                break
                    except (ValueError, SyntaxError):
                        continue

            if lat is None or lon is None:
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            # Extract additional info from resource
            description = item.get("displaydescription", "")

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": "archaeological_site",
                "description": description[:2000] if description else None,
                "source_url": f"https://database.eamena.org/report/{record_id}",
                "raw_data": {"eamena_id": name},
            }

    def _parse_nomisma(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse Nomisma coin data (mints and finds)."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        # Process mints (ancient coin minting locations)
        for mint in data.get("mints", []):
            lat = mint.get("lat")
            lon = mint.get("lon")

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (ValueError, TypeError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            name = mint.get("name", "")
            if not name:
                continue

            yield {
                "source_id": source_id,
                "source_record_id": mint.get("id", ""),
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": "mint",
                "period_start": parse_year(mint.get("start_date")),
                "period_end": parse_year(mint.get("end_date")),
                "description": mint.get("definition", "")[:2000]
                if mint.get("definition")
                else None,
                "source_url": mint.get("uri", ""),
                "raw_data": {
                    "type": "mint",
                    "broader": mint.get("broader"),
                },
            }

        # Process finds (coin find locations)
        for find in data.get("finds", []):
            lat = find.get("lat")
            lon = find.get("lon")

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (ValueError, TypeError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            # Finds don't have names, create from ID
            record_id = find.get("id", "")
            name = f"Coin find {record_id.split('_')[-1][:8]}" if record_id else "Coin find"

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": "coin_find",
                "period_start": parse_year(find.get("start_date")),
                "period_end": parse_year(find.get("end_date")),
                "source_url": find.get("uri", ""),
                "raw_data": {
                    "type": "find",
                    "denomination_uri": find.get("denomination_uri"),
                    "material_uri": find.get("material_uri"),
                    "mint_uri": find.get("mint_uri"),
                },
            }

    # GeoNames feature codes — ancient/archaeological only
    # Removed: CH (churches 260k), CMTY (cemeteries 155k), FRST (fortresses 91k),
    # MSTY (monasteries 42k), BDG (bridges 41k), SHRN (shrines 28k),
    # MSQE (mosques 10k), SQR (squares 5k), STDM (stadiums 3k),
    # CVNT, ABB, CTHDRL, OBPT — all medieval/modern bulk
    GEONAMES_ARCHAEOLOGICAL_CODES: set[str] = {
        "ANS",
        "RUIN",
        "RUINS",
        "HSTS",
        "TMPL",
        "PYR",
        "PYRS",
        "AMTH",
        "CSTL",
        "FRT",
        "PAL",
        "TOWR",
        "WALL",
        "THTR",
        "BTHS",
        "AQDC",
        "CAVE",
        "TMB",
        "GRVE",
        "MNMT",
        "CMPL",
    }

    def _parse_geonames_tsv(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse GeoNames TSV format, filtering for archaeological feature codes."""
        # GeoNames columns: geonameid, name, asciiname, alternatenames, latitude, longitude,
        # feature class, feature code, country code, cc2, admin1, admin2, admin3, admin4,
        # population, elevation, dem, timezone, modification date

        with open(path, encoding="utf-8") as f:
            for line in f:
                parts = line.strip().split("\t")
                if len(parts) < 8:
                    continue

                feature_code = parts[7] if len(parts) > 7 else ""
                if feature_code not in self.GEONAMES_ARCHAEOLOGICAL_CODES:
                    continue

                try:
                    lat = float(parts[4])
                    lon = float(parts[5])
                except (ValueError, IndexError):
                    continue

                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    continue

                name = parts[1] or parts[2]  # name or asciiname
                if not name:
                    continue

                record_id = parts[0]
                feature_class = parts[6] if len(parts) > 6 else ""
                feature_code = parts[7] if len(parts) > 7 else ""
                country = parts[8] if len(parts) > 8 else ""

                # Map GeoNames feature codes to site types
                site_type = self._map_geonames_type(feature_class, feature_code)

                # Filter out modern types (same filter as Wikidata/OSM)
                if site_type and site_type.lower() in EXCLUDED_MODERN_TYPES:
                    continue

                yield {
                    "source_id": source_id,
                    "source_record_id": record_id,
                    "name": name[:500],
                    "name_normalized": normalize_name(name)[:500],
                    "lat": lat,
                    "lon": lon,
                    "site_type": site_type,
                    "country": country[:100] if country else None,
                    "source_url": f"https://www.geonames.org/{record_id}",
                    "raw_data": {
                        "feature_class": feature_class,
                        "feature_code": feature_code,
                        "alternate_names": parts[3] if len(parts) > 3 else None,
                    },
                }

    def _map_geonames_type(self, feature_class: str, feature_code: str) -> str:
        """Map GeoNames feature class/code to site type."""
        # S = spot, building, farm; H = stream, lake; T = mountain, hill; P = city, village
        # L = parks, area; A = country, state; R = road, railroad; U = undersea; V = forest, heath

        code_map = {
            "ANS": "ancient_site",
            "RUIN": "ruin",
            "RUINS": "ruin",
            "HSTS": "historic_site",
            "TMPL": "temple",
            "PYR": "pyramid",
            "PYRS": "pyramid",
            "AMTH": "amphitheater",
            "CSTL": "castle",
            "FRT": "fort",
            "PAL": "palace",
            "TOWR": "tower",
            "WALL": "wall",
            "THTR": "theater",
            "BTHS": "baths",
            "AQDC": "aqueduct",
            "CAVE": "cave",
            "TMB": "tomb",
            "GRVE": "grave",
            "MNMT": "monument",
            "CMPL": "complex",
        }

        if feature_code in code_map:
            return code_map[feature_code]

        class_map = {
            "S": "structure",
            "P": "settlement",
            "T": "natural_feature",
            "H": "water_feature",
            "L": "area",
        }

        return class_map.get(feature_class, "place")

    def _parse_rds(self, path: Path, source_id: str, config: dict) -> Iterator[dict]:
        """Parse R .rds binary format using pyreadr."""
        import pyreadr

        result = pyreadr.read_r(str(path))
        df = list(result.values())[0]
        logger.info(f"{source_id}: Loaded {len(df)} rows from RDS, columns: {list(df.columns)}")

        # Database name labels for peru_amazon
        db_labels = {
            "Amazon Arch": "AmazonArch",
            "PAST": "PAST",
            "CNSA": "CNSA",
            "INRAP & DAC": "INRAP/DAC",
            "TREES/INPE": "TREES/INPE",
        }

        for index, row in df.iterrows():
            lat = row.get("Latitude", row.get("latitude", row.get("lat")))
            lon = row.get("Longitude", row.get("longitude", row.get("lon")))

            if lat is None or lon is None:
                continue

            try:
                lat = float(lat)
                lon = float(lon)
            except (ValueError, TypeError):
                continue

            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue

            database = str(row.get("Database", "")).strip()
            db_label = database
            if db_label.startswith("Multiple:"):
                inner = db_label.replace("Multiple:", "").strip().strip("()")
                first_source = inner.split("|")[0].strip()
                db_label = db_labels.get(first_source, first_source)
            else:
                db_label = db_labels.get(db_label, db_label)

            name = f"Earthwork {index} ({db_label})"
            record_id = hashlib.md5(f"{source_id}:{lat}:{lon}:{database}".encode()).hexdigest()[:12]

            yield {
                "source_id": source_id,
                "source_record_id": record_id,
                "name": name[:500],
                "name_normalized": normalize_name(name)[:500],
                "lat": lat,
                "lon": lon,
                "site_type": "monument",
                "period_start": -1000,
                "period_end": 1500,
                "period_name": "Pre-Columbian",
                "country": "Brazil",  # Most earthworks are in Brazilian Amazon
                "description": f"Pre-Columbian earthwork. Source database: {database}",
                "source_url": "https://doi.org/10.1126/science.ade2541",
            }

    def _extract_thumbnail(self, site: dict) -> str | None:
        """
        Extract thumbnail URL from site dict, checking multiple locations.

        Ingesters store images in various places:
        - Top level: thumbnail, thumbnail_url, image
        - In raw_data: thumbnail, primary_image, image_url, etc.
        """
        # Check top-level fields first
        for field in ["thumbnail", "thumbnail_url", "image", "primary_image"]:
            if site.get(field):
                url = str(site[field])[:500]
                if url.startswith("http"):
                    return url

        # Check inside raw_data
        raw_data = site.get("raw_data", {})
        if raw_data and isinstance(raw_data, dict):
            for field in [
                "thumbnail",
                "thumbnail_url",
                "primary_image",
                "image",
                "image_url",
                "depiction",
            ]:
                if raw_data.get(field):
                    url = str(raw_data[field])[:500]
                    if url.startswith("http"):
                        return url

        return None

    def _clean_ancient_nerds_category(self, category: str) -> str:
        """Clean Ancient Nerds category, preserving original compound names."""
        if not category:
            return "Unknown"

        # Strip whitespace and trailing commas
        category = category.strip().rstrip(",")

        # Fix known typos
        typo_fixes = {
            "City/town/settlemen": "City/town/settlement",
            "Rock Art": "Rock art",
            "Cave structures": "Cave Structures",
            "4th ml. BC": "Unknown",
        }

        if category in typo_fixes:
            category = typo_fixes[category]

        return category if category else "Unknown"

    def _normalize_type(self, raw_type: str) -> str:
        """Normalize site type to standard vocabulary."""
        if not raw_type:
            return "site"

        raw_type = raw_type.lower().strip()

        # Map to standard types
        type_map = {
            # Settlements
            "city": "settlement",
            "town": "settlement",
            "village": "settlement",
            "settlement": "settlement",
            "polis": "settlement",
            "urban": "settlement",
            "civitas": "settlement",
            "oppidum": "settlement",
            "vicus": "settlement",
            # Religious
            "temple": "temple",
            "sanctuary": "temple",
            "shrine": "temple",
            "oracle": "temple",
            "church": "church",
            "monastery": "monastery",
            "cathedral": "church",
            "chapel": "church",
            # Fortifications
            "fort": "fort",
            "fortress": "fort",
            "castle": "castle",
            "fortification": "fort",
            "hillfort": "fort",
            "castra": "fort",
            # Tombs & Burial
            "tomb": "tomb",
            "burial": "tomb",
            "cemetery": "cemetery",
            "necropolis": "cemetery",
            "mausoleum": "tomb",
            "tumulus": "tomb",
            "barrow": "tomb",
            "cairn": "tomb",
            # Monuments
            "monument": "monument",
            "memorial": "monument",
            "stele": "monument",
            "obelisk": "monument",
            "statue": "monument",
            "standing_stone": "monument",
            "megalith": "monument",
            "stone_circle": "monument",
            "dolmen": "monument",
            "menhir": "monument",
            # Infrastructure
            "road": "road",
            "bridge": "bridge",
            "aqueduct": "aqueduct",
            "wall": "wall",
            "gate": "gate",
            "harbor": "port",
            "port": "port",
            # Other built structures
            "theater": "theater",
            "theatre": "theater",
            "amphitheater": "amphitheater",
            "amphitheatre": "amphitheater",
            "stadium": "stadium",
            "circus": "stadium",
            "bath": "bath",
            "thermae": "bath",
            "forum": "forum",
            "agora": "forum",
            "palace": "palace",
            "villa": "villa",
            # Natural features
            "mountain": "natural_feature",
            "river": "natural_feature",
            "island": "natural_feature",
            "lake": "natural_feature",
            "spring": "natural_feature",
            "cave": "cave",
            # Archaeological categories
            "archaeological_site": "archaeological_site",
            "excavation": "archaeological_site",
            "ruin": "ruin",
            "ruins": "ruin",
            # Inscriptions & Art
            "inscription": "inscription",
            "rock_art": "rock_art",
            "petroglyph": "rock_art",
            # Maritime
            "shipwreck": "shipwreck",
            "wreck": "shipwreck",
            # Environmental / Geological
            "volcano": "volcano",
            "eruption": "volcano",
            "volcanic_eruption": "volcano",
            "earthquake": "earthquake",
            "tsunami": "tsunami",
            "tsunami_observation": "tsunami",
            "impact_crater": "impact_crater",
            "crater": "impact_crater",
            "impact": "impact_crater",
        }

        for key, value in type_map.items():
            if key in raw_type:
                return value

        return "site"

    def _build_description(self, site: dict) -> str | None:
        """Build description from various possible fields in the site data."""
        # Primary description fields
        desc = site.get("description") or site.get("comments")

        if desc:
            return strip_html(desc)[:2000]

        # For NCEI sources, combine available description fields
        parts = []

        # Deaths description
        if site.get("deaths_description"):
            parts.append(f"Deaths: {site['deaths_description']}")

        # Damage description
        if site.get("damage_description"):
            parts.append(f"Damage: {site['damage_description']}")

        # Cause (for tsunamis)
        if site.get("cause") and site.get("cause") != "Unknown":
            parts.append(f"Cause: {site['cause']}")

        if parts:
            return ". ".join(parts)[:2000]

        return None

    def _derive_period_start(self, source_id: str, site: dict) -> int | None:
        """Derive period_start from site data, with special handling for certain sources."""
        # First try standard date fields
        period = parse_year(
            site.get(
                "date_start",
                site.get(
                    "period_start",
                    site.get("year_start", site.get("year", site.get("date_sunk_start"))),
                ),
            )
        )
        if period is not None:
            return period

        # Special handling for ncei_volcanoes - derive from status field
        if source_id == "ncei_volcanoes":
            status = (site.get("status") or "").lower()
            if status == "historical":
                return -500  # Approximate historical period
            elif status == "holocene":
                return -10000  # Holocene epoch (last 11,700 years)
            elif status == "pleistocene":
                return -100000  # Pleistocene

        return None

    def _print_summary(self):
        """Print loading summary."""
        logger.info("\n" + "=" * 60)
        logger.info("LOADING SUMMARY")
        logger.info("=" * 60)

        success = sum(1 for s in self.stats.values() if s.get("success") and not s.get("skipped"))
        skipped = sum(1 for s in self.stats.values() if s.get("skipped"))
        failed = sum(1 for s in self.stats.values() if not s.get("success"))
        total_records = sum(s.get("count", 0) for s in self.stats.values())

        for source_id, stat in sorted(self.stats.items()):
            if stat.get("skipped"):
                logger.info(f"  - {source_id}: {stat['count']:,} records (skipped)")
            elif stat.get("success"):
                logger.info(f"  + {source_id}: {stat['count']:,} records")
            else:
                logger.error(f"  X {source_id}: {stat.get('error', 'Unknown error')}")

        logger.info("-" * 60)
        logger.info(
            f"Total: {total_records:,} records | Loaded: {success} | Skipped: {skipped} | Failed: {failed}"
        )


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(description="Load raw data into unified_sites table")
    parser.add_argument("--source", "-s", help="Load only specific source")
    parser.add_argument("--status", action="store_true", help="Show loading status")
    parser.add_argument("--batch-size", type=int, default=5000, help="Batch size for inserts")
    parser.add_argument(
        "--skip-loaded", action="store_true", help="Skip sources that already have records"
    )
    parser.add_argument(
        "--no-backup", action="store_true", help="Skip backup before loading (use with caution)"
    )
    args = parser.parse_args()

    if args.status:
        # Show current database status
        with get_session() as session:
            result = session.execute(
                text("""
                SELECT source_id, COUNT(*) as count
                FROM unified_sites
                GROUP BY source_id
                ORDER BY count DESC
            """)
            )

            print("\nCurrent unified_sites counts:")
            print("-" * 40)
            total = 0
            for row in result:
                print(f"  {row.source_id}: {row.count:,}")
                total += row.count
            print("-" * 40)
            print(f"  Total: {total:,}")
        return

    loader = UnifiedLoader(skip_backup=args.no_backup)
    loader.load_all(
        source_filter=args.source, batch_size=args.batch_size, skip_loaded=args.skip_loaded
    )


if __name__ == "__main__":
    main()
