# SPDX-License-Identifier: AGPL-3.0-only
"""A failed or partial download must not replace the last complete raw file."""

import json
from unittest.mock import Mock

import httpx
import openpyxl
import pytest

from pipeline.config import settings
from pipeline.ingesters import (
    CanmoreScotlandIngester,
    DavidRumseyIngester,
    EAMENAIngester,
    EarthImpactsIngester,
    EuropeanaIngester,
    HolVolIngester,
    LISTInscriptionsIngester,
    MycenaeanAtlasIngester,
    NCEITsunamiObservationsIngester,
    NCEIVolcanoesIngester,
    NomismaIngester,
    OpenContextIngester,
    OSMHistoricIngester,
    OXREPShipwrecksIngester,
    RadiocarbonPaleoIngester,
    SketchfabIngester,
    WikidataIngester,
    mycenaean_atlas,
)

RAW_FILES = {
    CanmoreScotlandIngester: "canmore_scotland.json",
    DavidRumseyIngester: "david_rumsey.json",
    EAMENAIngester: "eamena.json",
    EuropeanaIngester: "europeana.json",
    HolVolIngester: "volcanic_holvol.json",
    LISTInscriptionsIngester: "list_inscriptions.geojson",
    MycenaeanAtlasIngester: "mycenaean_atlas.csv",
    NCEITsunamiObservationsIngester: "ncei_tsunami_observations.json",
    NCEIVolcanoesIngester: "ncei_volcanoes.json",
    NomismaIngester: "coins_nomisma.json",
    OpenContextIngester: "open_context.json",
    OSMHistoricIngester: "osm_historic.json",
    OXREPShipwrecksIngester: "shipwrecks_oxrep.json",
    RadiocarbonPaleoIngester: "radiocarbon_paleo.json",
    SketchfabIngester: "models_sketchfab.json",
}


@pytest.fixture(autouse=True)
def isolate_data(monkeypatch, tmp_path):
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)
    monkeypatch.setattr("time.sleep", lambda seconds: None)


def _serve(monkeypatch, respond):
    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw)
    )


def _with_previous_file(source):
    ingester = source(session=Mock())
    raw = ingester.raw_data_dir / RAW_FILES[source]
    raw.write_bytes(b"previous")
    return ingester, raw


def _saved(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _hazel(monkeypatch, pages, details):
    """Serve list pages by number and one detail per record ID."""

    def respond(request):
        tail = request.url.path.rsplit("/", 1)[-1]
        if tail.isdigit():
            reply = details[tail]
        else:
            reply = pages[int(request.url.params.get("page", 1)) - 1]
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    _serve(monkeypatch, respond)


def _page(*ids, pages=2, total=3):
    items = [{"id": i, "latitude": 1, "longitude": 2, "year": 1900} for i in ids]
    return {"items": items, "totalPages": pages, "totalItems": total}


DETAILS = {str(i): {"id": i, "comments": f"<p>{i}</p>"} for i in range(4)}
HAZEL_SOURCES = [
    (NCEITsunamiObservationsIngester, "observations"),
    (NCEIVolcanoesIngester, "volcanoes"),
]


@pytest.mark.parametrize(("source", "field"), HAZEL_SOURCES)
def test_hazel_list_is_read_to_its_last_page(monkeypatch, source, field):
    _hazel(monkeypatch, [_page(0, 1), _page(2)], DETAILS)
    records = _saved(source(session=Mock()).fetch())[field]
    assert [r["id"] for r in records] == ["0", "1", "2"]


@pytest.mark.parametrize(("source", "field"), HAZEL_SOURCES)
@pytest.mark.parametrize(
    "second",
    [
        _page(),  # An empty page before the reported end.
        _page(1),  # The same record again.
        _page(None),
        _page("", 2, total=4),
        _page(2, total=4),
        httpx.Response(204),
        {"error": "failed"},
    ],
    ids=["empty", "repeated", "null-id", "blank-id", "short", "no-content", "error"],
)
def test_incomplete_hazel_list_preserves_previous_file(monkeypatch, source, field, second):
    ingester, raw = _with_previous_file(source)
    _hazel(monkeypatch, [_page(0, 1), second], DETAILS)
    with pytest.raises((KeyError, ValueError)):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


@pytest.mark.parametrize(("source", "field"), HAZEL_SOURCES)
def test_hazel_can_report_an_empty_list(monkeypatch, source, field):
    _hazel(monkeypatch, [_page(pages=0, total=0)], DETAILS)
    assert _saved(source(session=Mock()).fetch())[field] == []


def test_tsunami_observation_without_an_id_gets_no_invented_one():
    parse = NCEITsunamiObservationsIngester(session=Mock())._parse_observation
    place = {"latitude": 1, "longitude": 2, "year": 1900}
    assert parse(place) is None
    assert parse({**place, "id": None, "runupId": 7})["id"] == "7"
    assert parse({**place, "id": 0, "runupId": 7})["id"] == "0"


@pytest.mark.parametrize(("flag", "doubtful"), [("n", False), ("y", True), (None, False)])
def test_only_a_doubtful_observation_is_described_as_doubtful(flag, doubtful):
    ingester = NCEITsunamiObservationsIngester(session=Mock())
    record = ingester._parse_observation(
        {"id": 1, "latitude": 1, "longitude": 2, "waterHeight": 3, "doubtful": flag}
    )
    description = ingester._observation_to_site(record).description
    assert ("Doubtful" in description) is doubtful


@pytest.mark.parametrize(
    "detail",
    [
        httpx.Response(500),
        httpx.Response(204),
        httpx.Response(200, text="<html>Service unavailable</html>"),
        {"error": "failed"},
        {"id": 3, "comments": "Another eruption"},
    ],
    ids=["http-500", "no-content", "html", "error", "other-id"],
)
def test_failed_eruption_detail_preserves_previous_file(monkeypatch, detail):
    from pipeline.utils.http import HTTPError

    ingester, raw = _with_previous_file(NCEIVolcanoesIngester)
    _hazel(monkeypatch, [_page(0, 1), _page(2)], {**DETAILS, "2": detail})
    with pytest.raises((HTTPError, ValueError)):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_eruption_without_comments_keeps_them_missing(monkeypatch):
    _hazel(monkeypatch, [_page(0, 1), _page(2)], {**DETAILS, "2": {"id": 2}})
    eruptions = _saved(NCEIVolcanoesIngester(session=Mock()).fetch())["volcanoes"]
    assert [e["comments"] for e in eruptions] == ["<p>0</p>", "<p>1</p>", None]


def _canmore(monkeypatch, count, ids, features):
    replies = iter([{"count": count}, {"objectIds": ids}, {"features": [{}] * features}])
    _serve(monkeypatch, lambda request: httpx.Response(200, json=next(replies)))


@pytest.mark.parametrize(
    ("count", "ids", "features"),
    [(3, [1, 2, 3], 2), (3, [1, 2], 2)],
    ids=["missing-rows", "missing-ids"],
)
def test_canmore_with_missing_final_rows_preserves_previous_file(monkeypatch, count, ids, features):
    ingester, raw = _with_previous_file(CanmoreScotlandIngester)
    _canmore(monkeypatch, count, ids, features)
    with pytest.raises(ValueError, match="Canmore"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_canmore_publishes_the_reported_number_of_rows(monkeypatch):
    _canmore(monkeypatch, 3, [1, 2, 3], 3)
    path = CanmoreScotlandIngester(session=Mock()).fetch()
    assert _saved(path)["metadata"]["total_features"] == 3


ATLAS_ROW = "<table><tr>" + "".join(
    f"<td>{cell}</td>" for cell in ("C1", "Site", "Crete", "", "35", "25", "0", "10")
)


@pytest.mark.parametrize(
    "page",
    [
        "<html><body>Database connection failed</body></html>",
        "<table><tr><th>Place Key</th></tr></table>",
        "",
    ],
)
def test_atlas_html_failure_is_not_an_empty_catalogue(monkeypatch, page):
    ingester, raw = _with_previous_file(MycenaeanAtlasIngester)
    monkeypatch.setattr(mycenaean_atlas, "REGIONS", ["Crete", "Psara"])
    _serve(monkeypatch, lambda request: httpx.Response(200, text=page))
    with pytest.raises(ValueError, match="helladic.info"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_atlas_accepts_a_region_without_sites(monkeypatch):
    monkeypatch.setattr(mycenaean_atlas, "REGIONS", ["Crete", "Psara"])
    pages = {"Crete": ATLAS_ROW, "Psara": "<table></table>"}
    _serve(
        monkeypatch, lambda request: httpx.Response(200, text=pages[request.url.params["Region"]])
    )
    ingester = MycenaeanAtlasIngester(session=Mock())
    (site,) = ingester.parse(ingester.fetch())
    assert site.source_id == "C1"


@pytest.mark.parametrize("broken", ["all", "one"])
@pytest.mark.parametrize("reply", [httpx.Response(503), httpx.Response(200, json={"error": "x"})])
def test_failed_nomisma_query_preserves_previous_file(monkeypatch, broken, reply):
    from pipeline.utils.http import HTTPError

    ingester, raw = _with_previous_file(NomismaIngester)

    def respond(request):
        if broken == "all" or "nmo:Hoard ;" in request.url.params["query"]:
            return reply
        return httpx.Response(200, json={"results": {"bindings": []}})

    _serve(monkeypatch, respond)
    with pytest.raises((HTTPError, KeyError)):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_nomisma_can_publish_successful_empty_answers(monkeypatch):
    _serve(monkeypatch, lambda request: httpx.Response(200, json={"results": {"bindings": []}}))
    data = _saved(NomismaIngester(session=Mock()).fetch())
    assert data["mints"] == data["hoards"] == data["finds"] == data["rulers"] == []


@pytest.mark.parametrize(
    "reply", [httpx.Response(503), httpx.Response(200, json={"error": "failed"})]
)
def test_holvol_without_any_source_preserves_previous_file(monkeypatch, reply):
    ingester, raw = _with_previous_file(HolVolIngester)
    _serve(monkeypatch, lambda request: reply)
    with pytest.raises(RuntimeError, match="Smithsonian"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_holvol_keeps_its_second_source(monkeypatch):
    volcano = {
        "properties": {"Volcano_Number": 1},
        "geometry": {"type": "Point", "coordinates": [2, 1]},
    }

    def respond(request):
        if request.url.host == "webservices.volcano.si.edu":
            return httpx.Response(200, json={"features": [volcano]})
        return httpx.Response(503)

    _serve(monkeypatch, respond)
    (eruption,) = _saved(HolVolIngester(session=Mock()).fetch())["eruptions"]
    assert eruption["id"] == "gvp_1"


def test_failed_oxrep_download_is_not_replaced_by_a_placeholder(monkeypatch):
    ingester, raw = _with_previous_file(OXREPShipwrecksIngester)
    _serve(monkeypatch, lambda request: httpx.Response(503))
    with pytest.raises(RuntimeError, match="Download it manually"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


@pytest.mark.parametrize("workbook", ["corrupt", "header-only", "broken-row"])
def test_unreadable_oxrep_workbook_preserves_previous_file(monkeypatch, workbook):
    ingester, raw = _with_previous_file(OXREPShipwrecksIngester)
    excel = ingester.raw_data_dir / "oxrep-shipwrecks.xlsx"
    if workbook == "corrupt":
        excel.write_bytes(b"<html>")
    else:
        book = openpyxl.Workbook()
        book.active.append(["wreck id", "wreck name", "latitude", "longitude", "earliest date"])
        if workbook == "broken-row":
            book.active.append([1, "Readable", 1, 2, 100])
            book.active.append([2, "Broken", 1, 2, 200])
            parse_year = ingester._parse_year
            monkeypatch.setattr(
                ingester, "_parse_year", lambda value: 1 // 0 if value == 200 else parse_year(value)
            )
        book.save(excel)
    with pytest.raises(Exception, match="zip|No shipwrecks|zero"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_oxrep_workbook_is_published(monkeypatch):
    ingester = OXREPShipwrecksIngester(session=Mock())
    book = openpyxl.Workbook()
    book.active.append(["wreck id", "wreck name", "latitude", "longitude", "earliest date"])
    book.active.append([1, "Readable", 1, 2, -100])
    book.save(ingester.raw_data_dir / "oxrep-shipwrecks.xlsx")
    (site,) = ingester.parse(ingester.fetch())
    assert (site.source_id, site.name, site.period_start) == ("oxrep_1", "Readable", -100)


@pytest.fixture
def osm(monkeypatch):
    monkeypatch.setattr(OSMHistoricIngester, "HISTORIC_TAGS", ["tomb", "castle"])
    monkeypatch.setattr(OSMHistoricIngester, "REGIONS", {"here": (0, 0, 1, 1)})
    return _with_previous_file(OSMHistoricIngester)


# Overpass answers 200 with whatever it had collected when a query runs out of time.
TIMED_OUT = {"elements": [{"type": "node", "id": 9}], "remark": "runtime error: Query timed out"}


@pytest.mark.parametrize("reply", [httpx.Response(504), httpx.Response(200, json=TIMED_OUT)])
def test_osm_without_any_answer_preserves_previous_file(monkeypatch, osm, reply):
    ingester, raw = osm
    _serve(monkeypatch, lambda request: reply)
    with pytest.raises(RuntimeError, match="2 requests failed"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_osm_query_that_every_endpoint_refused_preserves_previous_file(monkeypatch, osm):
    ingester, raw = osm

    def respond(request):
        if b"castle" in request.content:
            return httpx.Response(200, json=TIMED_OUT)
        return httpx.Response(200, json={"elements": [{"type": "node", "id": 1}]})

    _serve(monkeypatch, respond)
    with pytest.raises(RuntimeError, match="1 requests failed, first: castle/here"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_osm_asks_the_next_endpoint_after_a_timeout(monkeypatch, osm):
    def respond(request):
        if request.url.host == "overpass-api.de":
            return httpx.Response(200, json={"elements": [{"type": "node", "id": 1}]})
        return httpx.Response(200, json=TIMED_OUT)

    _serve(monkeypatch, respond)
    data = _saved(osm[0].fetch())
    assert [e["id"] for e in data["elements"]] == [1]


@pytest.fixture
def searches(monkeypatch):
    """Importers that ask for overlapping samples, each reduced to two requests."""
    monkeypatch.setattr("pipeline.api_config.get_europeana_api_key", lambda: "test")
    monkeypatch.setattr("pipeline.api_config.get_sketchfab_api_key", lambda: None)
    monkeypatch.setattr(DavidRumseyIngester, "SEARCHES", [{"q": "good"}, {"q": "bad"}])
    monkeypatch.setattr(EuropeanaIngester, "SEARCH_QUERIES", ["good", "bad"])
    monkeypatch.setattr(SketchfabIngester, "SEARCH_QUERIES", ["good"])
    monkeypatch.setattr(SketchfabIngester, "COLLECTIONS", ["bad"])


GOOD = {
    DavidRumseyIngester: {"results": [{"id": "1", "bounds": "0,0,1,1"}]},
    EuropeanaIngester: {
        "success": True,
        "items": [{"id": "/1", "edmPlaceLatitude": ["1"], "edmPlaceLongitude": ["2"]}],
    },
    SketchfabIngester: {"results": [{"uid": "1", "name": "Model"}]},
    EAMENAIngester: {"resourceinstanceid": "1", "resource": {"Geometry": [{}]}},
}
RECORDS = {
    DavidRumseyIngester: "maps",
    EuropeanaIngester: "items",
    SketchfabIngester: "models",
    EAMENAIngester: "results",
}


def _search_replies(monkeypatch, source, good, bad):
    def respond(request):
        if request.url.path == "/resources/":
            base = EAMENAIngester.API_BASE
            return httpx.Response(200, json={"ldp:contains": [f"{base}/good", f"{base}/bad"]})
        return bad if "bad" in str(request.url) else good

    _serve(monkeypatch, respond)


@pytest.mark.parametrize("source", GOOD)
@pytest.mark.parametrize(
    "bad", [httpx.Response(503), httpx.Response(200, text="<html>")], ids=["http-503", "html"]
)
def test_search_import_without_any_answer_preserves_previous_file(
    monkeypatch, searches, source, bad
):
    ingester, raw = _with_previous_file(source)
    _search_replies(monkeypatch, source, bad, bad)
    with pytest.raises(RuntimeError, match="2 requests failed"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


@pytest.mark.parametrize("source", [s for s in GOOD if s is not EAMENAIngester])
def test_partial_search_import_counts_its_failures(monkeypatch, searches, source):
    _search_replies(
        monkeypatch, source, httpx.Response(200, json=GOOD[source]), httpx.Response(503)
    )
    data = _saved(source(session=Mock()).fetch())
    assert len(data[RECORDS[source]]) == 1
    assert data["metadata"]["failed_queries"] == 1


def test_eamena_with_one_unread_resource_preserves_previous_file(monkeypatch):
    # Every resource has its own request. No other answer covers a failed one.
    ingester, raw = _with_previous_file(EAMENAIngester)
    good = httpx.Response(200, json=GOOD[EAMENAIngester])
    _search_replies(monkeypatch, EAMENAIngester, good, httpx.Response(503))
    with pytest.raises(RuntimeError, match="1 requests failed, first: .*/bad"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_eamena_error_payload_is_not_an_empty_catalogue(monkeypatch):
    ingester, raw = _with_previous_file(EAMENAIngester)
    _serve(monkeypatch, lambda request: httpx.Response(200, json={"error": "failed"}))
    with pytest.raises(KeyError, match="ldp:contains"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_radiocarbon_answer_without_localities_preserves_previous_file(monkeypatch):
    ingester, raw = _with_previous_file(RadiocarbonPaleoIngester)
    _serve(monkeypatch, lambda request: httpx.Response(200, json={"success": True}))
    with pytest.raises(KeyError, match="localities"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_interrupted_list_download_preserves_previous_file(monkeypatch):
    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"features": ['
            raise httpx.ReadError("connection lost")

    ingester, raw = _with_previous_file(LISTInscriptionsIngester)
    _serve(monkeypatch, lambda request: httpx.Response(200, stream=Interrupted()))
    with pytest.raises(httpx.ReadError):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"
    assert list(ingester.raw_data_dir.iterdir()) == [raw]


@pytest.mark.parametrize(
    "source",
    [
        EAMENAIngester,
        EuropeanaIngester,
        HolVolIngester,
        LISTInscriptionsIngester,
        NomismaIngester,
        OSMHistoricIngester,
        OXREPShipwrecksIngester,
        RadiocarbonPaleoIngester,
    ],
)
def test_raw_file_without_its_records_cannot_reset_the_source_count(monkeypatch, searches, source):
    ingester, raw = _with_previous_file(source)
    raw.write_text('{"error": "failed"}', encoding="utf-8")
    metadata = ingester.session.query.return_value.filter_by.return_value.first.return_value
    metadata.record_count = 7
    with pytest.raises(KeyError):
        ingester.run(skip_fetch=True)
    assert metadata.record_count == 7


def test_eruption_detail_may_send_its_id_as_text(monkeypatch):
    _hazel(monkeypatch, [_page(1, pages=1, total=1)], {"1": {"id": "1", "comments": "text"}})
    records = _saved(NCEIVolcanoesIngester(session=Mock()).fetch())["volcanoes"]
    assert [r["comments"] for r in records] == ["text"]


def _open_context(monkeypatch, total, pages):
    """Serve the reply recorded on 2026-03-03 for response=geo-record, one record per page.

    It has no totalResults. Only the record IDs name the total.
    """
    monkeypatch.setattr(OpenContextIngester, "PAGE_SIZE", 1)

    def respond(request):
        start = int(request.url.params["start"])
        record = {
            "id": f"#record-{start + 1}{total}",
            "label": f"Locus {start}",
            "type": "Feature",
            "category": "oc-api:geo-record",
            "geometry": {"type": "Point", "coordinates": [40.813539, 37.830333]},
            "properties": {
                "id": f"#rec-{start + 1}{total}",
                "feature-type": "item record",
                "uri": f"http://opencontext.org/subjects/{start}",
                "project label": "Kenan Tepe",
            },
        }
        return httpx.Response(200, json={"features": [record] if start < pages else []})

    _serve(monkeypatch, respond)


def test_open_context_reads_every_page_of_the_total_in_its_record_ids(monkeypatch):
    _open_context(monkeypatch, "-of-3", pages=3)
    ingester = OpenContextIngester(session=Mock())
    path = ingester.fetch()
    assert [site.source_id for site in ingester.parse(path)] == ["0", "1", "2"]
    assert _saved(path)["metadata"]["total_available"] == 3


@pytest.mark.parametrize(
    ("total", "pages", "message"),
    [("-of-250", 1, "250"), ("-of-250", 0, "no records"), ("", 1, "#record-1")],
    ids=["empty-second-page", "empty-first-page", "id-without-total"],
)
def test_open_context_without_its_total_or_a_page_preserves_previous_file(
    monkeypatch, total, pages, message
):
    ingester, raw = _with_previous_file(OpenContextIngester)
    _open_context(monkeypatch, total, pages)
    with pytest.raises(ValueError, match=message):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


YEARS = [
    ("-12600-01-01T00:00:00Z", -12600),
    ("-698000-01-01T00:00:00Z", -698000),
    ("-0500-01-01T00:00:00Z", -500),
    ("1500-01-01T00:00:00Z", 1500),
    ("http://www.wikidata.org/.well-known/genid/25f5", None),
    ("", None),
    (None, None),
]


@pytest.mark.parametrize(("value", "year"), YEARS)
def test_wikidata_year_keeps_all_its_digits(value, year):
    dated = {} if value is None else {"inception": {"value": value}}
    site = WikidataIngester(session=Mock())._parse_result(
        {
            "item": {"value": "http://www.wikidata.org/entity/Q1"},
            "itemLabel": {"value": "Site"},
            "coord": {"value": "Point(1 2)"},
            **dated,
        }
    )
    assert site.period_start == year


@pytest.mark.parametrize(("value", "year"), YEARS)
def test_nomisma_year_keeps_all_its_digits(value, year):
    mint = NomismaIngester(session=Mock())._parse_mint(
        {
            "mint": {"value": "http://nomisma.org/id/mint"},
            "lat": {"value": "1"},
            "lon": {"value": "2"},
            "startDate": {"value": value},
        }
    )
    assert mint["start_date"] == year


def test_inscription_without_an_id_gets_no_invented_one(tmp_path):
    ids = [{"LIST-ID": 0}, {"LIST-ID": 7}, {"LIST-ID": None}, {}]
    geometry = {"type": "Point", "coordinates": [1, 2]}
    raw = tmp_path / "list_inscriptions.geojson"
    raw.write_text(json.dumps({"features": [{"geometry": geometry, "properties": i} for i in ids]}))
    sites = LISTInscriptionsIngester(session=Mock()).parse(raw)
    assert [site.source_id for site in sites] == ["0", "7"]


@pytest.mark.parametrize(("diameter", "precision"), [(2, 1000), (None, None)])
def test_crater_without_a_diameter_has_no_precision(diameter, precision):
    feature = {
        "geometry": {"type": "Point", "coordinates": [1, 2]},
        "properties": {"crater_name": "Crater", "diameter_km": diameter},
    }
    site = EarthImpactsIngester(session=Mock())._feature_to_site(feature, 0)
    assert site.precision_meters == precision
