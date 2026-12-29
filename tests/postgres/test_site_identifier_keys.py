# SPDX-License-Identifier: AGPL-3.0-only
"""Lyra's name searches against real unaccent and pg_trgm on private PostgreSQL 16.

The cluster has no PostGIS: the point constructors come from site_db, the other
geography functions below are stand-ins. The names and their keys are what is tested.
"""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from pipeline import database
from pipeline.lyra import site_identifier
from pipeline.lyra.site_key import site_key_sql
from pipeline.lyra.site_researcher import ResearchResult
from tests.postgres.test_api_jobs import _insert_site
from tests.postgres.test_api_jobs import site_db as site_db

pytestmark = pytest.mark.integration


@pytest.fixture
def names_db(pg_engine, site_db):
    database.UnifiedSiteName.__table__.create(pg_engine)
    site_db.execute(
        text("""
        CREATE EXTENSION unaccent;
        CREATE FUNCTION st_asewkb(double precision[]) RETURNS bytea LANGUAGE SQL STRICT
            AS 'SELECT NULL::bytea';
        """)
    )
    site_db.commit()
    return site_db


@pytest.fixture
def trigram_db(names_db):
    names_db.execute(text("CREATE EXTENSION pg_trgm"))
    names_db.commit()
    return names_db


def _site(db, name, *aliases, key=True):
    """A site and its aliases, each with the key the database keeps for it."""
    sid = _insert_site(db, name)
    own = site_key_sql("name") if key else "NULL"
    db.execute(text(f"UPDATE unified_sites SET name_normalized={own} WHERE id=:id"), {"id": sid})
    for alias in (name, *aliases):
        db.execute(
            text(f"""
                INSERT INTO unified_site_names (site_id, name, name_normalized, name_type)
                VALUES (:id, :name, {site_key_sql(":name")}, 'label')
            """),
            {"id": sid, "name": alias},
        )
    db.commit()
    return str(sid)


@pytest.mark.parametrize(
    "name", ["Kızıl", "Ayşepınar", "Işıkkale", "Bølareinen", "Kemune (Zahiku)"]
)
def test_a_site_is_found_under_its_own_name(trigram_db, name):
    sid = _site(trigram_db, name)
    found = site_identifier._fetch_db_candidates(trigram_db, name)
    assert [c["site_id"] for c in found] == [sid]
    assert (found[0]["similarity"], found[0]["name_similarity"]) == (1.0, 1.0)


def test_a_missing_key_is_compared_as_the_database_would_write_it(trigram_db):
    sid = _site(trigram_db, "Ayşepınar", key=False)
    found = site_identifier._fetch_db_candidates(trigram_db, "Aysepinar")
    assert [(c["site_id"], c["name_similarity"]) for c in found] == [(sid, 1.0)]


def test_an_added_remark_in_brackets_does_not_hide_the_site(trigram_db):
    """Passed before too: the key keeps a remark, the search must go on without it."""
    sid = _site(trigram_db, "Ake")
    for name in ("Ake (Yucatan Peninsula)", "Ake [Mexico]"):
        found = site_identifier._fetch_db_candidates(trigram_db, name)
        assert [(c["site_id"], c["similarity"]) for c in found] == [(sid, 1.0)]


@pytest.mark.parametrize("name", ["Kızıl", "Ake (Yucatan Peninsula)", "Kemune (Zahiku)"])
def test_a_nearby_site_of_the_same_name_blocks_a_second_publication(trigram_db, name):
    trigram_db.execute(
        text("""
        CREATE DOMAIN geography AS double precision[];
        CREATE FUNCTION st_dwithin(double precision[], double precision[], double precision)
            RETURNS boolean LANGUAGE SQL AS
            'SELECT abs($1[1]-$2[1]) < 0.1 AND abs($1[2]-$2[2]) < 0.1';
        """)
    )
    sid = _site(trigram_db, "Ake" if name.startswith("Ake") else name)
    trigram_db.execute(text("UPDATE unified_sites SET lat=37, lon=30, geom=NULL"))
    trigram_db.commit()
    found = site_identifier._check_spatial_an_match(trigram_db, 37.01, 30.01, name)
    assert found is not None and str(found.id) == sid
    assert site_identifier._check_spatial_an_match(trigram_db, 38, 30, name) is None
    assert site_identifier._check_spatial_an_match(trigram_db, 37, 30, "Stonehenge") is None


def test_a_failed_search_leaves_the_find_for_the_next_cycle(
    pg_engine, names_db, monkeypatch, caplog
):
    """Without pg_trgm PostgreSQL refuses the query. No search result is not 'no such site'."""
    tables = (
        database.UserContribution,
        database.NewsChannel,
        database.NewsVideo,
        database.NewsItem,
    )
    database.Base.metadata.create_all(pg_engine, tables=[t.__table__ for t in tables])
    names_db.execute(
        text("CREATE TABLE radar_location_holds (contribution_id uuid, resolved_at timestamptz)")
    )
    names_db.add(
        database.UserContribution(
            name="Kizil",
            source="lyra",
            status="pending",
            enrichment_status="pending",
            enrichment_data={"news_item_ids": [1]},
        )
    )
    names_db.commit()

    @contextmanager
    def session():
        with Session(pg_engine) as opened:
            yield opened
            opened.commit()

    answer = {"is_site": True, "site_name": "Kizil", "confidence": "high", "reasoning": ""}
    reply = SimpleNamespace(content=[SimpleNamespace(text=json.dumps(answer))])
    research = Mock(return_value=ResearchResult())
    monkeypatch.setattr(site_identifier, "get_session", session)
    monkeypatch.setattr(site_identifier, "_promote_ready", lambda settings: None)
    monkeypatch.setattr(site_identifier, "call_api", lambda **kwargs: reply)
    monkeypatch.setattr(site_identifier, "research_site", research)
    # Only these values: a failing assertion must never print a developer's configuration.
    settings = SimpleNamespace(
        llm_backend="minimax",
        minimax_api_key="test",
        max_identifications_per_cycle=1,
        model_identify="test",
        model_identify_escalation="test",
        max_tokens=1,
        pg_trgm_threshold=0.35,
    )
    processed = site_identifier.identify_and_enrich_sites(settings)
    assert not research.called
    assert "pg_trgm.word_similarity_threshold" in caplog.text or "word_similarity(" in caplog.text
    row = names_db.execute(
        text("SELECT enrichment_status, last_facts_hash, corrected_name FROM user_contributions")
    ).one()
    assert (processed, *row) == (0, "failed", None, None)
