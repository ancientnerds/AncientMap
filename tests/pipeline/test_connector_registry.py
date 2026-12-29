# SPDX-License-Identifier: AGPL-3.0-only
"""Registry searches keep successes and identify each failed source."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from loguru import logger

from pipeline.connectors import BaseConnector, ConnectorRegistry, ContentItem, ContentType
from pipeline.connectors.protocols.rest import RestProtocol


class FixtureConnector(BaseConnector):
    connector_id = "fixture"
    content_types = [ContentType.PHOTO, ContentType.MAP]

    def __init__(self, source):
        super().__init__()
        self.connector_id = source
        self.calls = []
        self.stopped = asyncio.Event()

    async def get_item(self, item_id):
        raise AssertionError("Unexpected item request")

    async def search(self, **kwargs):
        self.calls.append(kwargs)
        if self.connector_id == "timeout":
            try:
                await asyncio.Event().wait()
            finally:
                self.stopped.set()
        if self.connector_id == "error":
            raise TimeoutError()  # No message, still a failure.
        if self.connector_id == "empty":
            return []
        return [
            ContentItem(
                id=kind.value,
                source=self.connector_id,
                content_type=kind,
                title="Test",
                url="https://example.org",
                relevance_score=score,
            )
            for kind, score in [(ContentType.PHOTO, 1), (ContentType.BOOK, 3), (ContentType.MAP, 2)]
        ]

    get_by_location = search
    get_by_site = search
    get_by_empire = search


@pytest.fixture
def registry(monkeypatch):
    ids = ("matches", "empty", "error", "timeout", "disabled")
    sources = {source: FixtureConnector(source) for source in ids}
    sources["disabled"].available = False
    monkeypatch.setattr(ConnectorRegistry, "_connector_instances", sources)
    monkeypatch.setattr(
        ConnectorRegistry, "_connector_classes", dict.fromkeys(ids, FixtureConnector)
    )
    return sources


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("search_all", {"query": "Rome", "content_type": ContentType.PHOTO}),
        ("get_by_location_all", {"lat": 0, "lon": 4, "content_type": ContentType.PHOTO}),
        ("get_for_site", {"site_name": "Rome", "content_types": [ContentType.PHOTO]}),
        ("get_for_empire", {"empire_name": "Rome", "content_types": [ContentType.PHOTO]}),
    ],
)
async def test_partial_results_name_timeouts_and_errors(registry, method, args):
    result = await getattr(ConnectorRegistry, method)(**args, timeout=0.01)
    assert set(result.sources_failed) == {"timeout", "error"}
    assert set(result.sources_searched) == {"matches", "empty"}
    assert result.items_by_source == {"matches": 1, "empty": 0, "error": 0, "timeout": 0}
    assert result.total_count == 1
    assert result.items[0].content_type == ContentType.PHOTO
    assert registry["matches"].calls[0]["content_type"] == ContentType.PHOTO
    assert not registry["disabled"].calls
    await asyncio.wait_for(registry["timeout"].stopped.wait(), timeout=1)


@pytest.mark.parametrize(
    ("method", "args"),
    [("search_all", {"query": "Rome"}), ("get_by_location_all", {"lat": 0, "lon": 4})],
)
async def test_explicit_sources_and_multiple_types(registry, method, args):
    result = await getattr(ConnectorRegistry, method)(
        **args,
        sources=["matches", "disabled", "missing"],
        content_type=[ContentType.MAP, ContentType.PHOTO],
    )
    assert not registry["disabled"].calls
    assert set(result.sources_failed) == {"disabled", "missing"}
    assert result.sources_searched == ["matches"]
    assert registry["matches"].calls[0]["content_type"] is None
    assert [item.content_type for item in result.items] == [ContentType.MAP, ContentType.PHOTO]
    assert result.items_by_source["matches"] == result.total_count == 2


def test_source_listing_respects_availability(registry):
    enabled = {s.connector_id: s.enabled for s in ConnectorRegistry.list_sources()}
    assert enabled["matches"]
    assert not enabled["disabled"]


@pytest.mark.parametrize(
    "source",
    [
        "ctext",
        "cyark",
        "eamena",
        "hathitrust",
        "historic_england",
        "iiif",
        "internet_archaeology",
        "ireland_smr",
        "jstor",
        "open_heritage_3d",
        "packard",
        "trismegistos",
    ],
)
def test_unimplemented_search_is_not_a_healthy_source(source):
    connector = ConnectorRegistry._connector_classes[source]()
    assert not connector.available
    assert connector.unavailable_reason
    assert not connector.get_source_info().enabled


@pytest.mark.parametrize("source", ["core", "europeana", "geonames", "nara"])
def test_missing_required_key_cannot_advertise_an_enabled_source(source, monkeypatch):
    for name in ("GEONAMES_USERNAME", "NARA_API_KEY", "THEO_EUROPEANA_KEY"):
        monkeypatch.delenv(name, raising=False)
    cls = ConnectorRegistry._connector_classes[source]
    without_key = cls()
    assert not without_key.available
    assert without_key.unavailable_reason
    assert cls(api_key="test").get_source_info().enabled


@pytest.mark.parametrize(
    "source",
    [
        "ariadne",
        "arxiv",
        "core",
        "david_rumsey",
        "europe_pmc",
        "europeana",
        "geonames",
        "getty_aat",
        "getty_tgn",
        "getty_ulan",
        "google_books",
        "internet_archive",
        "met_museum",
        "nara",
        "nomisma",
        "openalex",
        "periodo",
        "pleiades",
        "pleiades_gis",
        "semantic_scholar",
        "sketchfab",
        "wikimedia",
    ],
)
async def test_failed_search_request_reaches_registry(monkeypatch, source):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(503)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw)
    )
    connector = ConnectorRegistry._connector_classes[source](api_key="test")
    monkeypatch.setattr(ConnectorRegistry, "_connector_instances", {source: connector})
    result = await ConnectorRegistry.search_all("Rome", sources=[source])
    assert len(requests) == 1
    assert result.sources_failed == [source]
    assert not result.sources_searched


async def test_geonames_searches_as_the_configured_user(monkeypatch):
    monkeypatch.setenv("GEONAMES_USERNAME", "fixture-user")
    connector = ConnectorRegistry._connector_classes["geonames"]()
    get = AsyncMock(return_value={"geonames": []})
    monkeypatch.setattr(connector.rest, "get", get)
    assert connector.available
    assert await connector.search("Rome") == []
    assert get.await_args.kwargs["params"]["username"] == "fixture-user"


@pytest.mark.parametrize("method", ["search", "get_by_location", "get_item"])
async def test_geonames_preserves_zero_and_absent_coordinates(monkeypatch, method):
    connector = ConnectorRegistry._connector_classes["geonames"]()
    record = {"geonameId": 10, "name": "Rome", "lat": 0}
    payload = record if method == "get_item" else {"geonames": [record]}
    monkeypatch.setattr(connector.rest, "get", AsyncMock(return_value=payload))
    if method == "get_item":
        item = await connector.get_item("10")
    elif method == "get_by_location":
        (item,) = await connector.get_by_location(0, 4)
    else:
        (item,) = await connector.search("Rome")
    assert item.lat == 0
    assert item.lon is None


@pytest.mark.parametrize("method", ["get", "get_raw", "post"])
async def test_rest_diagnostics_omit_query_credentials(method):
    seen = []

    def respond(request):
        seen.append(request.url.params["key"])
        return httpx.Response(503)

    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            rest = RestProtocol("https://example.org", http_client=client)
            with pytest.raises(httpx.HTTPStatusError, match="503") as failure:
                await getattr(rest, method)("search?key=fixture-value")
    finally:
        logger.remove(sink)
    assert seen == ["fixture-value"]
    assert "fixture-value" not in str(failure.value)
    assert "fixture-value" not in "".join(lines)
