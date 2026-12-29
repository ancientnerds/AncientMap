"""A broken provider response must not become negative evidence about a place."""

from types import SimpleNamespace

import pytest

from pipeline.database import UserContribution
from pipeline.lyra import site_identifier, wikidata_api
from pipeline.lyra.prospector import resolve, wiki


@pytest.mark.parametrize(
    "reply",
    [
        {"error": {"code": "maxlag"}},
        {"query": {}},
        {"query": {"pages": [{"title": "Ur"}]}},
    ],
)
def test_incomplete_title_batch_is_not_a_set_of_missing_articles(monkeypatch, reply):
    monkeypatch.setattr(
        wiki, "fetch_with_retry", lambda *a, **k: SimpleNamespace(json=lambda: reply)
    )
    with pytest.raises(RuntimeError, match="Wikipedia"):
        wiki.resolve_titles(["Ur", "Uruk"])


def _entity_response(monkeypatch, entities):
    monkeypatch.setattr(
        wikidata_api,
        "fetch_with_retry",
        lambda *a, **k: SimpleNamespace(json=lambda: {"entities": entities}),
    )


@pytest.mark.parametrize("entities", [{}, {"Q1": {"missing": ""}}])
def test_unreturned_entity_counts_as_infrastructure_failure(monkeypatch, entities):
    _entity_response(monkeypatch, entities)
    res = resolve.Resolution("Ur", qid="Q1", canonical_title="Ur")
    resolve._confirm_and_enrich(res)
    assert res.infra_failed
    assert res.verdict == "unresolved"


@pytest.mark.parametrize("cited", [False, True])
def test_citation_and_direct_title_apply_the_same_globe_filter(monkeypatch, cited):
    monkeypatch.setattr(resolve, "_get_settings", lambda: None)
    title = wiki.TitleResolution("Ur", "Ur", "Q1", 1, 2, False, False, globe="moon")
    monkeypatch.setattr(resolve, "resolve_titles", lambda titles: {"Ur": title})
    monkeypatch.setattr(resolve, "_enrich_from_wikidata", lambda qid: {})
    result = resolve.resolve_names(
        ["Ur"], cited_titles=["Ur"] if cited else [], budget=resolve.ResolverBudget(0)
    )["Ur"]
    assert result.verdict == "off_earth"
    assert result.path == ("citation" if cited else "title")
    assert not result.infra_failed


@pytest.mark.parametrize("globe", ["Q2", "Q405"])
def test_wikidata_coordinates_are_for_earth_only(monkeypatch, globe):
    point = {"latitude": 51, "longitude": 4, "globe": f"http://www.wikidata.org/entity/{globe}"}
    entity = {"claims": {"P625": [{"mainsnak": {"datavalue": {"value": point}}}]}}
    _entity_response(monkeypatch, {"Q1": entity})
    res = resolve.Resolution("Ur", qid="Q1", canonical_title="Ur")
    monkeypatch.setattr(resolve, "_fetch_wikipedia_summary", lambda title: {})
    monkeypatch.setattr(resolve, "lookup_country", lambda *a: None)
    resolve._confirm_and_enrich(res)
    if globe == "Q2":
        assert res.verdict == "resolved"
        assert res.has_point
    else:
        assert res.verdict == "off_earth"
        assert not res.has_point


def test_radar_holds_a_wikidata_match_with_non_earth_coordinates(monkeypatch):
    point = {"latitude": 51, "longitude": 4, "globe": "http://www.wikidata.org/entity/Q405"}
    entity = {"claims": {"P625": [{"mainsnak": {"datavalue": {"value": point}}}]}}
    _entity_response(monkeypatch, {"Q1": entity})
    monkeypatch.setattr(site_identifier, "_check_enwiki_sitelinks", lambda ids: {"Q1": True})
    contribution = UserContribution(name="Ur", source="lyra", status="pending")
    site_identifier._handle_wikidata_match(
        None, contribution, {}, [{"qid": "Q1", "label": "Ur"}], SimpleNamespace(model_identify=None)
    )
    assert contribution.lat is contribution.lon is contribution.wikidata_id is None
    assert contribution.enrichment_data["identity_conflict"]
