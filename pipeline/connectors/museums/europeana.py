"""
Europeana Connector.

Source #5 from research paper.
Protocol: REST + SPARQL + IIIF
Auth: API Key
License: Varies by item
Priority: P1

API: https://pro.europeana.eu/page/apis
"""

from loguru import logger

from pipeline.connectors.base import BaseConnector
from pipeline.connectors.protocols.rest import RestProtocol
from pipeline.connectors.registry import ConnectorRegistry
from pipeline.connectors.types import AuthType, ContentItem, ContentType, ProtocolType

#: Europeana's `type` of a record. The search filter and the label both come from here, so a
#: filtered search returns what was asked for. Europeana has no type for artifacts, artworks or
#: maps: a request for a map would only find photographs.
_RECORD_TYPES = {
    "IMAGE": ContentType.PHOTO,
    "TEXT": ContentType.MANUSCRIPT,
    "3D": ContentType.MODEL_3D,
    "VIDEO": ContentType.VIDEO,
    "SOUND": ContentType.AUDIO,
}
_TYPE_FILTERS = {kind: record_type for record_type, kind in _RECORD_TYPES.items()}


@ConnectorRegistry.register
class EuropeanaConnector(BaseConnector):
    """Europeana connector for European cultural heritage."""

    connector_id = "europeana"
    connector_name = "Europeana"
    description = "European cultural heritage from 3,000+ institutions"

    content_types = [ContentType.PHOTO, ContentType.MANUSCRIPT]

    base_url = "https://api.europeana.eu/record/v2"
    website_url = "https://www.europeana.eu"
    protocol = ProtocolType.REST
    rate_limit = 5.0
    requires_auth = True
    auth_type = AuthType.API_KEY

    license = "Varies by item"
    attribution = "Europeana"

    def __init__(self, api_key: str | None = None, **kwargs):
        # Fall back to THEO_EUROPEANA_KEY env var when registry doesn't inject
        # one. Same key works for the museums search endpoint and the Theo
        # text-source adapter — Europeana uses a single wskey for everything.
        import os

        resolved_key = api_key or os.getenv("THEO_EUROPEANA_KEY") or None
        super().__init__(api_key=resolved_key, **kwargs)
        self.rest = RestProtocol(base_url=self.base_url, rate_limit=self.rate_limit)

    def _without_key(self, exc: Exception) -> str:
        """An error's text without the wskey: httpx names the request URL in a status error,
        and the URL carries the key. Only called once an API key is set."""
        assert self.api_key is not None
        return str(exc).replace(self.api_key, "***")

    async def search(
        self,
        query: str,
        content_type: ContentType | None = None,
        limit: int = 20,
        offset: int = 0,
        **kwargs,
    ) -> list[ContentItem]:
        """Search Europeana collection."""
        if not self.api_key:
            logger.warning("Europeana API key not configured")
            return []

        try:
            params = {
                "wskey": self.api_key,
                "query": query,
                "rows": limit,
                "start": offset + 1,
                "profile": "rich",
            }

            record_type = _TYPE_FILTERS.get(content_type) if content_type else None
            if record_type:
                params["qf"] = f"TYPE:{record_type}"

            response = await self.rest.get("/search.json", params=params)

            items = []
            for item in self._records(response):
                try:
                    content_item = self._parse_item(item)
                    if content_item:
                        items.append(content_item)
                except Exception as e:
                    logger.debug(f"Failed to parse Europeana item: {e}")

            return items

        except Exception as e:
            logger.error(f"Europeana search failed: {self._without_key(e)}")
            raise

    @staticmethod
    def _records(response: dict) -> list[dict]:
        """An answer without `items` is unreadable, unless it reports that nothing matched."""
        return [] if response.get("totalResults") == 0 else response["items"]

    def _parse_item(self, item: dict) -> ContentItem | None:
        """Parse Europeana item to ContentItem."""
        item_id = item.get("id", "")
        title = item.get("title", ["Untitled"])[0] if item.get("title") else "Untitled"

        # Get thumbnail
        thumbnail = None
        if item.get("edmPreview"):
            thumbnail = item["edmPreview"][0]

        # Get URL
        url = item.get("guid", f"https://www.europeana.eu/item{item_id}")

        return ContentItem(
            id=f"europeana:{item_id}",
            source=self.connector_id,
            content_type=_RECORD_TYPES[item.get("type", "IMAGE")],
            title=title,
            description=item.get("dcDescription", [""])[0] if item.get("dcDescription") else None,
            url=url,
            thumbnail_url=thumbnail,
            creator=item.get("dcCreator", [""])[0] if item.get("dcCreator") else None,
            date=item.get("year", [""])[0] if item.get("year") else None,
            license=item.get("rights", [""])[0] if item.get("rights") else self.license,
            attribution=self.attribution,
            raw_data=item,
        )

    async def get_item(self, item_id: str) -> ContentItem | None:
        """Get specific item by ID."""
        if not self.api_key:
            return None

        try:
            # Remove prefix if present
            if item_id.startswith("europeana:"):
                item_id = item_id[10:]

            response = await self.rest.get(f"{item_id}.json", params={"wskey": self.api_key})

            if response and "object" in response:
                return self._parse_item(response["object"])

        except Exception as e:
            logger.error(f"Failed to get Europeana item {item_id}: {self._without_key(e)}")

        return None
