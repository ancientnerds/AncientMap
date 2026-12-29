"""
Ireland National Monuments Service (NMS) ingester.

The National Monuments Service maintains the Sites and Monuments Record (SMR)
and Record of Monuments and Places (RMP) for Ireland.

Data source: https://maps.archaeology.ie/
License: CC BY 4.0
API Key: Not required
"""

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from pipeline.ingesters.base import BaseIngester, ParsedSite, atomic_write_json, required_records
from pipeline.utils.http import fetch_with_retry


class IrelandNMSIngester(BaseIngester):
    """
    Ingester for Ireland's National Monuments Service data.

    Uses ArcGIS REST API to fetch archaeological monuments from Ireland.
    The SMR/RMP contains 140,000+ recorded monuments.
    """

    source_id = "ireland_nms"
    source_name = "Ireland National Monuments Service"

    # ArcGIS REST API endpoint (SMROpenData FeatureServer - updated 2026-03)
    # Layer 0 = SMROpenData (only layer available; layer 3 was removed)
    # https://services-eu1.arcgis.com/HyjXgkV6KGMSF3jt/arcgis/rest/services/SMROpenData/FeatureServer
    ARCGIS_URL = (
        "https://services-eu1.arcgis.com/HyjXgkV6KGMSF3jt/arcgis/rest/services/"
        "SMROpenData/FeatureServer/0/query"
    )

    # Pagination
    PAGE_SIZE = 1000
    REQUEST_DELAY = 0.3

    # Monument class to site type mapping
    TYPE_MAPPING = {
        "castle": "fortress",
        "tower house": "fortress",
        "ringfort": "fortress",
        "fort": "fortress",
        "earthwork": "monument",
        "enclosure": "settlement",
        "church": "church",
        "ecclesiastical": "church",
        "monastery": "church",
        "abbey": "church",
        "priory": "church",
        "graveyard": "cemetery",
        "burial": "tomb",
        "grave": "tomb",
        "megalithic": "megalith",
        "standing stone": "megalith",
        "stone circle": "megalith",
        "portal tomb": "megalith",
        "passage tomb": "megalith",
        "wedge tomb": "megalith",
        "court tomb": "megalith",
        "cairn": "tumulus",
        "barrow": "tumulus",
        "mound": "tumulus",
        "tumulus": "tumulus",
        "souterrain": "other",
        "crannog": "settlement",
        "promontory fort": "fortress",
        "hillfort": "fortress",
        "holy well": "sanctuary",
        "cross": "monument",
        "high cross": "monument",
        "round tower": "monument",
        "bridge": "bridge",
        "mill": "other",
        "fulacht": "other",
        "cooking place": "other",
    }

    def fetch(self) -> Path:
        """
        Fetch data from Ireland NMS ArcGIS service.

        Returns:
            Path to JSON file with all features
        """
        dest_path = self.raw_data_dir / "ireland_nms.json"

        all_features = []
        offset = 0

        logger.info("Fetching Ireland NMS monuments...")

        while True:
            params = {
                "where": "1=1",
                "outFields": "*",
                "outSR": "4326",
                "f": "geojson",
                "resultOffset": offset,
                "resultRecordCount": self.PAGE_SIZE,
            }

            try:
                response = fetch_with_retry(self.ARCGIS_URL, params=params, timeout=60)
                data = response.json()
            except Exception as e:
                logger.error(f"Error at offset {offset}: {e}")
                raise

            features = required_records(data, "features")
            if not features:
                break

            all_features.extend(features)
            logger.info(f"Fetched {len(all_features):,} monuments")
            self.report_progress(len(all_features), None, f"{len(all_features):,} monuments")

            if len(features) < self.PAGE_SIZE:
                break

            offset += self.PAGE_SIZE
            time.sleep(self.REQUEST_DELAY)

        # Save to file
        output = {
            "type": "FeatureCollection",
            "features": all_features,
            "metadata": {
                "source": "Ireland National Monuments Service",
                "fetched_at": datetime.now(UTC).isoformat(),
                "total_fetched": len(all_features),
            },
        }

        atomic_write_json(dest_path, output)

        logger.info(f"Saved {len(all_features):,} records to {dest_path}")
        return dest_path

    def parse(self, raw_data_path: Path) -> Iterator[ParsedSite]:
        """
        Parse Ireland NMS GeoJSON data.

        Yields:
            ParsedSite objects
        """
        logger.info(f"Parsing Ireland NMS data from {raw_data_path}")

        with open(raw_data_path, encoding="utf-8") as f:
            data = json.load(f)

        features = required_records(data, "features")
        logger.info(f"Processing {len(features):,} features")

        for feature in features:
            site = self._parse_feature(feature)
            if site:
                yield site

    def _parse_feature(self, feature: dict[str, Any]) -> ParsedSite | None:
        """
        Parse a single GeoJSON feature.

        Args:
            feature: GeoJSON feature dict

        Returns:
            ParsedSite or None if invalid
        """
        geometry = feature.get("geometry", {})
        properties = feature.get("properties", {})

        # Get coordinates
        if geometry.get("type") != "Point":
            return None

        coords = geometry.get("coordinates", [])
        if len(coords) < 2:
            return None

        lon, lat = coords[0], coords[1]

        # Validate Ireland bounds
        if not (51 <= lat <= 56 and -11 <= lon <= -5):
            return None

        # Extract properties (layer 0 field names as of 2026-03)
        smr_no = properties.get("SMRS", properties.get("SMR_NO", ""))
        name = properties.get("NAME", properties.get("name", ""))
        classification = properties.get("MONUMENT_CLASS", properties.get("CLASS1", ""))
        townland = properties.get("TOWNLAND", properties.get("townland", ""))
        county = properties.get("COUNTY", properties.get("county", ""))

        if not smr_no:
            return None

        # Use SMR number as name if no name
        if not name:
            name = f"Monument {smr_no}"

        # Map classification to site type
        site_type = self._map_type(classification)

        # Build description
        desc_parts = []
        if classification:
            desc_parts.append(f"Class: {classification}")
        if townland:
            desc_parts.append(f"Townland: {townland}")
        if county:
            desc_parts.append(f"County: {county}")

        description = "; ".join(desc_parts) if desc_parts else None

        # Source URL — use WEBSITE_LINK from API if available
        source_url = properties.get("WEBSITE_LINK") or (
            f"https://maps.archaeology.ie/HistoricEnvironment/?SMESSION={smr_no}"
        )

        return ParsedSite(
            source_id=smr_no,
            name=name,
            lat=lat,
            lon=lon,
            alternative_names=[],
            description=description,
            site_type=site_type,
            period_start=None,
            period_end=None,
            period_name=None,
            precision_meters=50,
            precision_reason="ireland_nms",
            source_url=source_url,
            raw_data=properties,
        )

    def _map_type(self, classification: str) -> str:
        """Map Ireland NMS classification to our site type."""
        if not classification:
            return "other"

        class_lower = classification.lower()
        for key, value in self.TYPE_MAPPING.items():
            if key in class_lower:
                return value

        return "other"


def ingest_ireland_nms(session=None, skip_fetch: bool = False) -> dict:
    """Run Ireland NMS ingestion."""
    with IrelandNMSIngester(session=session) as ingester:
        result = ingester.run(skip_fetch=skip_fetch)
        return {
            "source": result.source_id,
            "success": result.success,
            "saved": result.records_saved,
            "failed": result.records_failed,
        }
