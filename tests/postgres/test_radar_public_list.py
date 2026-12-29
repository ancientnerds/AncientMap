# SPDX-License-Identifier: AGPL-3.0-only
"""The chat and /api/v1/radar publish the same Radar finds, on private PostgreSQL with migration 0032."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.routes import public_v1
from api.services import lyra_tools
from api.services.radar_public_list import count_finds, list_finds
from tests.postgres.test_api_jobs import site_db as site_db
from tests.postgres.test_radar_paging import client as radar_client  # noqa: F401 - the schema

pytestmark = pytest.mark.integration


@pytest.fixture
def v1(pg_engine, radar_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(public_v1, "cache_get", lambda key: None)
    monkeypatch.setattr(public_v1, "cache_set", lambda key, value, ttl: True)
    monkeypatch.setattr(lyra_tools, "get_session", lambda: Session(pg_engine))
    app = public_v1.create_public_api()

    def db():
        with Session(pg_engine) as session:
            yield session

    app.dependency_overrides[public_v1.get_db] = db
    app.dependency_overrides[public_v1.rate_limit_dependency] = lambda: None
    return TestClient(app)


def _find(db, name, status, mentions, site=None):
    find = uuid.uuid4()
    db.execute(
        text("""
            INSERT INTO user_contributions
                (id, name, source, status, enrichment_status, mention_count, score, lat, lon,
                 country, promoted_site_id)
            VALUES (:id, :name, 'lyra', 'pending', :status, :mentions, 1, 41.9, 12.5, 'Italy', :site)
        """),
        {"id": find, "name": name, "status": status, "mentions": mentions, "site": site},
    )
    return find


def _published_site(db, name, lat, lon):
    site = uuid.uuid4()
    db.execute(
        text("""
            INSERT INTO unified_sites (id, source_id, source_record_id, name, name_normalized,
                                       lat, lon, geom, country)
            VALUES (:id, 'lyra', :record, :name, lower(:name), :lat, :lon,
                    ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 'Italy')
        """),
        {"id": site, "record": str(site), "name": name, "lat": lat, "lon": lon},
    )
    return site


def test_only_the_reading_transaction_skips_plan_compilation(v1, pg_engine):
    filters = {"query": None, "country": None, "status": None}
    with Session(pg_engine) as db:
        assert db.scalar(text("SHOW jit")) == "on"
        assert count_finds(db, **filters) == 0
        assert db.scalar(text("SHOW jit")) == "off"
        db.rollback()
        assert db.scalar(text("SHOW jit")) == "on"
        list_finds(db, **filters, limit=1)
        assert db.scalar(text("SHOW jit")) == "off"


def _chat(**args):
    return json.loads(lyra_tools.search_radar.invoke(args))


def test_the_chat_shows_what_the_public_api_shows(v1, site_db):
    _find(site_db, "Pending find", "pending", 9)
    held = _find(site_db, "Held find", "enriched", 8)
    site_db.execute(text("INSERT INTO radar_location_holds VALUES (:id)"), {"id": held})
    _find(site_db, "Contributed name", "promoted", 7, _published_site(site_db, "Gate", 43.1, 12.4))
    _find(
        site_db,
        "Withdrawn find",
        "promoted",
        6,
        withdrawn := _published_site(site_db, "Arch", 42, 12),
    )
    site_db.execute(
        text("UPDATE radar_publications SET withdrawn_at=now() WHERE site_id=:id"),
        {"id": withdrawn},
    )
    _find(site_db, "Open find", "enriched", 5)
    site_db.commit()

    published = v1.get("/radar").json()["items"]
    assert [(i["name"], i["latitude"], i["longitude"]) for i in published] == [
        ("Held find", None, None),
        ("Gate", 43.1, 12.4),
        ("Open find", 41.9, 12.5),
    ]
    told = _chat()
    assert [(i["name"], i.get("lat"), i.get("lon")) for i in told] == [
        (i["name"], i["latitude"], i["longitude"]) for i in published
    ]
    assert "Contributed name" not in json.dumps(told)
    for filters in ({"query": "find"}, {"country": "ital"}, {"status": "enriched"}):
        params = {"q" if key == "query" else key: value for key, value in filters.items()}
        assert [i["name"] for i in _chat(**filters)] == [
            i["name"] for i in v1.get("/radar", params=params).json()["items"]
        ]
