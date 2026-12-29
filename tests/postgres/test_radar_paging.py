# SPDX-License-Identifier: AGPL-3.0-only
"""The Radar list and its decisions on private PostgreSQL, with migration 0032 as deployed."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.routes import radar
from api.services.jwt_auth import FOUNDER_ROLE_ID, get_optional_user, require_founder
from pipeline import database
from tests.postgres.test_api_jobs import site_db as site_db

pytestmark = pytest.mark.integration
MIGRATION = Path(__file__).parents[2] / "migrations" / "0032_radar_publication.sql"


@pytest.fixture
def client(pg_engine, site_db, monkeypatch):
    database.Base.metadata.create_all(
        pg_engine,
        tables=[
            model.__table__
            for model in (
                database.UserContribution,
                database.UnifiedSiteName,
                database.SourceVersionPin,
                database.NewsChannel,
                database.NewsVideo,
                database.NewsItem,
            )
        ],
    )
    with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        # The proposal model has a PostGIS column. These are the columns this path uses.
        conn.exec_driver_sql("""
            CREATE TABLE site_proposals (
                id uuid PRIMARY KEY, contribution_id uuid, status text, aliases text[],
                external_site_id uuid, promoted_site_id uuid, merged_into_site_id uuid,
                reviewed_by text, reviewed_at timestamptz, updated_at timestamptz
            );
            CREATE TABLE site_proposal_evidence (
                id serial PRIMARY KEY, proposal_id uuid, source_table text, source_pk text
            )
        """)
        # Straight through the driver, the file has its own transaction and format() placeholders.
        with conn.connection.cursor() as cursor:
            cursor.execute(MIGRATION.read_text(encoding="utf-8"))
    monkeypatch.setattr(radar, "cache_get", lambda key: None)
    monkeypatch.setattr(radar, "cache_set", lambda key, value, ttl: True)
    monkeypatch.setattr(radar, "cache_delete_pattern", lambda pattern: 0)
    monkeypatch.setattr(radar._radar_limiter, "check", lambda ip: True)
    founder = SimpleNamespace(username="tester", roles=[FOUNDER_ROLE_ID])
    app = FastAPI()
    app.include_router(radar.router)

    def db():
        with Session(pg_engine) as session:
            yield session

    app.dependency_overrides[database.get_db] = db
    app.dependency_overrides[require_founder] = lambda: founder
    app.dependency_overrides[get_optional_user] = lambda: founder
    with TestClient(app) as test_client:
        yield test_client


def _candidates(db, *names):
    """Pending Lyra finds without coordinates, best score first."""
    for i, name in enumerate(names):
        db.execute(
            text("""
                INSERT INTO user_contributions
                    (id, name, source, status, enrichment_status, mention_count, score, enrichment_data)
                VALUES (gen_random_uuid(), :name, 'lyra', 'pending', 'enriched', :mentions, 0,
                        '{"news_item_ids": [1]}')
            """),
            {"name": name, "mentions": 9 - i},
        )
    db.commit()


def test_deciding_the_last_card_of_the_last_page_keeps_the_total(client, site_db):
    _candidates(site_db, "Gate", "Tower", "Arch")
    last = client.get("/list?page=2&page_size=2").json()
    assert (last["total_count"], [item["display_name"] for item in last["items"]]) == (3, ["Arch"])
    [arch] = last["items"]
    decided = client.post(
        f"/{arch['id']}/dismiss", params={"review_version": arch["review_version"]}
    )
    assert decided.status_code == 200
    reloaded = client.get("/list?page=2&page_size=2").json()
    assert reloaded["items"] == []
    assert reloaded["total_count"] == 2
    assert reloaded["has_more"] is False
    # The total belongs to the filters of the request, also on an empty page.
    assert client.get("/list?page=2&min_mentions=9").json()["total_count"] == 1
    assert client.get("/list?page=2&min_mentions=10").json()["total_count"] == 0


def test_a_card_without_coordinates_offers_no_source_review(client, site_db):
    _candidates(site_db, "Gate")
    [card] = client.get("/list").json()["items"]
    source = {
        "kind": "register",
        "url": "https://example.org/entry",
        "locator": "entry 5",
        "origin_id": "register-5",
    }
    review = client.post(
        f"/{card['id']}/sources",
        params={"review_version": card["review_version"]},
        json={"confirmed": True, "sources": [source]},
    )
    assert review.status_code == 409
    assert "coordinate" in review.json()["detail"]
    assert client.get(f"/item/{card['id']}").json()["source_review_eligible"] is False
    assert card["source_review_eligible"] is False
