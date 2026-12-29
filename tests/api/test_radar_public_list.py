# SPDX-License-Identifier: AGPL-3.0-only
"""The one list of Lyra's finds behind /api/v1/radar and the chat's search_radar, without a database."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.routes import public_v1
from api.services import lyra_tools
from api.services.radar_feed import LOCATION_HOLD, PUBLIC_RADAR
from tests.fake_sql import RecordingSession


def _read_v1(db, monkeypatch):
    app = public_v1.create_public_api()
    app.dependency_overrides[public_v1.get_db] = lambda: db
    app.dependency_overrides[public_v1.rate_limit_dependency] = lambda: None
    monkeypatch.setattr(public_v1, "cache_get", Mock(return_value=None))
    monkeypatch.setattr(public_v1, "cache_set", Mock())
    assert TestClient(app).get("/radar").status_code == 200


def _read_chat(db, monkeypatch):
    monkeypatch.setattr(lyra_tools, "get_session", lambda: db)
    lyra_tools.search_radar.invoke({})


@pytest.mark.parametrize("read", [_read_v1, _read_chat])
def test_every_reader_uses_the_publication_rule_without_compiling_plans(read, monkeypatch):
    db = RecordingSession({"FROM radar_revision": [(1,)], "SELECT COUNT(*)": [(0,)]})
    read(db, monkeypatch)
    statements = db.statements()
    reads = [n for n, sql in enumerate(statements) if "FROM user_contributions uc" in sql]
    assert reads
    for n in reads:
        assert PUBLIC_RADAR in statements[n]
        assert LOCATION_HOLD in statements[n]
    assert "SELECT set_config('jit', 'off', true)" in statements[: reads[0]]


def _row(**fields):
    row = {
        "name": "Gate",
        "corrected_name": None,
        "country": None,
        "site_type": None,
        "period_name": None,
        "description": None,
        "lat": 0.0,
        "lon": 10.0,
        "location_hold": False,
        "enrichment_status": "enriched",
        "mention_count": 1,
        "score": 1,
        "wikipedia_url": None,
    }
    return SimpleNamespace(**row | fields)


@pytest.mark.parametrize(
    ("fields", "position"),
    [
        ({}, (0.0, 10.0)),
        ({"location_hold": True}, (None, None)),
        # Paris, so not in the country the find names.
        ({"country": "Italy", "lat": 48.86, "lon": 2.35}, (None, None)),
    ],
)
def test_the_chat_withholds_a_position_the_feed_withholds(monkeypatch, fields, position):
    db = RecordingSession({"FROM user_contributions uc": [_row(**fields)]})
    monkeypatch.setattr(lyra_tools, "get_session", lambda: db)
    [item] = json.loads(lyra_tools.search_radar.invoke({}))
    assert (item.get("lat"), item.get("lon")) == position


def test_a_pending_find_has_no_entry_in_the_chat(monkeypatch):
    db = RecordingSession()
    monkeypatch.setattr(lyra_tools, "get_session", lambda: db)
    answer = lyra_tools.search_radar.invoke({"status": "pending"})
    assert "Must be one of: enriched, promoted" in answer
    assert not db.statements()
    assert "pending" not in lyra_tools.search_radar.description
