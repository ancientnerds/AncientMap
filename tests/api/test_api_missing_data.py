# SPDX-License-Identifier: AGPL-3.0-only
"""Missing source records and failed probes must remain distinguishable from real values."""

import logging
from unittest.mock import AsyncMock

import httpx
import pytest

from api import boot_schema, main
from api.cardgame import achievements
from api.routes import contributions, streetview, vector_sync, wiki_images
from api.services import discord_bot, jwt_auth, static_export_schedule
from pipeline import database
from tests.fake_sql import RecordingSession


async def test_boot_skips_incomplete_records_but_keeps_real_zero_coordinates(monkeypatch, caplog):
    db = RecordingSession()
    rows = [
        {"id": "missing", "name": "Gate", "lat": None, "lon": None},
        {"id": "no-lon", "name": "Gate", "lat": 1.0},
        {"id": "no-name", "lat": 2.0, "lon": 3.0},
        {"name": "No ID", "lat": 2.0, "lon": 3.0},
        {"id": "zero", "name": "Gate", "lat": 0.0, "lon": 0.0},
    ]
    monkeypatch.setattr(jwt_auth, "verify_secret_key", lambda: None)
    monkeypatch.setattr(database.Base.metadata, "create_all", lambda **kw: None)
    monkeypatch.setattr(boot_schema, "run_api_boot_schema", lambda engine: None)
    monkeypatch.setattr(database, "get_session", lambda: db)
    monkeypatch.setattr(achievements, "seed_achievements", lambda session: 0)
    monkeypatch.setattr(contributions, "load_contributions", lambda: rows)
    monkeypatch.setattr(main, "_create_background_task", lambda coro: coro.close())
    monkeypatch.setenv("THEO_WORKER_EXTERNAL", "1")
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    monkeypatch.setattr(discord_bot, "stop_bot", AsyncMock())
    monkeypatch.setattr(vector_sync, "start_nightly_scheduler", lambda: None)
    monkeypatch.setattr(static_export_schedule, "start_static_export_scheduler", lambda: None)
    monkeypatch.setattr(main, "get_redis_client", lambda: None)
    with caplog.at_level(logging.WARNING, logger=main.__name__):
        async with main.lifespan(main.app):
            pass
    inserts = [p for sql, p in db.log if "INSERT INTO unified_sites" in sql]
    assert [(p["id"], p["lat"], p["lon"]) for p in inserts] == [("zero", 0.0, 0.0)]
    assert sum("contribution" in r.message.lower() for r in caplog.records) == 4


async def test_hero_status_uses_the_gallery_visibility_rule():
    db = RecordingSession()
    await wiki_images.get_hero_status(db=db)
    await wiki_images.get_wiki_images("site", db=db)
    for sql in (db.statement_with("WHERE is_hero = true"), db.statement_with("SELECT filename")):
        assert "(is_excluded = false OR is_excluded IS NULL)" in sql


@pytest.fixture
def street_view(monkeypatch):
    cached = {}
    replies = []
    real_client = httpx.AsyncClient

    def handle(request):
        return httpx.Response(200, json=replies.pop(0))

    monkeypatch.setattr(streetview, "GOOGLE_MAPS_API_KEY", "dummy")
    monkeypatch.setattr(streetview, "cache_get", cached.get)
    monkeypatch.setattr(streetview, "cache_set", lambda k, v, ttl: cached.__setitem__(k, v))
    monkeypatch.setattr(
        streetview.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handle), **kw),
    )
    return cached, replies


@pytest.mark.parametrize("reply", [{"status": "REQUEST_DENIED"}, {"status": "OK"}, {}])
async def test_street_view_does_not_cache_a_provider_error_as_no_coverage(street_view, reply):
    cached, replies = street_view
    replies.append(reply)
    result = await streetview.check_street_view(10, 20, 100)
    assert result == {"available": True, "pano_id": None, "error": True}
    assert not cached


async def test_street_view_search_radius_changes_the_answer(street_view):
    _, replies = street_view
    replies.extend([{"status": "ZERO_RESULTS"}, {"status": "OK", "pano_id": "wide"}])
    assert not (await streetview.check_street_view(10, 20, 5))["available"]
    assert (await streetview.check_street_view(10, 20, 150))["pano_id"] == "wide"
    assert not (await streetview.check_street_view(10, 20, 5))["available"]
    assert not replies


async def test_a_missing_street_view_key_is_not_a_day_of_cached_coverage(street_view, monkeypatch):
    cached, _ = street_view
    monkeypatch.setattr(streetview, "GOOGLE_MAPS_API_KEY", "")
    assert (await streetview.check_street_view(10, 20, 100))["no_key"]
    assert not cached
