"""Empire tagger — tag each site with which empires it belonged to.

Uses point-in-polygon testing against the GeoJSON historical boundaries.
For each site, finds the closest snapshot year within the empire's date range,
then tests if the site's coordinates fall within that empire's polygon.
"""

import json
from pathlib import Path

from shapely.geometry import Point

from .snapshots import HISTORICAL_DIR, boundary_shape, load_empire_catalog


def _load_geojson(empire_dir: Path, year: int) -> dict:
    """Load a specific year's GeoJSON for an empire."""
    geojson_path = empire_dir / f"{year}.geojson"
    with open(geojson_path, encoding="utf-8") as f:
        snapshot = json.load(f)
    if not snapshot["features"]:
        raise ValueError(f"No historical boundaries in {geojson_path}")
    return snapshot


def _find_closest_year(years: list[int], target: int) -> int:
    """Find the year in the list closest to target."""
    return min(years, key=lambda y: abs(y - target))


def _point_in_geojson(lon: float, lat: float, geojson: dict) -> bool:
    """Test if a point falls within any polygon in the GeoJSON FeatureCollection."""
    point = Point(lon, lat)
    for feature in geojson["features"]:
        polygon = boundary_shape(feature["geometry"])
        if polygon.contains(point):
            return True
    return False


# Module-level cache for loaded empires and GeoJSON
_empire_cache: dict[str, dict] | None = None
_geojson_cache: dict[tuple[str, int], dict] = {}


def _get_empires() -> dict[str, dict]:
    """Get cached empire metadata."""
    global _empire_cache
    if _empire_cache is None:
        _empire_cache = load_empire_catalog(HISTORICAL_DIR)
    return _empire_cache


def tag_site(
    lat: float,
    lon: float,
    period_start: int | None,
) -> list[str]:
    """Tag a site with all empires whose territory contains it.

    Args:
        lat: Site latitude
        lon: Site longitude
        period_start: Site's period_start year (negative for BCE)

    Returns:
        List of empire_id strings this site belongs to.
    """
    empires = _get_empires()
    matched: list[str] = []

    for empire_id, meta in empires.items():
        # Only match if site's period_start falls within empire's date range
        if period_start is not None:
            if not meta["startYear"] <= period_start <= meta["endYear"]:
                continue
            # Find the closest snapshot year to the site's period
            target_year = _find_closest_year(meta["years"], period_start)
        else:
            # No period_start — use the empire's peak year
            target_year = meta["peakYear"]

        # Load GeoJSON (with cache)
        cache_key = (empire_id, target_year)
        if cache_key not in _geojson_cache:
            empire_dir = HISTORICAL_DIR / empire_id
            _geojson_cache[cache_key] = _load_geojson(empire_dir, target_year)

        if _point_in_geojson(lon, lat, _geojson_cache[cache_key]):
            matched.append(empire_id)

    return matched


def tag_sites_batch(
    sites: list[dict],
) -> dict[str, list[str]]:
    """Tag a batch of sites with empire affiliations.

    Args:
        sites: List of dicts with keys: id, lat, lon, period_start

    Returns:
        {site_id: [empire_id, ...]}
    """
    results = {}
    for site in sites:
        empires = tag_site(
            lat=site["lat"],
            lon=site["lon"],
            period_start=site.get("period_start"),
        )
        results[site["id"]] = empires
    return results
