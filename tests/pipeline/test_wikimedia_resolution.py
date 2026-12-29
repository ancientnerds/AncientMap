# SPDX-License-Identifier: AGPL-3.0-only
"""Shared Wikimedia entity resolution and Commons media selection."""

from unittest.mock import AsyncMock

import httpx
import pytest

from pipeline.connectors.cache import MemoryCache
from pipeline.connectors.imagery import wikimedia_resolver
from pipeline.connectors.imagery.wikidata import WikidataConnector
from pipeline.connectors.imagery.wikimedia import WikimediaConnector
from pipeline.connectors.imagery.wikimedia_resolver import ResolvedEntity, WikimediaResolver
from pipeline.connectors.protocols import mediawiki
from pipeline.connectors.protocols.mediawiki import MediaWikiProtocol
from pipeline.connectors.registry import ConnectorRegistry
from pipeline.connectors.types import ContentType


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch):
    monkeypatch.setattr(wikimedia_resolver, "_cache", MemoryCache())


@pytest.mark.parametrize(
    ("source", "kind", "claims"),
    [
        (WikidataConnector, ContentType.PHOTO, {"main_image": "Dara.jpg"}),
        (WikidataConnector, ContentType.VIDEO, {"video_filenames": ["Dara.ogv"]}),
        (WikidataConnector, ContentType.PAPER, {"commons_category": "Dara"}),
        (WikimediaConnector, ContentType.PHOTO, {"commons_category": "Dara"}),
    ],
)
@pytest.mark.parametrize("status", [200, 503])
async def test_failed_commons_lookup_is_named_by_registry(
    monkeypatch, source, kind, claims, status
):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(status, json={"error": {"code": "ratelimited"}})

    entity = ResolvedEntity("Q1", from_url=True, **claims)
    monkeypatch.setattr(wikimedia_resolver._resolver, "resolve", AsyncMock(return_value=entity))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        connector = source(http_client=client)
        if source is WikimediaConnector:
            connector.mediawiki = MediaWikiProtocol(http_client=client)
        key = connector.connector_id
        monkeypatch.setattr(ConnectorRegistry, "_connector_instances", {key: connector})
        monkeypatch.setattr(ConnectorRegistry, "_connector_classes", {key: source})
        result = await ConnectorRegistry.get_for_site("Dara", content_types=[kind])
    assert len(requests) == 1
    assert result.sources_failed == [key]
    assert not result.sources_searched


async def test_commons_one_failed_lookup_keeps_other_results(monkeypatch):
    def respond(request):
        if request.url.params["prop"] == "imageinfo":
            return httpx.Response(503)
        page = {"imageinfo": [{"url": "https://example.org/Dara.ogv"}]}
        return httpx.Response(200, json={"query": {"pages": {"1": page}}})

    entity = ResolvedEntity("Q1", main_image="Dara.jpg", video_filenames=["Dara.ogv"])
    monkeypatch.setattr(wikimedia_resolver._resolver, "resolve", AsyncMock(return_value=entity))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        items = await WikidataConnector(http_client=client).get_by_site("Dara")
    assert [item.content_type for item in items] == [ContentType.VIDEO]


@pytest.mark.parametrize("kind", [ContentType.MAP, ContentType.PHOTO, None])
async def test_empire_one_result_does_not_send_zero_limits(monkeypatch, kind):
    connector = WikimediaConnector()
    search = AsyncMock(return_value=[])
    monkeypatch.setattr(connector, "search", search)
    await connector.get_by_empire("Rome", content_type=kind, limit=1)
    assert search.await_count == (1 if kind else 2)
    for call in search.await_args_list:
        assert call.kwargs["limit"] == 1
        if kind:
            assert call.kwargs["content_type"] == kind


@pytest.fixture
def commons(monkeypatch):
    """Answer every Commons search without a hit and record it."""
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"query": {"pages": []}})

    connector = WikimediaConnector()
    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    connector.mediawiki = MediaWikiProtocol(rate_limit=0, http_client=client)
    monkeypatch.setattr(ConnectorRegistry, "_connector_instances", {"wikimedia": connector})
    monkeypatch.setattr(ConnectorRegistry, "_connector_classes", {"wikimedia": WikimediaConnector})
    return requests


@pytest.mark.parametrize(
    ("kind", "searches"),
    [
        (ContentType.PHOTO, 1),
        (ContentType.MAP, 1),
        (ContentType.VIDEO, 0),
        (ContentType.ARTWORK, 0),
    ],
)
async def test_empire_name_finds_photos_and_maps_only(commons, kind, searches):
    result = await ConnectorRegistry.get_for_empire("Roman Empire", content_types=[kind])
    assert [r.url.params["gsrsearch"].split()[0] for r in commons] == ["filetype:bitmap"] * searches
    assert (result.sources_searched, result.sources_failed) == (["wikimedia"], [])


@pytest.mark.parametrize("kinds", [[ContentType.VIDEO], [ContentType.VIDEO, ContentType.PHOTO]])
async def test_site_videos_keep_their_share_of_the_limit(monkeypatch, commons, kinds):
    entity = ResolvedEntity("Q1", from_url=True, commons_category="Dara")
    monkeypatch.setattr(wikimedia_resolver._resolver, "resolve", AsyncMock(return_value=entity))
    await ConnectorRegistry.get_for_site("Dara", content_types=kinds, limit_per_source=40)
    videos = {
        r.url.params["gsrsearch"]: r.url.params["gsrlimit"]
        for r in commons
        if "filetype:video" in r.url.params.get("gsrsearch", "")
    }
    assert videos == {'filetype:video incategory:"Dara"': "10", 'filetype:video "Dara"': "10"}


def test_commons_webm_prefers_vp9_even_at_lower_resolution():
    assert (
        mediawiki.pick_best_webm(
            [
                {"type": "video/webm; codecs=vp8", "src": "//example.org/1080p.webm"},
                {"type": "video/webm; codecs=vp9", "src": "//example.org/360p.webm"},
            ]
        )
        == "https://example.org/360p.webm"
    )


@pytest.mark.parametrize("has_webm", [False, True])
async def test_commons_webm_across_both_lookup_paths(monkeypatch, has_webm):
    derivatives = [{"type": "video/mp4", "src": "file.mp4"}, {"type": "video/webm"}]
    if has_webm:
        derivatives.extend(
            {"type": "video/webm; codecs=vp9", "src": f"//example.org/{height}p.webm"}
            for height in [360, 720, 1080]
        )
    page = {
        "title": "File:Dara.ogv",
        "imageinfo": [{"url": "https://example.org/Dara.ogv"}],
        "videoinfo": [{"derivatives": derivatives}],
    }

    def respond(request):
        pages = [page] if request.url.params["prop"] == "videoinfo" else {"1": page}
        return httpx.Response(200, json={"query": {"pages": pages}})

    entity = ResolvedEntity("Q1", video_filenames=["Dara.ogv"])
    monkeypatch.setattr(wikimedia_resolver._resolver, "resolve", AsyncMock(return_value=entity))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        videos = await WikidataConnector(http_client=client).get_by_site("Dara")
        transcodes = await MediaWikiProtocol(http_client=client).get_video_transcodes(["Dara.ogv"])
    selected = "https://example.org/720p.webm"
    assert transcodes == ({"Dara.ogv": selected} if has_webm else {})
    assert videos[0].media_url == (selected if has_webm else "https://example.org/Dara.ogv")


async def test_cached_name_cannot_supply_a_different_or_missing_source_url():
    lookups = []

    def respond(request):
        params = request.url.params
        if params["action"] == "opensearch":
            return httpx.Response(200, json=["Dara", [], [], []])
        qid = params["ids"]
        lookups.append(qid)
        return httpx.Response(200, json={"entities": {qid: {"claims": {}}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        resolver = WikimediaResolver(client)
        first = await resolver.resolve("Dara", "https://www.wikidata.org/wiki/Q1")
        second = await resolver.resolve("Dara", "https://www.wikidata.org/wiki/Q2")
        assert first.qid == "Q1"
        assert second.qid == "Q2"
        assert await resolver.resolve("Dara") is None
        assert await resolver.resolve("Dara", "https://www.wikidata.org/wiki/Q2") is second
        assert lookups == ["Q1", "Q2"]


@pytest.mark.parametrize(
    "source",
    [None, "https://en.wikipedia.org/wiki/Dara", "https://www.wikidata.org/wiki/Q1"],
)
@pytest.mark.parametrize("status", [200, 429])
async def test_lookup_failure_is_not_an_empty_match_or_a_reason_to_guess(source, status):
    actions = []

    def respond(request):
        actions.append(request.url.params["action"])
        return httpx.Response(status, json={"error": {"code": "ratelimited"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        resolver = WikimediaResolver(client)
        with pytest.raises(httpx.HTTPStatusError if status == 429 else ValueError):
            await resolver.resolve("Dara", source)
        assert len(actions) == 1
        assert wikimedia_resolver._cache.size() == 0


async def test_missing_entity_stays_missing():
    payload = {"entities": {"Q1": {"id": "Q1", "missing": ""}}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as client:
        resolver = WikimediaResolver(client)
        assert await resolver.resolve("Dara", "https://www.wikidata.org/wiki/Q1") is None


async def test_mediawiki_api_errors_do_not_count_as_zero_images():
    payload = {"error": {"code": "ratelimited"}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ValueError, match="ratelimited"):
            await MediaWikiProtocol(http_client=client).search_images("Dara")


def test_refreshing_an_existing_entry_does_not_evict_another_site():
    cache = MemoryCache(max_size=2)
    cache.set("a", "one")
    cache.set("b", "two")
    cache.set("b", "updated")
    assert cache.get("a") == "one"
    assert cache.get("b") == "updated"
    cache.set("c", "three")
    assert cache.get("a") is None
    assert cache.get("b") == "updated"
