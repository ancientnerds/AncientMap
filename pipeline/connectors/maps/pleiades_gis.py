"""
Pleiades GIS Connector.

Source #38 from research paper.
Protocol: REST + RSS
Auth: None
License: CC-BY
Priority: P1

URL: https://pleiades.stoa.org/downloads

Note: This connector focuses on GIS/geographic data from Pleiades.
For full GIS data, bulk downloads are available at the downloads page.
"""

from loguru import logger

from pipeline.connectors._pleiades import RDF, RSS, search_places
from pipeline.connectors.base import BaseConnector
from pipeline.connectors.protocols.rest import RestProtocol
from pipeline.connectors.registry import ConnectorRegistry
from pipeline.connectors.types import AuthType, ContentItem, ContentType, ProtocolType


@ConnectorRegistry.register
class PleiadesGISConnector(BaseConnector):
    """Pleiades GIS connector for ancient place GIS data.

    Provides geographic/GIS-focused access to Pleiades data including
    coordinates and spatial information for ancient places.
    """

    connector_id = "pleiades_gis"
    connector_name = "Pleiades GIS"
    description = "GIS data for ancient places from Pleiades"

    content_types = [ContentType.MAP]

    base_url = "https://pleiades.stoa.org"
    protocol = ProtocolType.REST
    rate_limit = 2.0
    requires_auth = False
    auth_type = AuthType.NONE

    license = "CC-BY"
    attribution = "Pleiades"

    def __init__(self, api_key: str | None = None, **kwargs):
        super().__init__(api_key=api_key, **kwargs)
        self.rest = RestProtocol(base_url=self.base_url, rate_limit=self.rate_limit)

    async def search(
        self,
        query: str,
        content_type: ContentType | None = None,
        limit: int = 20,
        offset: int = 0,
        **kwargs,
    ) -> list[ContentItem]:
        """Search Pleiades for places with GIS data.

        Uses the RSS search endpoint and parses results for geographic info.
        For bulk GIS data, use the downloads page.
        """
        try:
            places = await search_places(self.rest, query, limit, offset)
        except Exception as e:
            logger.error(f"Pleiades GIS search failed: {e}")
            raise

        items = []
        for place_id, rss_item in places:
            try:
                # Fetch place JSON which includes coordinates
                place_data = await self.rest.get(f"/places/{place_id}/json")

                if place_data:
                    item = self._create_gis_item(place_id, place_data, rss_item)
                    if item:
                        items.append(item)
            except Exception as e:
                # The feed names the place, its coordinates stay missing
                logger.debug(f"Could not fetch JSON for place {place_id}: {e}")
                item = self._create_rss_only_item(place_id, rss_item)
                if item:
                    items.append(item)

        logger.info(f"Pleiades GIS: found {len(items)} places")
        return items

    def _create_gis_item(self, place_id: str, place_data: dict, rss_item) -> ContentItem | None:
        """Create ContentItem with full GIS data from JSON."""
        try:
            # Get coordinates from reprPoint or locations
            lat, lon = None, None
            repr_point = place_data.get("reprPoint")
            if repr_point and len(repr_point) >= 2:
                lon, lat = repr_point[0], repr_point[1]

            # Get bounding box if available
            bbox = place_data.get("bbox")

            title = place_data.get("title", "Unknown Place")
            description = place_data.get("description", "")

            # Add GIS-specific info to description
            if lat is not None and lon is not None:
                description = f"Coordinates: {lat:.4f}, {lon:.4f}. {description}"
            if bbox:
                description = f"{description} Bounding box: {bbox}"

            return ContentItem(
                id=f"pleiades_gis:{place_id}",
                source=self.connector_id,
                content_type=ContentType.MAP,
                title=title,
                description=description.strip() if description else None,
                url=f"https://pleiades.stoa.org/places/{place_id}",
                lat=lat,
                lon=lon,
                place_name=title,
                license=self.license,
                attribution=self.attribution,
                raw_data=place_data,
            )

        except Exception as e:
            logger.debug(f"Error creating GIS item: {e}")
            return None

    def _create_rss_only_item(self, place_id: str, rss_item) -> ContentItem | None:
        """Create ContentItem from RDF/RSS data only."""
        try:
            title = rss_item.findtext(f"{RSS}title", "Unknown Place")
            link = rss_item.get(
                f"{RDF}about",
                f"https://pleiades.stoa.org/places/{place_id}",
            )
            description = rss_item.findtext(f"{RSS}description", "")

            return ContentItem(
                id=f"pleiades_gis:{place_id}",
                source=self.connector_id,
                content_type=ContentType.MAP,
                title=title,
                description=description if description else None,
                url=link,
                place_name=title,
                license=self.license,
                attribution=self.attribution,
            )

        except Exception as e:
            logger.debug(f"Error creating RSS-only item: {e}")
            return None

    async def get_item(self, item_id: str) -> ContentItem | None:
        """Get specific place GIS data by ID."""
        try:
            if item_id.startswith("pleiades_gis:"):
                item_id = item_id[13:]

            response = await self.rest.get(f"/places/{item_id}/json")

            if not response:
                return None

            # Extract coordinate information
            coords = response.get("reprPoint", [None, None])

            return ContentItem(
                id=f"pleiades_gis:{item_id}",
                source=self.connector_id,
                content_type=ContentType.MAP,
                title=response.get("title", "Unknown Place"),
                description=response.get("description"),
                url=f"https://pleiades.stoa.org/places/{item_id}",
                lat=coords[1] if len(coords) > 1 else None,
                lon=coords[0] if coords else None,
                place_name=response.get("title"),
                license=self.license,
                attribution=self.attribution,
                raw_data=response,
            )

        except Exception as e:
            logger.error(f"Failed to get Pleiades GIS data {item_id}: {e}")
            return None
