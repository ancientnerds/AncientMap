"""
GeoNames Connector.

Source #51 from research paper.
Protocol: REST
Auth: Username (free registration)
License: CC-BY
Priority: P1

API: https://www.geonames.org/export/web-services.html
"""

from loguru import logger

from pipeline.connectors.base import BaseConnector
from pipeline.connectors.protocols.rest import RestProtocol
from pipeline.connectors.registry import ConnectorRegistry
from pipeline.connectors.types import AuthType, ContentItem, ContentType, ProtocolType


@ConnectorRegistry.register
class GeoNamesConnector(BaseConnector):
    """GeoNames connector for geographic place names."""

    connector_id = "geonames"
    connector_name = "GeoNames"
    description = "Geographical database with place names"

    content_types = [ContentType.DOCUMENT]

    base_url = "http://api.geonames.org"
    website_url = "https://www.geonames.org"
    protocol = ProtocolType.REST
    rate_limit = 1.0  # GeoNames has strict rate limits
    requires_auth = True
    auth_type = AuthType.API_KEY  # Actually uses username

    license = "CC-BY"
    attribution = "GeoNames"

    def __init__(self, api_key: str | None = None, **kwargs):
        """Initialize with API key (GeoNames username)."""
        # GeoNames accepts a public demo username with a restricted quota.
        super().__init__(api_key=api_key or "demo", **kwargs)
        self.rest = RestProtocol(base_url=self.base_url, rate_limit=self.rate_limit)
        self.username = self.api_key

    def _parse_place(self, place: dict) -> ContentItem:
        place_id = place["geonameId"]
        return ContentItem(
            id=f"geonames:{place_id}",
            source=self.connector_id,
            content_type=ContentType.DOCUMENT,
            title=place.get("name", "Unknown"),
            description=f"{place.get('fcodeName', '')} in {place.get('countryName', '')}",
            url=f"https://www.geonames.org/{place_id}",
            lat=float(place["lat"]) if place.get("lat") not in (None, "") else None,
            lon=float(place["lng"]) if place.get("lng") not in (None, "") else None,
            place_name=place.get("name"),
            license=self.license,
            attribution=self.attribution,
            raw_data=place,
        )

    async def _places(self, path: str, **params) -> list[ContentItem]:
        response = await self.rest.get(
            path, params={**params, "username": self.username, "type": "json"}
        )
        items = []
        for place in response["geonames"]:
            try:
                items.append(self._parse_place(place))
            except Exception as e:
                logger.debug(f"Failed to parse GeoNames place: {e}")
        return items

    async def search(
        self,
        query: str,
        content_type: ContentType | None = None,
        limit: int = 20,
        offset: int = 0,
        **kwargs,
    ) -> list[ContentItem]:
        """Search GeoNames places."""
        return await self._places("/searchJSON", q=query, maxRows=limit, startRow=offset)

    async def get_by_location(
        self,
        lat: float,
        lon: float,
        radius_km: float = 50,
        content_type: ContentType | None = None,
        limit: int = 20,
    ) -> list[ContentItem]:
        """Get places near a location."""
        return await self._places(
            "/findNearbyJSON", lat=lat, lng=lon, radius=radius_km, maxRows=limit
        )

    async def get_item(self, item_id: str) -> ContentItem | None:
        """Get specific place by GeoNames ID."""
        try:
            if item_id.startswith("geonames:"):
                item_id = item_id[9:]

            params = {
                "geonameId": item_id,
                "username": self.username,
                "type": "json",
            }

            response = await self.rest.get("/getJSON", params=params)

            if not response or "geonameId" not in response:
                return None

            return self._parse_place(response)

        except Exception as e:
            logger.error(f"Failed to get GeoNames place {item_id}: {e}")
            return None
