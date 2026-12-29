"""An unavailable wiki must not overwrite previously selected summaries."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import unquote

import httpx
import pytest

from scripts import enrich_wiki_select as wiki

RealClient = httpx.Client  # The fixtures replace httpx.Client, which the script opens.
INFO = {"query": {"pages": {"1": {"length": 3200}}}}


@pytest.fixture
def selection(tmp_path, monkeypatch):
    claims = {"claims": {"id": {"sitelinks": {"en": "Field notes"}}}}
    (tmp_path / "enrichment_claims.json").write_text(json.dumps(claims), encoding="utf-8")
    target = tmp_path / "enrichment_wiki.json"
    target.write_text("original", encoding="utf-8")
    responses = []

    def respond(request):
        # The last reply stays: a wiki that is down is down for the next attempt too.
        item = responses.pop(0) if len(responses) > 1 else responses[0]
        if isinstance(item, Exception):
            raise item
        status, data, *headers = item
        return httpx.Response(status, json=data, headers=dict(*headers))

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


@pytest.fixture
def wave(selection, monkeypatch):
    """Three sites. `faults` holds what a page answers before it answers properly."""
    target, _, _ = selection
    job = SimpleNamespace(target=target, faults={}, asked=[])
    job.links = {f"site{n}": {"en": f"Page {n}"} for n in (1, 2, 3)}

    def respond(request):
        title = request.url.params.get("titles")
        info = title is not None
        title = title or unquote(request.url.path.rsplit("/", 1)[1]).replace("_", " ")
        job.asked.append(title)
        if job.faults.get(title):
            fault = job.faults[title].pop(0)
            if isinstance(fault, Exception):
                raise fault
            return fault
        return httpx.Response(200, json=INFO if info else {"extract": f"About {title}."})

    def start():
        claims = {"claims": {site: {"sitelinks": links} for site, links in job.links.items()}}
        target.with_name("enrichment_claims.json").write_text(json.dumps(claims), encoding="utf-8")
        client = RealClient(transport=httpx.MockTransport(respond))
        monkeypatch.setattr(wiki.httpx, "Client", Mock(return_value=client))
        job.asked.clear()
        wiki.main()
        return json.loads(target.read_text(encoding="utf-8"))["articles"]

    job.start = start
    return job


@pytest.mark.parametrize(
    "fault", [httpx.Response(429), httpx.Response(503), httpx.ReadTimeout("timeout")]
)
def test_one_short_fault_costs_neither_the_run_nor_the_site(wave, fault):
    wave.faults["Page 3"] = [fault]
    assert set(wave.start()) == {"site1", "site2", "site3"}


def test_a_throttled_request_waits_as_long_as_wikipedia_asks(wave):
    wave.faults["Page 2"] = [httpx.Response(429, headers={"Retry-After": "77"})]
    wave.start()
    assert 77 in [call.args[0] for call in wiki.time.sleep.call_args_list]


def test_a_page_that_does_not_exist_is_not_asked_again(wave):
    wave.faults["Page 1"] = [httpx.Response(404)]
    with pytest.raises(httpx.HTTPStatusError):
        wave.start()
    assert wave.asked == ["Page 1"]


def test_a_stopped_run_keeps_its_selection_and_the_next_start_goes_on(wave):
    wave.faults["Page 3"] = [httpx.Response(429)] * 20
    with pytest.raises(httpx.HTTPStatusError):
        wave.start()
    # The result file holds only complete selections: the import reads it without asking.
    assert wave.target.read_text(encoding="utf-8") == "original"
    wave.faults.clear()
    assert set(wave.start()) == {"site1", "site2", "site3"}
    assert set(wave.asked) == {"Page 3"}
    # A finished run starts the next one from zero.
    wave.start()
    assert set(wave.asked) == {"Page 1", "Page 2", "Page 3"}


def test_a_site_with_another_article_is_asked_again_after_a_stop(wave):
    wave.faults["Page 3"] = [httpx.Response(503)] * 20
    with pytest.raises(httpx.HTTPStatusError):
        wave.start()
    wave.faults.clear()
    wave.links["site1"] = {"en": "Page 9"}
    assert wave.start()["site1"]["title"] == "Page 9"
    assert set(wave.asked) == {"Page 9", "Page 3"}
