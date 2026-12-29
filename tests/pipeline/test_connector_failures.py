# SPDX-License-Identifier: AGPL-3.0-only
"""A connector names an unreadable answer and honors the requested type and request rate."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from pipeline.connectors import ConnectorRegistry, ContentType
from pipeline.connectors.imagery import wikidata
from pipeline.connectors.museums.europeana import EuropeanaConnector
from pipeline.connectors.papers.arxiv import ArXivConnector
from pipeline.connectors.protocols import RestProtocol

_RDF = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
    ' xmlns="http://purl.org/rss/1.0/"><channel/>{}</rdf:RDF>'
)
_PLACE = '<item rdf:about="https://pleiades.stoa.org/places/1"><title>Null Island</title></item>'


@pytest.fixture
def remote(monkeypatch):
    """Answer every request locally and record it."""

    def install(respond):
        requests = []

        def handle(request):
            requests.append(request)
            return respond(request)

        client = httpx.AsyncClient
        monkeypatch.setattr(
            httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw)
        )
        return requests

    return install


@pytest.fixture
def connect(monkeypatch):
    def create(source):
        connector = ConnectorRegistry._connector_classes[source](api_key="test")
        monkeypatch.setattr(ConnectorRegistry, "_connector_instances", {source: connector})
        return connector

    return create


def _outcome(result):
    return result.sources_searched, result.sources_failed, [item.title for item in result.items]


@pytest.mark.parametrize("source", ["pleiades", "pleiades_gis"])
@pytest.mark.parametrize(
    ("feed", "readable"),
    [
        (_RDF.format(_PLACE)[:-20], False),
        ("<html><body>Maintenance</body></html>", False),
        (_RDF.format(""), True),
    ],
    ids=["truncated", "another document", "no places"],
)
async def test_pleiades_feed_that_cannot_be_read_is_not_an_empty_search(
    remote, connect, source, feed, readable
):
    remote(lambda request: httpx.Response(200, text=feed))
    connect(source)
    result = await ConnectorRegistry.search_all("Rome", sources=[source])
    assert _outcome(result) == (([source], [], []) if readable else ([], [source], []))


async def test_pleiades_gis_names_real_zero_coordinates(remote, connect):
    def respond(request):
        if request.url.path == "/search_rss":
            return httpx.Response(200, text=_RDF.format(_PLACE))
        return httpx.Response(200, json={"title": "Null Island", "reprPoint": [0.0, 0.0]})

    remote(respond)
    (item,) = await connect("pleiades_gis").search("Null Island")
    assert (item.lat, item.lon) == (0, 0)
    assert item.description == "Coordinates: 0.0000, 0.0000."


async def test_pleiades_gis_does_not_request_a_location_search_it_cannot_answer(remote, connect):
    requests = remote(lambda request: httpx.Response(200, text=_RDF.format(_PLACE)))
    assert await connect("pleiades_gis").get_by_location(41.9, 12.5) == []
    assert not requests


def _met(objects):
    """Object ID to classification, or to the status of a refused detail request."""

    def respond(request):
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"total": len(objects), "objectIDs": list(objects)})
        object_id = int(request.url.path.rpartition("/")[2])
        if isinstance(objects[object_id], int):
            return httpx.Response(objects[object_id])
        return httpx.Response(
            200,
            json={
                "objectID": object_id,
                "title": str(object_id),
                "isPublicDomain": True,
                "primaryImage": "https://example.org/object.jpg",
                "classification": objects[object_id],
            },
        )

    return respond


@pytest.mark.parametrize(
    ("objects", "kind", "titles"),
    [
        ({1: "Vases", 2: "Paintings"}, ContentType.ARTWORK, ["2"]),
        ({1: "Paintings", 2: "Vases"}, ContentType.ARTIFACT, ["2"]),
        ({1: "Vases", 2: "Paintings"}, None, ["1"]),
        ({1: 503, 2: "Paintings"}, ContentType.ARTWORK, ["2"]),
        ({1: "Vases", 2: "Vases"}, ContentType.ARTWORK, []),
        ({1: "Vases", 2: 404}, ContentType.ARTWORK, []),
        ({1: 404, 2: 404}, None, []),
    ],
)
async def test_met_counts_only_the_requested_type_toward_the_limit(
    remote, connect, objects, kind, titles
):
    remote(_met(objects))
    connect("met_museum")
    result = await ConnectorRegistry.search_all(
        "Rome", content_type=kind, sources=["met_museum"], limit_per_source=1
    )
    assert _outcome(result) == (["met_museum"], [], titles)


@pytest.mark.parametrize(
    "objects",
    [{1: 503, 2: 503}, {1: "Vases", 2: 503}, {1: 429, 2: 404}, {1: 404, 2: 403}],
)
async def test_met_failed_details_without_a_result_are_a_failed_search(remote, connect, objects):
    requests = remote(_met(objects))
    connect("met_museum")
    result = await ConnectorRegistry.search_all(
        "Rome", content_type=ContentType.ARTWORK, sources=["met_museum"]
    )
    assert len(requests) == 3
    assert _outcome(result) == ([], ["met_museum"], [])


@pytest.mark.parametrize(
    ("answer", "readable"), [({"total": 0, "objectIDs": None}, True), ({"message": "x"}, False)]
)
async def test_met_answer_without_object_ids_is_not_an_empty_search(
    remote, connect, answer, readable
):
    remote(lambda request: httpx.Response(200, json=answer))
    connect("met_museum")
    result = await ConnectorRegistry.search_all("Rome", sources=["met_museum"])
    expected = (["met_museum"], [], []) if readable else ([], ["met_museum"], [])
    assert _outcome(result) == expected


@pytest.mark.parametrize(
    ("answer", "titles"),
    [
        ([], None),
        ({"detail": "Request was throttled."}, None),
        ({"results": None}, None),
        ({"results": ["text"]}, None),
        ({"results": [{"name": "Rome"}]}, None),
        ({"results": []}, []),
        ({"results": [{"uid": "a", "name": "Teapot"}]}, []),
        ({"results": [{"name": "Rome"}, {"uid": "a", "name": "Rome"}]}, ["Rome"]),
    ],
)
async def test_sketchfab_answer_that_cannot_be_read_is_not_an_empty_search(
    remote, connect, answer, titles
):
    remote(lambda request: httpx.Response(200, json=answer))
    connect("sketchfab")
    result = await ConnectorRegistry.search_all("Rome", sources=["sketchfab"])
    expected = ([], ["sketchfab"], []) if titles is None else (["sketchfab"], [], titles)
    assert _outcome(result) == expected


async def test_sketchfab_keeps_missing_engagement_apart_from_zero(remote, connect):
    models = [{"uid": "a", "name": "Rome"}, {"uid": "b", "name": "Rome", "likeCount": 0}]
    remote(lambda request: httpx.Response(200, json={"results": models}))
    items = await connect("sketchfab").search("Rome")
    assert [item.like_count for item in items] == [None, 0]
    assert [item.view_count for item in items] == [None, None]


@pytest.mark.parametrize("method", ["search", "get_item"])
async def test_arxiv_waits_between_requests(monkeypatch, remote, method):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    requests = remote(
        lambda request: httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"/>')
    )
    monkeypatch.setattr(asyncio, "get_event_loop", lambda: SimpleNamespace(time=lambda: 5.0))
    monkeypatch.setattr(asyncio, "sleep", sleep)
    connector = ArXivConnector()
    await connector.search("Rome")
    await getattr(connector, method)("2301.00001")
    assert len(requests) == 2
    assert waits == pytest.approx([1 / ArXivConnector.rate_limit])


def test_arxiv_uses_the_client_it_was_given():
    client = SimpleNamespace()
    assert ArXivConnector(http_client=client).http_client is client


async def test_arxiv_context_keeps_a_client_that_is_already_open(monkeypatch):
    clients = [SimpleNamespace(aclose=AsyncMock()) for _ in range(3)]
    monkeypatch.setattr(httpx, "AsyncClient", Mock(side_effect=clients))
    connector = ArXivConnector()
    opened = connector.http_client
    async with connector:
        assert connector.http_client is opened
    opened.aclose.assert_awaited_once()


def _nara(materials):
    records = [
        {"naId": number, "title": str(number), "generalRecordsTypes": [material]}
        for number, material in enumerate(materials)
    ]

    def respond(request):
        wanted = request.url.params.get("typeOfMaterials")
        hits = [
            {"_source": {"record": record}}
            for record in records
            if wanted in (None, *record["generalRecordsTypes"])
        ]
        return httpx.Response(200, json={"body": {"hits": {"hits": hits}}})

    return respond


_NARA_MATERIALS = ["Textual Records", "Photographs and other Graphic Materials"]


@pytest.mark.parametrize(
    ("kind", "titles"), [(ContentType.DOCUMENT, ["0"]), (ContentType.PHOTO, ["1"])]
)
async def test_nara_returns_the_requested_type(remote, connect, kind, titles):
    remote(_nara(_NARA_MATERIALS))
    connect("nara")
    result = await ConnectorRegistry.search_all("Rome", content_type=kind, sources=["nara"])
    assert _outcome(result) == (["nara"], [], titles)
    assert [item.content_type for item in result.items] == [kind]


async def test_nara_labels_photographs_in_a_search_without_a_type(remote, connect):
    remote(_nara(_NARA_MATERIALS))
    items = await connect("nara").search("Rome")
    assert [item.content_type for item in items] == [ContentType.DOCUMENT, ContentType.PHOTO]


@pytest.mark.parametrize(
    ("types", "sent"),
    [
        ([ContentType.PHOTO, ContentType.AUDIO], _NARA_MATERIALS[1]),
        ([ContentType.MAP, ContentType.DOCUMENT], _NARA_MATERIALS[0]),
        ([ContentType.PHOTO, ContentType.DOCUMENT], None),
    ],
)
async def test_a_source_that_can_match_one_requested_type_is_asked_for_it(
    remote, connect, types, sent
):
    requests = remote(_nara(_NARA_MATERIALS))
    connect("nara")
    result = await ConnectorRegistry.search_all("Rome", content_type=types, sources=["nara"])
    assert requests[0].url.params.get("typeOfMaterials") == sent
    assert {item.content_type for item in result.items} == {
        kind for kind in types if kind in (ContentType.PHOTO, ContentType.DOCUMENT)
    }


@pytest.mark.parametrize("method", ["paginate", "paginate_offset"])
@pytest.mark.parametrize("second", [httpx.Response(503), httpx.Response(200, json={"detail": "x"})])
async def test_pagination_does_not_pass_off_a_failed_page_as_the_end(method, second):
    pages = iter([httpx.Response(200, json={"results": [1]}), second])
    transport = httpx.MockTransport(lambda request: next(pages))
    async with httpx.AsyncClient(transport=transport) as client:
        rest = RestProtocol("https://example.org", rate_limit=0, http_client=client)
        with pytest.raises((httpx.HTTPStatusError, KeyError)):
            await getattr(rest, method)("records", limit=1)


async def test_overlapping_searches_keep_the_shared_client_until_the_last_one_ends(monkeypatch):
    client = SimpleNamespace(aclose=AsyncMock())
    monkeypatch.setattr(httpx, "AsyncClient", Mock(return_value=client))
    rest = RestProtocol("https://example.org")
    await rest.__aenter__()
    await rest.__aenter__()
    await rest.__aexit__(None, None, None)
    client.aclose.assert_not_awaited()
    assert rest.client is client
    await rest.__aexit__(None, None, None)
    client.aclose.assert_awaited_once()


_EUROPEANA = {
    "IMAGE": ContentType.PHOTO,
    "TEXT": ContentType.MANUSCRIPT,
    "3D": ContentType.MODEL_3D,
    "VIDEO": ContentType.VIDEO,
    "SOUND": ContentType.AUDIO,
}


def _europeana(request):
    """Every record type once, narrowed by the TYPE filter as the API documents it."""
    wanted = request.url.params.get("qf", "").removeprefix("TYPE:")
    found = [kind for kind in _EUROPEANA if wanted in ("", kind)]
    return httpx.Response(
        200, json={"items": [{"id": f"/1/{kind}", "title": [kind], "type": kind} for kind in found]}
    )


@pytest.mark.parametrize("kind", EuropeanaConnector.content_types)
async def test_europeana_finds_every_type_it_offers(remote, connect, kind):
    remote(_europeana)
    connect("europeana")
    result = await ConnectorRegistry.search_all("Rome", content_type=kind, sources=["europeana"])
    assert [item.content_type for item in result.items] == [kind]


async def test_europeana_labels_a_record_by_its_own_type(remote, connect):
    remote(_europeana)
    items = await connect("europeana").search("Rome")
    assert {item.title: item.content_type for item in items} == _EUROPEANA


async def test_europeana_fills_a_mixed_request_with_what_it_has(remote, connect):
    """The gallery's last tier: only manuscripts can come from Europeana."""
    requests = remote(_europeana)
    connect("europeana")
    result = await ConnectorRegistry.search_all(
        "Rome",
        content_type=[ContentType.MAP, ContentType.ARTIFACT, ContentType.MANUSCRIPT],
        sources=["europeana"],
    )
    assert requests[0].url.params.get("qf") == "TYPE:TEXT"
    assert _outcome(result) == (["europeana"], [], ["TEXT"])


@pytest.mark.parametrize(
    ("answer", "readable"),
    [
        ({"success": True, "totalResults": 0, "items": []}, True),
        ({"success": True, "totalResults": 0}, True),
        ({"success": False, "error": "Invalid API key"}, False),
        ({"success": True, "totalResults": 3}, False),
    ],
)
async def test_europeana_answer_without_items_is_not_an_empty_search(
    remote, connect, answer, readable
):
    remote(lambda request: httpx.Response(200, json=answer))
    connect("europeana")
    result = await ConnectorRegistry.search_all("Rome", sources=["europeana"])
    assert _outcome(result) == ((["europeana"], [], []) if readable else ([], ["europeana"], []))


def _namesake(request):
    """Internet Archive and NARA find a photo and a text whose title holds the name."""
    record = {"naId": 1, "title": "Dara", "generalRecordsTypes": _NARA_MATERIALS[1:]}
    if material := request.url.params.get("typeOfMaterials"):
        record["generalRecordsTypes"] = [material]
    mediatype = request.url.params["q"].rpartition(":")[2]
    doc = {"identifier": "1", "title": "Dara", "mediatype": mediatype}
    return httpx.Response(
        200,
        json={
            "response": {"docs": [doc]},
            "body": {"hits": {"hits": [{"_source": {"record": record}}]}},
        },
    )


@pytest.mark.parametrize("source", ["internet_archive", "nara"])
@pytest.mark.parametrize("lookup", ["get_for_site", "get_for_empire"])
async def test_a_name_alone_brings_no_photos_into_a_popup(
    monkeypatch, remote, connect, source, lookup
):
    """The first photo becomes the hero, and "Dara" is also a first name."""
    requests = remote(_namesake)
    classes = {source: type(connect(source))}
    monkeypatch.setattr(ConnectorRegistry, "_connector_classes", classes)
    find = getattr(ConnectorRegistry, lookup)
    photos = await find("Dara", content_types=[ContentType.PHOTO, ContentType.AUDIO])
    assert _outcome(photos) == ([source], [], [])
    assert not requests
    texts = await find("Dara", content_types=[ContentType.MAP, ContentType.DOCUMENT])
    assert _outcome(texts) == ([source], [], ["Dara"])


@pytest.mark.parametrize(
    ("requested", "labels"),
    [
        (ContentType.BOOK, [ContentType.BOOK]),
        (ContentType.DOCUMENT, [ContentType.DOCUMENT]),
        (ContentType.PHOTO, [ContentType.PHOTO]),
        ([ContentType.BOOK, ContentType.DOCUMENT], [ContentType.BOOK]),
        (None, [ContentType.BOOK]),
    ],
)
async def test_internet_archive_returns_the_requested_type(remote, connect, requested, labels):
    def respond(request):
        mediatype = request.url.params["q"].rpartition(":")[2]
        docs = [{"identifier": "1", "title": "Rome", "mediatype": mediatype}]
        return httpx.Response(200, json={"response": {"docs": docs}})

    remote(respond)
    connect("internet_archive")
    result = await ConnectorRegistry.search_all(
        "Rome", content_type=requested, sources=["internet_archive"]
    )
    assert [item.content_type for item in result.items] == labels


_ATOM = (
    '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
    "<id>http://arxiv.org/abs/2301.00001v1</id><title>Rome</title></entry></feed>"
)
_COMMONS_FILE = {"imageinfo": [{"url": "https://upload.wikimedia.org/rome.jpg"}]}


@pytest.mark.parametrize(
    ("source", "answer"),
    [
        ("arxiv", {"text": _ATOM}),
        ("wikidata", {"json": {"query": {"pages": {"1": _COMMONS_FILE}}}}),
    ],
)
async def test_a_connector_test_leaves_a_running_search_its_client(
    monkeypatch, connect, source, answer
):
    """A connector is one shared object: the founder's test runs beside a visitor's search."""
    started, answered = asyncio.Event(), asyncio.Event()

    class Pool(httpx.AsyncBaseTransport):
        """Closing a connection pool breaks the request that is still under way."""

        closed = False

        async def handle_async_request(self, request):
            if not started.is_set():
                started.set()
                await answered.wait()
                if self.closed:
                    raise httpx.ReadError("connection closed", request=request)
            return httpx.Response(200, **answer)

        async def aclose(self):
            self.closed = True

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=Pool(), **kw))
    entity = SimpleNamespace(qid="Q1", main_image="Rome.jpg", video_filenames=[])
    entity.commons_category = None
    monkeypatch.setattr(wikidata._resolver, "resolve", AsyncMock(return_value=entity))
    monkeypatch.setattr(ConnectorRegistry, "TEST_QUERIES", [("rome", "Rome")])
    connect(source).rate_limit = 0

    visitor = asyncio.create_task(ConnectorRegistry.search_all("Rome", sources=[source]))
    await started.wait()
    tested = await ConnectorRegistry.run_connector_tests(source)
    answered.set()
    result = await visitor
    assert (tested["rome"].result_count, tested["rome"].error) == (1, None)
    assert (result.sources_searched, result.sources_failed) == ([source], [])
    assert len(result.items) == 1
