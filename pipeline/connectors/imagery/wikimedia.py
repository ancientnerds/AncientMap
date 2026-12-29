"""
Wikimedia Commons Connector.

Provides access to images and maps from Wikimedia Commons.

Features:
- Image search with metadata
- Historical map search
- Category-based retrieval (precise path via WikimediaResolver)
- License information extraction
"""

from functools import partial

from loguru import logger

from pipeline.connectors.base import BaseConnector
from pipeline.connectors.imagery.wikimedia_resolver import _resolver, collect_media
from pipeline.connectors.protocols.mediawiki import MediaWikiProtocol
from pipeline.connectors.registry import ConnectorRegistry
from pipeline.connectors.types import AuthType, ContentItem, ContentType, ProtocolType


@ConnectorRegistry.register
class WikimediaConnector(BaseConnector):
    """
    Wikimedia Commons connector.

    Provides access to CC-licensed images and maps from Wikimedia Commons.
    """

    connector_id = "wikimedia"
    connector_name = "Wikimedia Commons"
    description = "Images and historical maps from Wikimedia Commons"

    content_types = [ContentType.PHOTO, ContentType.MAP, ContentType.ARTWORK, ContentType.VIDEO]

    base_url = "https://commons.wikimedia.org/w/api.php"
    website_url = "https://commons.wikimedia.org"
    protocol = ProtocolType.MEDIAWIKI
    rate_limit = 5.0
    requires_auth = False
    auth_type = AuthType.NONE

    license = "Various CC licenses"
    attribution = "Wikimedia Commons"

    def __init__(self, api_key: str | None = None, **kwargs):
        super().__init__(api_key=api_key, **kwargs)
        self.mediawiki = MediaWikiProtocol(
            api_url=self.base_url,
            rate_limit=self.rate_limit,
        )

    async def search(
        self,
        query: str,
        content_type: ContentType | None = None,
        limit: int = 20,
        offset: int = 0,
        **kwargs,
    ) -> list[ContentItem]:
        """
        Search for images on Wikimedia Commons.

        Args:
            query: Search query
            content_type: Filter by PHOTO, MAP, or ARTWORK
            limit: Maximum results
            offset: Pagination offset
            **kwargs: Additional parameters

        Returns:
            List of ContentItem objects
        """
        if not query.strip():
            return []

        try:
            async with self.mediawiki:
                if content_type == ContentType.MAP:
                    results = await self.mediawiki.search_historical_maps(
                        query=query,
                        limit=limit,
                    )
                elif content_type == ContentType.VIDEO:
                    results = await self.mediawiki.search_images(
                        query=query,
                        limit=limit,
                        file_type="video",
                    )
                    # Resolve .webm transcodes — Ogg Theora has poor browser support
                    if results:
                        titles = [r["title"] for r in results if r.get("title")]
                        transcodes = await self.mediawiki.get_video_transcodes(titles)
                        for r in results:
                            webm_url = transcodes.get(r.get("title", ""))
                            if webm_url:
                                r["transcode_url"] = webm_url
                else:
                    results = await self.mediawiki.search_images(
                        query=query,
                        limit=limit,
                    )

            items = []
            for result in results:
                item = self._parse_image_result(result, content_type)
                if item:
                    items.append(item)

            logger.info(f"Wikimedia: Returning {len(items)} items for '{query}'")
            return items

        except Exception as e:
            logger.error(f"Wikimedia search error: {e}")
            raise

    async def get_item(self, item_id: str) -> ContentItem | None:
        """Get a specific image by its page ID or title."""
        try:
            async with self.mediawiki:
                # If item_id is numeric, it's a page ID
                if item_id.isdigit():
                    title = f"File:{item_id}"  # Need to look up
                else:
                    title = item_id if item_id.startswith("File:") else f"File:{item_id}"

                results = await self.mediawiki.get_image_info(title)

            if results:
                return self._parse_image_result(results[0])

            return None

        except Exception as e:
            logger.error(f"Wikimedia get_item error: {e}")
            return None

    async def get_by_empire(
        self,
        empire_name: str,
        period_name: str | None = None,
        content_type: ContentType | None = None,
        limit: int = 20,
        **kwargs,
    ) -> list[ContentItem]:
        """Get photos and maps for an empire. Its name is too vague to search videos or artworks."""
        search_term = period_name or empire_name

        kinds = [k for k in (ContentType.PHOTO, ContentType.MAP) if content_type in (None, k)]
        lookups = [
            partial(
                self.search,
                query=f"{search_term} ancient" if kind == ContentType.PHOTO else search_term,
                content_type=kind,
                limit=max(1, limit // len(kinds)),
            )
            for kind in kinds
        ]
        items = await collect_media(*lookups)
        return items[:limit]

    async def get_by_site(
        self,
        site_name: str,
        location: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        content_type: ContentType | None = None,
        limit: int = 20,
        **kwargs,
    ) -> list[ContentItem]:
        """Get photos and videos for a site.

        Only returns results via the precise Commons-category path — the path
        the resolver can build from a Wikidata/Wikipedia URL in the site's
        ``source_url``. The previous free-text fallback searched Commons for
        ``"{site_name} {country}"``, which pulled in unrelated photos for
        name collisions (a site called "Dara" surfaced photos of people
        named Dara). Per AGENTS.md's no-silent-fallbacks rule, a site with
        no confident identifier now returns an empty list instead of
        guessing — the fix is to enrich the site's ``source_url``.
        """
        source_url = kwargs.get("source_url")
        entity = await _resolver.resolve(site_name, source_url)

        if entity and entity.commons_category and entity.from_url:
            return await self._search_in_category(
                entity.commons_category, site_name, content_type, limit
            )

        logger.info(
            "Wikimedia: no confident resolution for %r (source_url=%r); "
            "returning [] instead of free-text search to avoid "
            "name-collision pollution",
            site_name,
            source_url,
        )
        return []

    async def _search_in_category(
        self,
        commons_category: str,
        site_name: str,
        content_type: ContentType | None,
        limit: int,
    ) -> list[ContentItem]:
        """Search within a resolved Commons category for precise results.

        Videos use a two-step search to avoid false positives from ambiguous
        names (e.g. "Sphinx" matching moth videos):
        1. incategory:"<category>" — most precise, works when videos are filed
        2. Quoted "<site_name>" — prevents broad fuzzy matching
        """
        logger.info(f"Wikimedia: precise search in category '{commons_category}'")

        if content_type == ContentType.VIDEO:
            return await self._search_videos_precise(commons_category, site_name, limit)

        if content_type:
            # Photos/maps/artwork from category
            return await self.get_category_images(commons_category, limit=limit)

        # No filter: category images (photos) + precise video search
        return await collect_media(
            partial(self.get_category_images, commons_category, limit=limit),
            partial(self._search_videos_precise, commons_category, site_name, limit),
        )

    async def _search_videos_precise(
        self,
        commons_category: str,
        site_name: str,
        limit: int,
    ) -> list[ContentItem]:
        """Search for videos with category constraint, falling back to quoted search.

        Avoids broad fuzzy matching that returns irrelevant results for
        ambiguous names (e.g. "Sphinx" → Sphinx moth videos). Videos get a
        quarter of the source's limit.
        """
        limit = max(limit // 4, 5)

        # Step 1: category-constrained search (most precise)
        videos = await self.search(
            query=f'incategory:"{commons_category}"',
            content_type=ContentType.VIDEO,
            limit=limit,
        )
        if videos:
            return videos

        # Step 2: quoted site name (prevents fuzzy word matching)
        return await self.search(
            query=f'"{site_name}"',
            content_type=ContentType.VIDEO,
            limit=limit,
        )

    async def search_maps(
        self,
        query: str,
        limit: int = 20,
    ) -> list[ContentItem]:
        """Search specifically for historical maps."""
        return await self.search(
            query=query,
            content_type=ContentType.MAP,
            limit=limit,
        )

    async def get_category_images(
        self,
        category: str,
        limit: int = 50,
    ) -> list[ContentItem]:
        """Get images from a Commons category."""
        try:
            async with self.mediawiki:
                results = await self.mediawiki.search_category_images(
                    category=category,
                    limit=limit,
                )

            items = []
            for result in results:
                item = self._parse_image_result(result)
                if item:
                    items.append(item)

            return items

        except Exception as e:
            logger.error(f"Wikimedia category error: {e}")
            raise

    def _parse_image_result(
        self,
        result: dict,
        content_type: ContentType | None = None,
    ) -> ContentItem | None:
        """Parse Wikimedia image result into ContentItem."""
        title = result.get("title", "")
        url = result.get("url")
        thumb_url = result.get("thumburl")

        if not url or not title:
            return None

        # Determine content type from MIME/title if not specified
        if content_type is None:
            mime = result.get("mime", "")
            if mime.startswith("video/"):
                content_type = ContentType.VIDEO
            else:
                title_lower = title.lower()
                if "map" in title_lower or "carte" in title_lower:
                    content_type = ContentType.MAP
                elif any(word in title_lower for word in ["painting", "portrait", "art"]):
                    content_type = ContentType.ARTWORK
                else:
                    content_type = ContentType.PHOTO

        # Build Commons page URL
        page_id = result.get("pageid")
        if page_id:
            page_url = f"https://commons.wikimedia.org/wiki/File:{title.replace('File:', '').replace(' ', '_')}"
        else:
            page_url = url

        # Prefer .webm transcode for videos (browser compatibility)
        media_url = result.get("transcode_url") or url

        return ContentItem(
            id=str(page_id) if page_id else title,
            source=self.connector_id,
            content_type=content_type,
            title=title.replace("File:", ""),
            url=page_url,
            thumbnail_url=thumb_url or url,
            media_url=media_url,
            creator=result.get("artist"),
            date=result.get("date"),
            description=result.get("description"),
            license=result.get("license"),
            license_url=result.get("license_url"),
            attribution=f"{result.get('artist', 'Unknown')} via Wikimedia Commons",
            raw_data=result,
        )
