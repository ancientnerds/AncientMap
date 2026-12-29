# SPDX-License-Identifier: AGPL-3.0-only
"""A find that meets a Wikidata outage stays due and is enriched by the next run."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from pipeline import database
from pipeline.lyra import site_identifier, site_researcher
from tests.postgres.test_api_jobs import site_db as site_db
from tests.postgres.test_site_identifier_keys import names_db as names_db
from tests.postgres.test_site_identifier_keys import trigram_db as trigram_db

pytestmark = pytest.mark.integration

ITEM = {"labels": {"en": {"value": "Kizil"}}, "sitelinks": {"enwiki": {"title": "Kizil"}}}
REPLIES = {
    "wbsearchentities": {"search": [{"id": "Q1", "label": "Kizil", "description": "caves"}]},
    "sitelinks": {"entities": {"Q1": ITEM}},
    "claims|sitelinks|labels|aliases": {"entities": {"Q1": ITEM}},
}
# Only these values: a failing assertion must never print a developer's configuration.
SETTINGS = SimpleNamespace(
    llm_backend="minimax",
    minimax_api_key="test",
    max_identifications_per_cycle=1,
    max_research_names=1,
    geonames_username="",
    model_identify="test",
    model_identify_escalation="test",
    max_tokens=1,
    pg_trgm_threshold=0.35,
)


@pytest.fixture
def find(pg_engine, trigram_db, monkeypatch):
    models = (
        database.UserContribution,
        database.NewsChannel,
        database.NewsVideo,
        database.NewsItem,
    )
    database.Base.metadata.create_all(pg_engine, tables=[m.__table__ for m in models])
    trigram_db.execute(
        text("CREATE TABLE radar_location_holds (contribution_id uuid, resolved_at timestamptz)")
    )
    trigram_db.add(
        database.UserContribution(
            name="Kizil",
            source="lyra",
            status="pending",
            enrichment_status="pending",
            enrichment_data={"news_item_ids": [1]},
        )
    )
    trigram_db.commit()

    @contextmanager
    def session():
        with Session(pg_engine) as opened:
            yield opened
            opened.commit()

    answer = {"is_site": True, "site_name": "Kizil", "confidence": "high", "reasoning": ""}
    reply = SimpleNamespace(content=[SimpleNamespace(text=json.dumps(answer))])
    monkeypatch.setattr(site_identifier, "get_session", session)
    monkeypatch.setattr(site_identifier, "_promote_ready", lambda settings: None)
    monkeypatch.setattr(site_identifier, "_get_settings", lambda: SETTINGS)
    monkeypatch.setattr(site_identifier, "call_api", lambda **kwargs: reply)
    monkeypatch.setattr(site_researcher, "_pre_research", lambda *a: None)
    # One Wikidata candidate and nothing else: the real choice asks a model.
    monkeypatch.setattr(
        site_researcher,
        "_select_best_candidate",
        lambda name, settings, facts, pre, found: {**found["wikidata"][0], "source": "wikidata"},
    )

    def row():
        with pg_engine.connect() as conn:
            return conn.execute(
                text(
                    "SELECT enrichment_status, last_facts_hash IS NULL, wikidata_id, "
                    "enrichment_data ? 'identity_conflict' FROM user_contributions"
                )
            ).one()

    return row


@pytest.mark.parametrize("part", REPLIES)
def test_a_find_is_picked_up_again_after_a_wikidata_outage(find, monkeypatch, part):
    down = {part}

    def request(self, method, url, params=None, **kwargs):
        if "query.wikidata.org" in url:
            return httpx.Response(503, text="query timeout")
        if "wikidata.org/w/api.php" not in url:
            return httpx.Response(200, json=[] if params else {})
        asked = params.get("props") or params["action"]
        if asked in down:
            return httpx.Response(503, text="upstream down")
        return httpx.Response(200, json=REPLIES[asked])

    monkeypatch.setattr(httpx.Client, "request", request)
    processed = site_identifier.identify_and_enrich_sites(SETTINGS)
    assert (processed, *find()) == (0, "failed", True, None, False)
    down.clear()
    processed = site_identifier.identify_and_enrich_sites(SETTINGS)
    assert (processed, *find()) == (1, "enriched", False, "Q1", False)
