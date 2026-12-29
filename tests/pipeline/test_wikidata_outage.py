# SPDX-License-Identifier: AGPL-3.0-only
"""Wikidata that does not answer says nothing about a place. No request leaves this process."""

from types import SimpleNamespace

import httpx
import pytest

from pipeline.database import UserContribution
from pipeline.lyra import site_identifier, site_researcher
from pipeline.lyra.prospector import resolve, wiki


def _claim(value):
    return [{"mainsnak": {"datavalue": {"value": value}}}]


#: A monument whose inception is its designation, so its P31 label decides about the date.
MONUMENT = {
    "labels": {"en": {"value": "Ur"}},
    "sitelinks": {"enwiki": {"title": "Ur"}},
    "claims": {
        "P31": _claim({"id": "Q9"}),
        "P571": _claim({"time": "+1906-00-00T00:00:00Z"}),
        "P625": _claim({"latitude": 31.0, "longitude": 46.1, "precision": 0.001}),
    },
}
REPLIES = {
    "wbsearchentities": {"search": [{"id": "Q1", "label": "Ur", "description": "city"}]},
    "sitelinks": {"entities": {"Q1": {"sitelinks": {"enwiki": {"title": "Ur"}}}}},
    "claims|sitelinks|labels|aliases": {"entities": {"Q1": MONUMENT}},
    "labels": {"entities": {"Q9": {"labels": {"en": {"value": "national monument"}}}}},
}
OUTAGES = {
    "unavailable": httpx.Response(503, text="upstream down"),
    "throttled": httpx.Response(429, text="slow down"),
    "lagging": httpx.Response(200, json={"error": {"code": "maxlag", "info": "9 seconds lagged"}}),
    "unreadable": httpx.Response(200, text="<html>maintenance</html>"),
}


@pytest.fixture
def network(monkeypatch):
    """Answers Wikidata by request part. `replies[part]` can be replaced by an outage."""
    replies = {part: httpx.Response(200, json=body) for part, body in REPLIES.items()}

    def request(self, method, url, params=None, **kwargs):
        if "wikidata.org/w/api.php" in url:
            return replies[params.get("props") or params["action"]]
        if "query.wikidata.org" in url:
            return replies.get("sparql", httpx.Response(503, text="query timeout"))
        return httpx.Response(200, json=[] if params else {})

    monkeypatch.setattr(httpx.Client, "request", request)
    monkeypatch.setattr(resolve, "resolve_titles", lambda titles: {})
    monkeypatch.setattr(resolve, "_get_settings", lambda: SimpleNamespace(model_identify="test"))
    monkeypatch.setattr(resolve, "lookup_country", lambda *a: "Iraq")
    monkeypatch.setattr(site_researcher, "_pre_research", lambda *a: None)
    return replies


outage = pytest.mark.parametrize("outage", OUTAGES.values(), ids=OUTAGES)


def _matched():
    found = UserContribution(
        name="Ur", source="lyra", status="pending", enrichment_data={"news_item_ids": [1]}
    )
    site_identifier._handle_wikidata_match(
        None, found, {}, [{"qid": "Q1", "label": "Ur"}], SimpleNamespace(model_identify="test")
    )
    return found


@outage
@pytest.mark.parametrize("part", ["sitelinks", "claims|sitelinks|labels|aliases", "labels"])
def test_an_outage_is_no_identity_conflict(network, part, outage):
    network[part] = outage
    with pytest.raises(RuntimeError, match="Wikidata"):
        _matched()


def test_an_answer_about_the_item_is_kept_apart_from_an_outage(network):
    """Passed before too: an item Wikidata does not have stays a question for the review."""
    assert _matched().wikidata_id == "Q1"
    for missing in (
        {"entities": {"Q1": {"id": "Q1", "missing": ""}}},
        {"error": {"code": "no-such-entity", "info": "Could not find an entity"}},
    ):
        network["claims|sitelinks|labels|aliases"] = httpx.Response(200, json=missing)
        assert _matched().enrichment_data["identity_conflict"] is True


SETTINGS = SimpleNamespace(max_research_names=5, geonames_username="", model_identify="test")


@outage
def test_a_failed_search_is_not_a_place_without_a_match(network, outage):
    network["wbsearchentities"] = outage
    with pytest.raises(RuntimeError, match="Wikidata"):
        site_researcher.research_site("Ur", SETTINGS, [], [])


def test_the_extra_sparql_search_may_fail(network):
    """Passed before too: it runs only after the search answered, and it often times out."""
    network["wbsearchentities"] = httpx.Response(200, json={"search": []})
    result = site_researcher.research_site("Ur", SETTINGS, [], [])
    assert result.all_candidates["wikidata"] == []


@outage
@pytest.mark.parametrize(
    "part", ["wbsearchentities", "sitelinks", "claims|sitelinks|labels|aliases", "labels"]
)
def test_the_prospector_counts_every_outage_as_one(network, part, outage):
    """An unread label turned the 1906 designation into the period, and the place was dropped."""
    network[part] = outage
    budget = resolve.ResolverBudget(0)
    found = resolve.resolve_names(["Ur"], cited_titles=[], budget=budget)["Ur"]
    assert (found.verdict, found.infra_failed, budget.failures) == ("unresolved", True, 1)
    assert "Wikidata" in found.note


def test_the_prospector_resolves_a_place_wikidata_describes(network):
    """Passed before too."""
    budget = resolve.ResolverBudget(0)
    found = resolve.resolve_names(["Ur"], cited_titles=[], budget=budget)["Ur"]
    assert (found.verdict, found.scope, found.period_start) == ("resolved", "in_scope", None)
    assert budget.failures == 0


def test_a_title_resolution_keeps_its_own_error(monkeypatch):
    """Passed before too: Wikipedia's batch call stops the run by itself."""
    monkeypatch.setattr(httpx.Client, "request", lambda *a, **k: OUTAGES["lagging"])
    with pytest.raises(RuntimeError, match="Wikipedia"):
        wiki.resolve_titles(["Ur"])
