"""
Pleiades Connector.

Source #8 from research paper.
Protocol: REST + Bulk
Auth: None
License: CC-BY
Priority: P1

API: https://pleiades.stoa.org/
"""

from loguru import logger

from pipeline.connectors._pleiades import RDF, RSS, search_places
from pipeline.connectors.base import BaseConnector
from pipeline.connectors.protocols.rest import RestProtocol
from pipeline.connectors.registry import ConnectorRegistry
from pipeline.connectors.types import AuthType, ContentItem, ContentType, ProtocolType


@ConnectorRegistry.register
class PleiadesConnector(BaseConnector):
    """Pleiades connector for ancient places."""

    connector_id = "pleiades"
    connector_name = "Pleiades"
    description = "Gazetteer of ancient places"

    content_types = [ContentType.DOCUMENT]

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
        """Search Pleiades places."""
        try:
            places = await search_places(self.rest, query, limit, offset)
        except Exception as e:
            logger.error(f"Pleiades search failed: {e}")
            raise

        logger.info(f"Pleiades: found {len(places)} places")
        return [
            ContentItem(
                id=f"pleiades:{place_id}",
                source=self.connector_id,
                content_type=ContentType.DOCUMENT,
                title=item.findtext(f"{RSS}title", "Unknown Place"),
                description=item.findtext(f"{RSS}description", ""),
                url=item.get(f"{RDF}about", ""),
                license=self.license,
                attribution=self.attribution,
            )
            for place_id, item in places
        ]

    def _parse_json_response(self, response: dict, limit: int) -> list[ContentItem]:
        """Parse JSON response if available."""
        items = []

        # Handle different possible JSON structures
        results = response.get("results", response.get("items", []))

        for result in results[:limit]:
            try:
                place_id = result.get("id", result.get("@id", ""))
                if isinstance(place_id, str) and "/places/" in place_id:
                    place_id = place_id.split("/places/")[-1].rstrip("/")

                title = result.get("title", "Unknown Place")
                description = result.get("description", "")
                url = result.get("url", f"https://pleiades.stoa.org/places/{place_id}")

                # Extract coordinates if available
                lat, lon = None, None
                repr_point = result.get("reprPoint")
                if repr_point and len(repr_point) >= 2:
                    lon, lat = repr_point[0], repr_point[1]

                content_item = ContentItem(
                    id=f"pleiades:{place_id}",
                    source=self.connector_id,
                    content_type=ContentType.DOCUMENT,
                    title=title,
                    description=description,
                    url=url,
                    lat=lat,
                    lon=lon,
                    license=self.license,
                    attribution=self.attribution,
                    raw_data=result,
                )
                items.append(content_item)
            except Exception as e:
                logger.debug(f"Failed to parse JSON result: {e}")

        return items

    async def get_item(self, item_id: str) -> ContentItem | None:
        """Get specific place by ID."""
        try:
            if item_id.startswith("pleiades:"):
                item_id = item_id[9:]

            response = await self.rest.get(f"/places/{item_id}/json")

            if not response:
                return None

            return ContentItem(
                id=f"pleiades:{item_id}",
                source=self.connector_id,
                content_type=ContentType.DOCUMENT,
                title=response.get("title", "Unknown Place"),
                description=response.get("description"),
                url=f"https://pleiades.stoa.org/places/{item_id}",
                lat=response.get("reprPoint", [None, None])[1],
                lon=response.get("reprPoint", [None, None])[0],
                place_name=response.get("title"),
                license=self.license,
                attribution=self.attribution,
                raw_data=response,
            )

        except Exception as e:
            logger.error(f"Failed to get Pleiades place {item_id}: {e}")
            return None
