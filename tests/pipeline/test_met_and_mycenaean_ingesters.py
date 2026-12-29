# SPDX-License-Identifier: AGPL-3.0-only
"""Distinguish a missing response or measurement from a genuine zero."""

import json
from unittest.mock import Mock

import httpx
import pytest

from pipeline.config import settings
from pipeline.ingesters import MetMuseumIngester, MycenaeanAtlasIngester


@pytest.fixture(autouse=True)
def isolate_data(monkeypatch, tmp_path):
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)


@pytest.fixture
def met(monkeypatch):
    ingester = MetMuseumIngester(session=Mock())
    ingester.DEPARTMENTS = {10: "Egyptian Art", 13: "Greek and Roman Art"}
    replies = {
        "10": {"objectIDs": [1]},
        "13": {"objectIDs": [2]},
        "1": {"objectID": 1, "country": "Egypt"},
        "2": {"objectID": 2},
        "None": {"error": "missing ID"},
    }

    def respond(request):
        key = request.url.params.get("departmentIds") or request.url.path.rsplit("/", 1)[-1]
        reply = replies[key]
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json=reply)

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw)
    )
    return ingester, replies


@pytest.mark.parametrize(
    ("key", "reply", "error"),
    [
        ("13", httpx.Response(503), httpx.HTTPStatusError),
        ("2", httpx.Response(429), httpx.HTTPStatusError),
        ("13", httpx.Response(206, json={"objectIDs": [2]}), ValueError),
        ("2", httpx.Response(206, json={"objectID": 2}), ValueError),
        ("13", httpx.ReadTimeout("department"), httpx.ReadTimeout),
        ("2", httpx.ReadTimeout("object"), httpx.ReadTimeout),
        ("13", httpx.Response(200, text="{"), json.JSONDecodeError),
        ("2", httpx.Response(200, text="{"), json.JSONDecodeError),
        ("13", [], ValueError),
        ("2", [], ValueError),
        ("13", {"error": "failed"}, (KeyError, ValueError)),
        ("13", {"objectIDs": "2"}, ValueError),
        ("13", {"objectIDs": [None]}, ValueError),
        ("13", {"objectIDs": None, "total": 1}, ValueError),
        ("13", {"objectIDs": [2], "total": 2}, ValueError),
        ("2", {"error": "failed"}, (KeyError, ValueError)),
        ("2", {"objectID": 1}, ValueError),
    ],
)
def test_failed_met_request_preserves_previous_file(met, key, reply, error):
    ingester, replies = met
    raw = ingester.raw_data_dir / "met_museum.json"
    raw.write_bytes(b"previous")
    replies[key] = reply
    with pytest.raises(error):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


@pytest.mark.parametrize("ids", [None, []])
def test_met_can_publish_a_successful_empty_response(met, ids):
    ingester, replies = met
    replies["10"] = {"objectIDs": ids, "total": 0}
    replies["13"] = {"objectIDs": ids}
    data = json.loads(ingester.fetch().read_text(encoding="utf-8"))
    assert data["objects"] == []
    assert data["metadata"]["total_objects"] == 0


def test_met_keeps_only_objects_with_locations(met):
    ingester, replies = met
    data = json.loads(ingester.fetch().read_text(encoding="utf-8"))
    assert data["objects"] == [replies["1"]]
    assert data["metadata"]["total_objects"] == 1


@pytest.mark.parametrize(
    ("accuracy", "expected"),
    [
        ("", None),  # Short row, missing trailing field.
        (",", None),
        (",unknown", None),
        (",-1", None),
        (",0", 10),  # Gazetteer code for a precise location.
        (", 42 ", 42),
    ],
)
def test_atlas_preserves_known_precision_only(tmp_path, accuracy, expected):
    ingester = MycenaeanAtlasIngester(session=Mock())
    raw = tmp_path / "atlas.csv"
    raw.write_text(
        f"place_key,site_name,latitude,longitude,accuracy_m\n1,Site,37,23{accuracy}\n",
        encoding="utf-8",
    )
    (site,) = ingester.parse(raw)
    assert site.precision_meters == expected
    assert site.precision_reason == (ingester.source_id if expected is not None else None)


def test_atlas_header_only_is_empty(tmp_path):
    ingester = MycenaeanAtlasIngester(session=Mock())
    raw = tmp_path / "atlas.csv"
    raw.write_text("place_key,site_name,latitude,longitude,accuracy_m\n", encoding="utf-8")
    assert list(ingester.parse(raw)) == []


@pytest.mark.parametrize(
    ("source", "payload"),
    [
        (MetMuseumIngester, '{"error": "failed"}'),
        (MetMuseumIngester, '{"objects": {}}'),
        (MycenaeanAtlasIngester, ""),
    ],
)
def test_invalid_raw_file_cannot_reset_source_count(source, payload):
    session = Mock()
    metadata = session.query.return_value.filter_by.return_value.first.return_value
    metadata.record_count = 7
    ingester = source(session=session)
    (ingester.raw_data_dir / "input").write_text(payload, encoding="utf-8")
    with pytest.raises((KeyError, ValueError)):
        ingester.run(skip_fetch=True)
    assert metadata.record_count == 7
    session.commit.assert_not_called()
