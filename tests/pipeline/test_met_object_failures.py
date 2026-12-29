# SPDX-License-Identifier: AGPL-3.0-only
"""One lost object request must not throw away a crawl of thousands, nor go unrecorded."""

import json
from unittest.mock import Mock

import httpx
import pytest

from pipeline.config import settings
from pipeline.ingesters import MetMuseumIngester
from pipeline.utils.http import fetch_with_retry


@pytest.fixture
def met(monkeypatch, tmp_path):
    """Two objects from Egypt. replies[path] is a list of answers, the last one repeats."""
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)
    monkeypatch.setattr(fetch_with_retry.retry, "sleep", lambda _seconds: None)
    ingester = MetMuseumIngester(session=Mock())
    ingester.DEPARTMENTS = {10: "Egyptian Art"}
    replies = {"objects": [{"objectIDs": [1, 2], "total": 2}]}
    replies |= {str(n): [{"objectID": n, "country": "Egypt"}] for n in (1, 2)}

    def respond(request):
        answers = replies[request.url.path.rsplit("/", 1)[-1]]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw)
    )
    raw = ingester.raw_data_dir / "met_museum.json"
    raw.write_bytes(b"previous")
    return ingester, replies, raw


FAILED = [
    httpx.Response(404, json={"message": "ObjectID not found"}),
    httpx.Response(429),
    httpx.Response(503),
    httpx.Response(206, json={"objectID": 2}),
    httpx.Response(200, text="{"),
    httpx.ReadTimeout("object"),
    httpx.RemoteProtocolError("connection closed"),
    [],
    {"error": "failed"},
    {"objectID": 1},
]


@pytest.mark.parametrize("answer", FAILED)
def test_a_failed_object_is_recorded_and_the_others_are_kept(met, answer):
    ingester, replies, _raw = met
    replies["2"] = [answer]
    data = json.loads(ingester.fetch().read_text(encoding="utf-8"))
    assert [obj["objectID"] for obj in data["objects"]] == [1]
    assert data["metadata"]["total_objects"] == 1
    assert data["metadata"]["failed_object_ids"] == [2]


def test_a_timeout_is_asked_again(met):
    ingester, replies, _raw = met
    replies["2"].insert(0, httpx.ReadTimeout("object"))
    data = json.loads(ingester.fetch().read_text(encoding="utf-8"))
    assert [obj["objectID"] for obj in data["objects"]] == [1, 2]
    assert data["metadata"]["failed_object_ids"] == []


def test_a_crawl_without_a_single_object_keeps_the_previous_file(met):
    ingester, replies, raw = met
    replies["1"] = replies["2"] = [httpx.Response(503)]
    with pytest.raises(RuntimeError, match="2 requests failed"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"


def test_a_failed_department_list_still_stops_the_crawl(met):
    ingester, replies, raw = met
    replies["objects"] = [httpx.Response(503)]
    with pytest.raises(Exception, match="503"):
        ingester.fetch()
    assert raw.read_bytes() == b"previous"
