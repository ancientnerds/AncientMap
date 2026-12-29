"""An unavailable wiki must not overwrite previously selected summaries."""

import json
from unittest.mock import Mock

import httpx
import pytest

from scripts import enrich_wiki_select as wiki

INFO = {"query": {"pages": {"1": {"length": 3200}}}}


@pytest.fixture
def selection(tmp_path, monkeypatch):
    claims = {"claims": {"id": {"sitelinks": {"en": "Field notes"}}}}
    (tmp_path / "enrichment_claims.json").write_text(json.dumps(claims), encoding="utf-8")
    target = tmp_path / "enrichment_wiki.json"
    target.write_text("original", encoding="utf-8")
    responses = []

    def respond(request):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        status, data = item
        return httpx.Response(status, json=data)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(wiki, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(wiki.httpx, "Client", Mock(return_value=client))
    monkeypatch.setattr(wiki.time, "sleep", Mock())
    yield target, responses, client
    client.close()


@pytest.mark.parametrize(
    "reply",
    [
        [(503, {})],
        [(200, {"error": {"code": "maxlag"}})],
        [(200, {"query": {"pages": {}}})],
        [(200, {"query": {"pages": {"1": {}}}})],
        [(200, {"query": {"pages": {"1": {"length": -1}}}})],
        [httpx.ReadTimeout("timeout")],
        [(200, INFO), (429, {})],
        [(200, INFO), (200, {"error": "failed"})],
        [(200, INFO), (200, {})],
        [(200, INFO), httpx.ReadTimeout("timeout")],
    ],
)
def test_incomplete_remote_data_preserves_existing_output(selection, reply):
    target, responses, client = selection
    responses.extend(reply)
    with pytest.raises((ValueError, httpx.HTTPError)):
        wiki.main()
    assert target.read_text(encoding="utf-8") == "original"
    assert client.is_closed


def test_missing_claims_section_does_not_replace_output(selection):
    target, _, _ = selection
    target.with_name("enrichment_claims.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="claims"):
        wiki.main()
    assert target.read_text(encoding="utf-8") == "original"


@pytest.mark.parametrize("links", [[], {"en": None}, {"en": 12}])
def test_malformed_sitelinks_prevent_a_partial_selection(selection, links):
    target, _, _ = selection
    data = {"claims": {"id": {"sitelinks": links}}}
    target.with_name("enrichment_claims.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="sitelinks"):
        wiki.main()
    assert target.read_text(encoding="utf-8") == "original"


@pytest.mark.parametrize(
    "reply",
    [
        [(200, {"query": {"pages": {"-1": {"missing": ""}}}})],
        [(200, INFO), (200, {"type": "disambiguation"})],
        [(200, INFO), (200, {"extract": ""})],
    ],
)
def test_explicit_missing_or_unusable_page_is_not_a_transport_failure(selection, reply):
    target, responses, _ = selection
    responses.extend(reply)
    wiki.main()
    assert json.loads(target.read_text(encoding="utf-8"))["articles"] == {}


def test_real_summary_writes_the_existing_output_format(selection):
    target, responses, client = selection
    responses.extend([(200, INFO), (200, {"extract": "Field notes."})])
    wiki.main()
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["articles"]["id"]["extract"] == "Field notes."
    assert data["stats"] == {
        "articles_selected": 1,
        "total_with_sitelinks": 1,
        "by_language": {"en": 1},
    }
    assert client.is_closed
