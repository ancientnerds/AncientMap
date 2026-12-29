# SPDX-License-Identifier: AGPL-3.0-only
"""A failed fetch or write must leave the previous complete raw file intact."""

import json
import os
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from pipeline.config import settings
from pipeline.ingesters import (
    AncientNerdsOriginalIngester,
    CanmoreScotlandIngester,
    CofleinWalesIngester,
    DAREIngester,
    EarthImpactsIngester,
    HistoricEnglandIngester,
    IrelandNMSIngester,
    NCEIEarthquakesIngester,
    NCEITsunamiObservationsIngester,
    NCEITsunamisIngester,
    NCEIVolcanoesIngester,
    OpenContextIngester,
    ToposTextIngester,
    UNESCOIngester,
    ViciOrgIngester,
    WikidataIngester,
)
from pipeline.ingesters.base import ParsedSite, atomic_write_bytes, atomic_write_json
from pipeline.utils import http


@pytest.fixture(autouse=True)
def isolate_data(monkeypatch, tmp_path):
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)


@pytest.mark.parametrize("failure", [None, "validate", "save"])
def test_rejected_records_do_not_look_like_a_successful_empty_run(monkeypatch, tmp_path, failure):
    ingester = DAREIngester(session=Mock())
    site = ParsedSite(source_id="1", name="" if failure == "validate" else "Site", lat=0, lon=3)
    monkeypatch.setattr(ingester, "fetch", lambda: tmp_path / "source.json")
    monkeypatch.setattr(ingester, "parse", lambda path: iter([site] if failure else []))
    monkeypatch.setattr(ingester, "save_source_record", Mock(side_effect=ValueError("invalid row")))
    result = ingester.run()
    assert result.records_saved == 0
    assert result.records_failed == (1 if failure else 0)
    assert result.success is (failure is None)


def test_historic_england_null_name_uses_existing_display_label():
    site = HistoricEnglandIngester(session=Mock())._parse_feature(
        {
            "geometry": {"type": "Point", "coordinates": [0, 52]},
            "properties": {"ListEntry": 42, "Name": None},
        }
    )
    assert site.name == "Historic site 42"
    assert site.description is None


@pytest.mark.parametrize(
    ("source", "field", "name_field"),
    [
        (CanmoreScotlandIngester, "CANMOREID", "NMRSNAME"),
        (CofleinWalesIngester, "nprn", "name"),
        (HistoricEnglandIngester, "ListEntry", "Name"),
        (UNESCOIngester, "id_no", "name_en"),
    ],
)
def test_missing_record_id_is_not_a_shared_string(source, field, name_field):
    ingester = source(session=Mock())
    feature = {
        "geometry": {"type": "Point", "coordinates": [0, 52]},
        "properties": {field: None, name_field: "Site"},
    }
    assert ingester._parse_feature(feature) is None
    feature["properties"][field] = 0
    assert ingester._parse_feature(feature).source_id == "0"


@pytest.mark.parametrize(
    ("source", "parse"),
    [
        (NCEIEarthquakesIngester, "_parse_earthquake"),
        (NCEITsunamisIngester, "_parse_tsunami"),
    ],
)
@pytest.mark.parametrize(
    ("ids", "expected"), [({}, None), ({"ID": 0, "OBJECTID": 42}, "0"), ({"OBJECTID": 42}, "42")]
)
def test_ncei_record_id_fallback(source, parse, ids, expected):
    parser = getattr(source(session=Mock()), parse)
    result = parser({"attributes": {"LATITUDE": 0, "LONGITUDE": 3, **ids}})
    if expected is None:
        assert result is None
    else:
        assert result["id"] == expected


def test_eruption_requires_record_id():
    ingester = NCEIVolcanoesIngester(session=Mock())
    eruption = {"latitude": 0, "longitude": 3}
    assert ingester._parse_eruption(eruption) is None
    assert ingester._parse_eruption({**eruption, "id": 0})["id"] == "0"


@pytest.mark.parametrize(
    ("write", "content"), [(atomic_write_bytes, b"new"), (atomic_write_json, {"data": "new"})]
)
def test_failed_replacement_preserves_old_file(monkeypatch, tmp_path, write, content):
    target = tmp_path / "source.json"
    target.write_bytes(b"old")

    def deny_replace(self, dest):
        assert dest == target
        raise PermissionError("cannot replace")

    monkeypatch.setattr(Path, "rename", deny_replace)
    monkeypatch.setattr(Path, "replace", deny_replace)
    with pytest.raises(PermissionError, match="cannot replace"):
        write(target, content)
    assert list(tmp_path.iterdir()) == [target]
    assert target.read_bytes() == b"old"


def test_interrupted_download_preserves_the_previous_file(monkeypatch, tmp_path):
    target = tmp_path / "geonames.zip"
    target.write_bytes(b"previous")
    monkeypatch.setattr(
        http, "fetch_with_retry", lambda url: httpx.Response(200, content=b"new content")
    )
    write_bytes = Path.write_bytes

    def disk_full(self, content):
        write_bytes(self, content[:3])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", disk_full)
    with pytest.raises(OSError, match="disk full"):
        http.download_file("https://example.org/geonames.zip", target, force=True)
    assert list(tmp_path.iterdir()) == [target]
    assert target.read_bytes() == b"previous"


@pytest.mark.parametrize("operation", ["verify", "run"])
def test_skip_fetch_ignores_temporary_files_and_directories(monkeypatch, operation):
    ingester = DAREIngester(session=Mock())
    raw = ingester.raw_data_dir / "dare.json"
    raw.write_text("{}", encoding="utf-8")
    os.utime(raw, (1_000_000_000, 1_000_000_000))
    (ingester.raw_data_dir / "incomplete.tmp").write_bytes(b"{")
    (ingester.raw_data_dir / "work").mkdir()
    parse = Mock(return_value=iter([]))
    monkeypatch.setattr(ingester, "parse", parse)
    getattr(ingester, operation)(skip_fetch=True)
    parse.assert_called_once_with(raw)


def _responses(monkeypatch, *payloads):
    responses = iter(payloads)

    def respond(request):
        payload = next(responses)
        if isinstance(payload, Exception):
            raise payload
        return httpx.Response(200, json=payload)

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw)
    )


@pytest.mark.parametrize(
    "source",
    [
        AncientNerdsOriginalIngester,
        CanmoreScotlandIngester,
        CofleinWalesIngester,
        DAREIngester,
        EarthImpactsIngester,
        HistoricEnglandIngester,
        IrelandNMSIngester,
        NCEIEarthquakesIngester,
        NCEITsunamisIngester,
        NCEITsunamiObservationsIngester,
        NCEIVolcanoesIngester,
        OpenContextIngester,
        ToposTextIngester,
        UNESCOIngester,
        ViciOrgIngester,
        WikidataIngester,
    ],
)
def test_error_payload_cannot_be_saved_as_an_empty_dataset(monkeypatch, source):
    ingester = source(session=Mock())
    monkeypatch.setattr(ingester, "REQUEST_DELAY", 0, raising=False)
    error = {"error": {"code": 500}}
    _responses(monkeypatch, error, error)
    with pytest.raises((KeyError, ValueError)):
        ingester.fetch()
    assert not list(ingester.raw_data_dir.iterdir())


@pytest.mark.parametrize(
    "source",
    [
        HistoricEnglandIngester,
        IrelandNMSIngester,
        NCEIEarthquakesIngester,
        NCEITsunamisIngester,
        OpenContextIngester,
    ],
)
def test_second_page_failure_cannot_replace_previous_dataset(monkeypatch, source):
    ingester = source(session=Mock())
    monkeypatch.setattr(ingester, "PAGE_SIZE", 1)
    monkeypatch.setattr(ingester, "REQUEST_DELAY", 0, raising=False)
    raw = ingester.raw_data_dir / f"{ingester.source_id}.json"
    raw.write_bytes(b"previous")
    # Open Context names its total only in the record IDs.
    first = {"features": [{"id": "#record-1-of-2"}]}
    _responses(monkeypatch, first, OSError("page 2 failed"))
    with pytest.raises(OSError, match="page 2 failed"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_canmore_rejects_missing_ids_when_count_is_positive(monkeypatch):
    ingester = CanmoreScotlandIngester(session=Mock())
    _responses(monkeypatch, {"count": 1}, {"objectIds": []})
    with pytest.raises(ValueError, match="Canmore"):
        ingester.fetch()
    assert not list(ingester.raw_data_dir.iterdir())


def test_an_explicit_empty_feature_list_is_a_valid_page(monkeypatch):
    ingester = HistoricEnglandIngester(session=Mock())
    _responses(monkeypatch, {"features": []})
    path = ingester.fetch()
    assert json.loads(path.read_text(encoding="utf-8"))["features"] == []


@pytest.mark.parametrize("features", [None, {}, ""])
def test_invalid_feature_list_cannot_end_pagination(monkeypatch, features):
    ingester = HistoricEnglandIngester(session=Mock())
    _responses(monkeypatch, {"features": features})
    with pytest.raises(ValueError, match="features"):
        ingester.fetch()
    assert not list(ingester.raw_data_dir.iterdir())


def test_verify_rejects_missing_feature_list_before_parsing(monkeypatch):
    ingester = DAREIngester(session=Mock())
    (ingester.raw_data_dir / "dare.json").write_text("{}", encoding="utf-8")
    result = ingester.verify(skip_fetch=True)
    assert not result.parse_ok
    assert "features" in result.error


@pytest.mark.parametrize(("lat", "lon"), [(0, 20), (32, 0)])
def test_topostext_keeps_zero_coordinates(lat, lon):
    site = ToposTextIngester(session=Mock())._parse_place({"id": "test", "lat": lat, "lon": lon})
    assert (site.lat, site.lon) == (lat, lon)
