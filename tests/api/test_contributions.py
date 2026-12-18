# SPDX-License-Identifier: AGPL-3.0-only
"""Contribution boundary tests. No application startup, database, Redis or network."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.cardgame import routes as cards
from api.cardgame.models import CardPlayerStats
from api.routes import contributions as route
from api.routes import radar
from api.services.jwt_auth import FOUNDER_ROLE_ID
from pipeline import database

SITE = {
    "name": "Test settlement",
    "lat": 0.0,
    "lon": -12.345,
    "turnstile_token": "verified",
    "submission_id": str(uuid4()),
}


@pytest.fixture
def api(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(route.router)
    db = MagicMock()
    app.dependency_overrides[route.get_db] = lambda: db
    app.dependency_overrides[route.get_optional_user] = lambda: None
    monkeypatch.setattr(route, "CONTRIBUTIONS_FILE", tmp_path / "legacy.json")
    monkeypatch.setattr(route, "verify_turnstile", AsyncMock(return_value=True))
    monkeypatch.setattr(route, "cache_delete_pattern", MagicMock())
    monkeypatch.setattr(route._rate_limiter, "check", lambda ip: True)
    with TestClient(app) as client:
        yield client, db


@pytest.mark.parametrize(
    "coords",
    [
        {},
        {"lat": 0},
        {"lon": 0},
        {"lat": None, "lon": 1},
        {"lat": 0, "lon": None},
        {"lat": 91, "lon": 1},
        {"lat": 0, "lon": -181},
    ],
)
def test_missing_or_invalid_coordinates_are_422_before_verification_or_write(api, coords):
    client, db = api
    body = {key: value for key, value in SITE.items() if key not in ("lat", "lon")}
    response = client.post("/", json={**body, **coords})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] in ("lat", "lon")
    route.verify_turnstile.assert_not_awaited()
    db.execute.assert_not_called()


def test_empty_name_after_trimming_is_rejected(api):
    client, db = api
    assert client.post("/", json={**SITE, "name": "  "}).status_code == 422
    db.execute.assert_not_called()


def test_submission_requires_verification_every_time(api):
    client, db = api
    route.verify_turnstile.return_value = False
    assert client.post("/", json=SITE).status_code == 400
    db.execute.assert_not_called()


def test_legacy_client_can_submit_without_an_id(api):
    client, db = api
    body = dict(SITE)
    del body["submission_id"]
    response = client.post("/", json=body)
    assert response.status_code == 200
    assert response.json()["id"]
    db.commit.assert_called_once()


def test_submissions_enter_founder_review_and_never_the_legacy_auto_import(api):
    client, db = api
    response = client.post("/", json=SITE)
    assert response.status_code == 200
    sql, params = db.execute.call_args.args
    assert "INSERT INTO user_contributions" in str(sql)
    assert "'user'" in str(sql) and "'enriched'" in str(sql) and "'pending'" in str(sql)
    assert params["lat"] == 0 and params["lon"] == SITE["lon"]
    assert SITE["turnstile_token"] not in str(params)
    assert not route.CONTRIBUTIONS_FILE.exists()
    assert response.json()["submission_id"] == SITE["submission_id"]
    assert "review" in response.json()["message"]
    assert "public Radar" not in response.json()["message"]
    route.cache_delete_pattern.assert_called_once_with("radar:*")


def test_verified_retry_is_acknowledged_once_and_mismatched_edits_are_rejected(api):
    client, db = api
    # First insert succeeds. Two later attempts conflict on the same primary key.
    # The first replay matches the stored submission, the second has been edited.
    db.execute.return_value.scalar.side_effect = [True, None, True, None, None]
    original = client.post("/", json=SITE)
    retry = client.post("/", json={**SITE, "turnstile_token": "fresh"})
    assert original.status_code == retry.status_code == 200
    assert retry.json()["id"] == original.json()["id"]
    changed = client.post("/", json={**SITE, "name": "Changed"})
    assert changed.status_code == 409
    inserts = [c.args for c in db.execute.call_args_list if "INSERT" in str(c.args[0])]
    assert len(inserts) == 3
    assert all("ON CONFLICT (id) DO NOTHING" in str(sql) for sql, _ in inserts)
    assert len({params["id"] for _, params in inserts}) == 1
    checks = [c.args for c in db.execute.call_args_list if "SELECT" in str(c.args[0])]
    assert checks[0][1] != checks[1][1]
    assert route.verify_turnstile.await_count == 3
    route.cache_delete_pattern.assert_called_once()


def test_new_signed_in_contribution_earns_private_credit_only_once(api, monkeypatch):
    client, db = api
    user = SimpleNamespace(id=uuid4())
    client.app.dependency_overrides[route.get_optional_user] = lambda: user
    monkeypatch.setattr(database, "get_session", lambda: nullcontext(db))
    stats = CardPlayerStats(user_id=user.id, feature_flags={"layers_enabled": True})
    db.get.return_value = stats
    db.query.return_value.scalar.return_value = False
    db.execute.return_value.rowcount = 1
    db.execute.return_value.scalar.return_value = 1
    first = client.post("/", json=SITE)
    assert first.status_code == 200
    assert [a["id"] for a in first.json()["achievements_unlocked"]] == ["archaeologist_first_dig"]
    assert stats.feature_flags == {"layers_enabled": True, "contribution_count": 1}
    assert str(user.id) not in str(db.execute.call_args_list[0].args[1])
    db.execute.return_value.scalar.side_effect = [None, 1]
    assert client.post("/", json=SITE).json()["achievements_unlocked"] == []
    assert stats.feature_flags["contribution_count"] == 1


def test_radar_promotion_retains_community_source_and_reference(monkeypatch):
    db = MagicMock()
    item = {
        **SITE,
        "source": "user",
        "enrichment_status": "enriched",
        "id": str(uuid4()),
        "country": "Greece",
        "site_type": "settlement",
        "description": "A sufficiently long description for the core fields gate to accept.",
        "source_url": "https://example.org/site",
    }
    db.execute.return_value.fetchone.return_value = SimpleNamespace(_mapping=item)
    promote = MagicMock(return_value=uuid4())
    monkeypatch.setattr(radar, "insert_promoted_site", promote)
    monkeypatch.setattr(radar, "cache_delete_pattern", MagicMock())
    radar.promote_to_db(item["id"], user=SimpleNamespace(username="founder"), db=db)
    assert promote.call_args.kwargs["source_id"] == "ancient_nerds_community"
    assert promote.call_args.kwargs["source_url"] == item["source_url"]
    assert "'approved'" in str(db.execute.call_args.args[0])


@pytest.mark.parametrize("role", [None, "visitor", FOUNDER_ROLE_ID])
@pytest.mark.parametrize("status", ["enriched", "added", "all", "rejected"])
def test_only_founders_can_list_original_submissions_without_shared_cache(
    monkeypatch, role, status
):
    app = FastAPI()
    app.include_router(radar.router)
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = []
    app.dependency_overrides[route.get_db] = lambda: db
    app.dependency_overrides[route.get_optional_user] = lambda: (
        SimpleNamespace(roles=[role]) if role else None
    )
    monkeypatch.setattr(radar, "cache_get", MagicMock(return_value=None))
    monkeypatch.setattr(radar, "cache_set", MagicMock())
    monkeypatch.setattr(radar._radar_limiter, "check", lambda ip: True)
    with TestClient(app) as client:
        response = client.get("/list", params={"status": status})
    assert response.status_code == 200
    sql = str(db.execute.call_args.args[0])
    if role == FOUNDER_ROLE_ID:
        assert "uc.source IN ('lyra', 'user')" in sql
        assert "no-store" in response.headers["cache-control"]
        radar.cache_get.assert_not_called()
        radar.cache_set.assert_not_called()
    else:
        assert "WHERE uc.source = 'lyra'" in sql
        assert "uc.source = 'user'" not in sql
        assert radar.cache_get.call_args.args[0].startswith("radar:public:list:")
        radar.cache_set.assert_called_once()


def test_public_radar_map_stats_and_direct_links_never_expose_original_submissions(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(radar, "cache_get", MagicMock(return_value=None))
    monkeypatch.setattr(radar, "cache_set", MagicMock())
    db.execute.return_value.scalar_one.return_value = 41
    radar.get_radar_map_data(db)
    assert "WHERE uc.source = 'lyra'" in str(db.execute.call_args.args[0])
    radar.cache_get.assert_called_once_with("radar:public:map:v2:41")
    item_sql = radar._build_radar_query(radar._VISIBLE_CLAUSE, "c.id", single_id=True)
    assert "WHERE uc.source = 'lyra'" in item_sql
    assert "uc.source = 'user'" not in item_sql
    radar.get_radar_stats(db)
    assert "WHERE uc.source = 'lyra'" in str(db.execute.call_args_list[-2].args[0])
    radar.cache_get.assert_called_with("radar:public:stats:v2:41")


def test_parallel_frontend_events_lock_the_account_before_reading_progress(monkeypatch):
    db = MagicMock()
    user = SimpleNamespace(id=uuid4())
    stats = CardPlayerStats(user_id=user.id, feature_flags={"contribution_count": 1})
    db.get.return_value = stats
    db.query.return_value.scalar.return_value = True
    monkeypatch.setattr(cards, "get_session", lambda: nullcontext(db))
    monkeypatch.setattr(cards, "_get_client_ip", lambda request: "test")
    monkeypatch.setattr(cards._achievement_event_limiter, "check", lambda ip: True)
    cards.report_achievement_event(
        cards.AchievementEventRequest(event_type="layers_enabled", layer_count=5), MagicMock(), user
    )
    db.get.assert_called_once_with(CardPlayerStats, user.id, with_for_update=True)
    assert stats.feature_flags["contribution_count"] == 1
