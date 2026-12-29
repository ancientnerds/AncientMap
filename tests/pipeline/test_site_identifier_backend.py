"""Radar needs the credential for the selected LLM backend only."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from pipeline.database import UserContribution
from pipeline.lyra import site_identifier, site_researcher
from pipeline.lyra.config import LyraSettings


@pytest.mark.parametrize(
    ("backend", "anthropic", "minimax", "ready"),
    [
        ("minimax", "", "test", True),
        ("minimax", "test", "", False),
        ("anthropic", "", "test", False),
        ("anthropic", "test", "", True),
    ],
)
def test_radar_checks_the_selected_backend(monkeypatch, backend, anthropic, minimax, ready):
    settings = LyraSettings(
        llm_backend=backend, anthropic_api_key=anthropic, minimax_api_key=minimax
    )
    promote = Mock()
    session = MagicMock()
    query = session.return_value.__enter__.return_value.query.return_value
    query.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    monkeypatch.setattr(site_identifier, "_promote_ready", promote)
    monkeypatch.setattr(site_identifier, "get_session", session)

    assert site_identifier.identify_and_enrich_sites(settings) == 0
    assert promote.called is ready
    assert session.called is ready


def _reply(data):
    return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(data))])


@pytest.mark.parametrize(
    ("decision", "expected_status"),
    [
        ({"reasoning": "Uncertain"}, "failed"),
        ({"is_site": "false"}, "failed"),
        ({"is_site": 0}, "failed"),
        ({"is_site": False}, "not_a_site"),
    ],
)
def test_missing_or_malformed_site_decision_can_be_retried(monkeypatch, decision, expected_status):
    monkeypatch.setattr(site_identifier, "_aggregate_facts", lambda *a: ([], [], []))
    monkeypatch.setattr(site_identifier, "call_api", lambda **k: _reply(decision))
    contribution = UserContribution(
        name="Ur", status="pending", source="lyra", enrichment_data={"news_item_ids": [1]}
    )
    done = site_identifier._process_single(None, contribution, "", LyraSettings())
    assert contribution.enrichment_status == expected_status
    assert done is (expected_status == "not_a_site")


def test_missing_site_decision_cannot_override_the_initial_answer(monkeypatch):
    monkeypatch.setattr(site_identifier, "call_api", lambda **k: _reply({"confidence": "high"}))
    initial = {"is_site": True, "confidence": "low"}
    reviewed = site_identifier._escalate_to_review_model(
        LyraSettings(), "", json.dumps(initial), initial
    )
    assert reviewed is None


def test_a_string_cannot_authorize_an_alias_match(monkeypatch):
    monkeypatch.setattr(site_identifier, "call_api", lambda **k: _reply({"same_site": "false"}))
    assert not site_identifier._verify_alias_match(LyraSettings(), "Ur", "Uruk", "Ur", [])


def test_a_boolean_cannot_choose_the_first_candidate(monkeypatch):
    monkeypatch.setattr(site_identifier, "call_api", lambda **k: _reply({"chosen_index": True}))
    options = [{"name": "Ur", "source": "lyra", "similarity": 0.9}]
    assert (
        site_identifier._disambiguate_db_candidates(LyraSettings(), "Ur", options, [], []) is None
    )


@pytest.mark.parametrize(
    ("source", "chosen_id", "accepted"),
    [("wikidata", "Q1", True), ("wikipedia", "Q1", False), ("wikidata", "Q3", False)],
)
def test_synthesis_only_selects_a_displayed_source_and_id(monkeypatch, source, chosen_id, accepted):
    candidates = {
        "wikidata": [
            {"qid": "Q1", "label": "Ur", "source": "wikidata_sparql"},
            {"qid": "Q2", "label": "Uruk", "source": "wikidata_sparql"},
        ]
    }
    response = {"source": source, "id": chosen_id, "qid": "Q3", "label": "Invented"}
    monkeypatch.setattr(site_researcher, "call_api", lambda **k: _reply(response))
    result = site_researcher._select_best_candidate("Ur", LyraSettings(), [], None, candidates)
    if accepted:
        assert result["qid"] == "Q1"
        assert result["label"] == "Ur"
        assert result["source"] == "wikidata_sparql"
        assert result.get("confidence") is None
    else:
        assert result is None
