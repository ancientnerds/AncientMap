"""
Street View availability checking endpoint.

Uses Google's Street View metadata API to check if coverage exists
at given coordinates. Results are cached to minimize API calls.
"""

import logging
import os

import httpx
from fastapi import APIRouter, Query

from api.cache import cache_get, cache_set

logger = logging.getLogger(__name__)
router = APIRouter()

# Cache TTL: 24 hours (Street View coverage rarely changes)
CACHE_TTL = 86400

# Google Maps API key (optional - if not set, always returns available=True)
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")


def _probe_error(reason: str) -> dict:
    """Leave the embed usable when the probe fails, without caching a coverage claim."""
    logger.warning("Street View check failed: %s", reason)
    return {"available": True, "pano_id": None, "error": True}


@router.get("/check")
async def check_street_view(
    lat: float = Query(..., description="Latitude"),
    lon: float = Query(..., description="Longitude"),
    radius: int = Query(100, description="Search radius in meters"),
):
    """
    Check if Street View coverage exists at the given coordinates.

    Returns:
        - available: bool - whether Street View exists
        - pano_id: str | None - panorama ID if available
    """
    if not GOOGLE_MAPS_API_KEY:
        return {"available": True, "pano_id": None, "no_key": True}

    # Round coordinates for cache key (4 decimal places ≈ 11m precision)
    cache_key = f"streetview:{lat:.4f}:{lon:.4f}:{radius}"

    # Check cache first
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    # Call Google Street View metadata API
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                "https://maps.googleapis.com/maps/api/streetview/metadata",
                params={"location": f"{lat},{lon}", "radius": radius, "key": GOOGLE_MAPS_API_KEY},
            )

            if response.status_code != 200:
                return _probe_error(f"HTTP {response.status_code}")

            data = response.json()

    except (httpx.HTTPError, ValueError) as exc:
        # A request exception can include the URL with the API key.
        return _probe_error(type(exc).__name__)

    if not isinstance(data, dict):
        return _probe_error("invalid metadata")
    status = data.get("status")
    if status == "OK" and data.get("pano_id"):
        result = {
            "available": True,
            "pano_id": data["pano_id"],
            "location": data.get("location"),
        }
    elif status == "ZERO_RESULTS":
        result = {"available": False, "pano_id": None}
    else:
        return _probe_error(f"invalid metadata or provider error (status={status})")

    cache_set(cache_key, result, ttl=CACHE_TTL)
    return result
