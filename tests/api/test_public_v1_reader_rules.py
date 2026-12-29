# SPDX-License-Identifier: AGPL-3.0-only
"""Published values in the public API must agree with the other readers."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, Request, Response
from fastapi.testclient import TestClient

from api.cardgame.constants import RARITY_NAMES
from api.routes import public_v1, sources
from api.services.radar_feed import LOCATION_HOLD, PUBLIC_RADAR
from pipeline.research_html_renderer import PUBLIC_PAPER_WHERE
from tests.fake_sql import RecordingSession


@pytest.fixture
def api(monkeypatch):
    app = public_v1.create_public_api()
    db = RecordingSession()
    app.dependency_overrides[public_v1.get_db] = lambda: db
    app.dependency_overrides[public_v1.rate_limit_dependency] = lambda: None
    app.dependency_overrides[public_v1.knowledge_rate_limit_dependency] = lambda: None
    monkeypatch.setattr(public_v1, "cache_get", Mock(return_value=None))
    monkeypatch.setattr(public_v1, "cache_set", Mock())
    return TestClient(app, raise_server_exceptions=False), db


@pytest.mark.parametrize("seconds", [0, None])
def test_v1_links_the_first_second_only_when_explicit(api, seconds):
    client, db = api
    story = SimpleNamespace(
        id=1,
        headline="A dig",
        summary="A trench",
        timestamp_seconds=seconds,
        video_id="abc",
        video_title="Rome",
        channel_name="Dig",
        site_id=None,
        created_at=datetime(2026, 12, 1),
        video_published_at=None,
        video_thumbnail=None,
    )
    db.answers = {"SELECT COUNT(*)": [(1,)], "LIMIT :limit OFFSET :offset": [story]}
    item = client.get("/news").json()["items"][0]
    assert item["youtube_url"] == "https://www.youtube.com/watch?v=abc"
    expected = None if seconds is None else item["youtube_url"] + "&t=0s"
    assert item["youtube_deep_url"] == expected


@pytest.mark.parametrize(
    ("snapshot", "expected"),
    [
        ({}, "/original.webp"),
        ({"published_hero_image": None}, None),
        ({"published_hero_image": {"src": "/reviewed.webp"}}, "/reviewed.webp"),
    ],
)
def test_paper_summary_uses_reviewed_hero_including_rejection(snapshot, expected):
    # SQLite's JSON arrows also distinguish JSON null from an absent key.
    # Drop only PostgreSQL casts, and run the actual shared projection.
    columns = public_v1.PAPER_SUMMARY_COLUMNS.replace("::jsonb", "").replace("::text", "")
    paper = {"hero_image": {"src": "/original.webp"}, **snapshot}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            f"SELECT {columns} FROM (SELECT 'id' AS id, 'slug' AS slug, 'q' AS question, "
            "NULL AS published_by, NULL AS published_at, 0 AS sites_found, ? AS result_json) r",
            (json.dumps(paper),),
        ).fetchone()
    assert row["hero_src"] == expected


def test_listing_cannot_count_a_paper_without_a_public_url(api):
    client, db = api
    db.answers = {"SELECT COUNT(*)": [(0,)]}
    assert client.get("/research").status_code == 200
    assert all(PUBLIC_PAPER_WHERE in sql for sql in db.statements())


def test_graph_only_links_completed_public_papers(api):
    client, db = api
    db.answers = {"SELECT COUNT(*) FROM research_nodes": [(0,)]}
    assert client.get("/graph").status_code == 200
    assert PUBLIC_PAPER_WHERE in db.statement_with("AS paper_slug")


def test_graph_cache_distinguishes_an_explicit_kind_from_no_filter(api):
    client, db = api
    db.answers = {"SELECT COUNT(*) FROM research_nodes": [(0,)]}
    for path in ["/graph", "/graph?kinds=_"]:
        assert client.get(path).status_code == 200
    all_kinds, filtered = public_v1.cache_get.call_args_list
    assert all_kinds != filtered


def test_excluded_site_images_do_not_use_up_the_result_limit(api):
    client, db = api
    response = client.get("/sites/9c8b7a65-4321-4cba-8000-111122223333/images?limit=1")
    assert response.status_code == 404
    sql = db.statement_with("FROM wiki_images")
    assert "is_excluded IS NOT TRUE" in sql.split("ORDER BY")[0]


def test_the_radar_count_and_page_apply_the_same_publication_policy(api):
    client, db = api
    db.answers = {"SELECT revision FROM radar_revision": [(41,)], "SELECT COUNT(*)": [(0,)]}
    response = client.get("/radar?q=Rome&country=Italy&status=promoted")
    assert response.status_code == 200
    queries = [sql for sql in db.statements() if "FROM user_contributions uc" in sql]
    assert len(queries) == 2
    for sql in queries:
        assert PUBLIC_RADAR in sql
        assert "JOIN radar_visible_sites approved" in sql
        assert "approved.name" in sql
        assert "approved.country" in sql
        assert ":status" in sql
    assert "41" in public_v1.cache_get.call_args.args[0].split(":")


def test_radar_holds_hide_coordinates_and_leave_real_zeroes_visible(api):
    client, db = api
    rows = []
    for held in (True, False):
        fields = {
            "id": str(held),
            "name": "Place",
            "corrected_name": None,
            "country": None,
            "site_type": None,
            "period_name": None,
            "lat": 0.0,
            "lon": 10.0,
            "location_hold": held,
            "description": None,
            "enrichment_status": "enriched",
            "mention_count": 0,
            "score": 0,
            "wikipedia_url": None,
            "thumbnail_url": None,
        }
        rows.append(SimpleNamespace(**fields, _mapping=fields))
    db.answers = {
        "SELECT revision FROM radar_revision": [(41,)],
        "SELECT COUNT(*)": [(2,)],
        "LIMIT :limit OFFSET :offset": rows,
    }
    held, visible = client.get("/radar").json()["items"]
    assert (held["latitude"], held["longitude"]) == (None, None)
    assert (visible["latitude"], visible["longitude"]) == (0.0, 10.0)
    assert visible["score"] == visible["mention_count"] == 0
    assert LOCATION_HOLD in db.statement_with("LIMIT :limit OFFSET :offset")


def test_a_search_limit_does_not_change_the_total_number_of_matching_empires(api):
    client, _ = api
    all_matches = client.get("/empires/search?q=empire&limit=100").json()
    limited = client.get("/empires/search?q=empire&limit=1").json()
    assert len(all_matches["empires"]) > 1
    assert len(limited["empires"]) == 1
    assert limited["total"] == len(all_matches["empires"])


@pytest.mark.parametrize("path", ["/empires", "/empires/search?q=rome", "/empires/rome"])
def test_an_unavailable_empire_bundle_does_not_look_like_missing_history(api, monkeypatch, path):
    client, _ = api
    reader = Mock(side_effect=FileNotFoundError("missing polities.json"))
    monkeypatch.setattr(public_v1, "load_seshat_polities", reader)
    assert client.get(path).status_code == 500
    public_v1.cache_set.assert_not_called()


@pytest.mark.parametrize(("peak", "expected"), [(None, 42), (0, 0), (57, 57)])
def test_empire_territory_uses_a_reported_peak_even_if_zero(api, monkeypatch, peak, expected):
    client, _ = api
    data = {"place": {"name": "Place", "territory": 42, "peakTerritory": peak}}
    monkeypatch.setattr(public_v1, "load_seshat_polities", lambda: data)
    assert client.get("/empires").json()["empires"][0]["territory"] == expected


@pytest.mark.parametrize("route", ["/radar", "/sites.geojson", "/cards"])
def test_cache_distinguishes_an_explicit_country_from_no_filter(api, route):
    client, db = api
    db.answers = {"SELECT revision FROM radar_revision": [(41,)], "SELECT COUNT(*)": [(0,)]}
    for path in [route, route + "?country=_"]:
        assert client.get(path).status_code == 200
    key, filtered = public_v1.cache_get.call_args_list
    assert key != filtered


@pytest.mark.parametrize(
    ("limiter", "dependency"),
    [
        (public_v1._limiter, public_v1.rate_limit_dependency),
        (public_v1._knowledge_limiter, public_v1.knowledge_rate_limit_dependency),
    ],
)
def test_rate_limit_headers_errors_and_docs_follow_the_enforced_budget(
    monkeypatch, limiter, dependency
):
    monkeypatch.setattr(limiter, "max_requests", 17)
    monkeypatch.setattr(
        limiter, "check_with_info", Mock(side_effect=[(True, 16, 40), (False, 0, 4)])
    )
    request = Request({"type": "http", "headers": []})
    response = Response()
    dependency(request, response)
    assert response.headers["X-RateLimit-Limit"] == "17"
    with pytest.raises(HTTPException) as limited:
        dependency(request, response)
    assert limited.value.status_code == 429
    assert limited.value.headers["X-RateLimit-Limit"] == "17"
    assert "17 requests per minute" in limited.value.detail
    assert "17 requests per minute" in public_v1.create_public_api().description


def test_source_details_share_the_globes_default_colors(api, monkeypatch):
    client, db = api
    monkeypatch.setitem(sources.DEFAULT_SOURCE_COLORS, "lyra", "#123456")
    db.answers = {"SELECT COUNT(*) FROM unified_sites": [(5,)]}
    assert client.get("/sources/lyra").json()["color"] == "#123456"


@pytest.mark.parametrize("tier", [None, 3])
def test_card_count_and_page_exclude_uncomputed_stats_before_paging(api, tier):
    client, db = api
    db.answers = {"SELECT COUNT(*)": [(0,)]}
    path = "/cards" if tier is None else f"/cards?rarity={tier}"
    assert client.get(path).status_code == 200
    assert len(db.log) == 2
    for sql, params in db.log:
        assert "cs.rarity_tier = ANY(:tiers)" in sql
        assert set(params["tiers"]) == (set(RARITY_NAMES) if tier is None else {tier})
        assert 0 not in params["tiers"]


def test_card_labels_come_from_the_game_rules(api, monkeypatch):
    client, db = api
    monkeypatch.setitem(RARITY_NAMES, 3, "Updated rarity")
    row = SimpleNamespace(
        site_id="site",
        name="Forum",
        card_description="Market",
        country=None,
        site_type=None,
        period_name=None,
        category_group=None,
        rarity_tier=3,
        total_power=50,
        antiquity=10,
        fortification=10,
        cultural_influence=10,
        mystery=10,
        legacy=10,
    )
    db.answers = {"SELECT COUNT(*)": [(1,)], "LIMIT :limit OFFSET :offset": [row]}
    assert client.get("/cards").json()["cards"][0]["rarity_name"] == RARITY_NAMES[3]


def test_public_documentation_matches_the_search_and_graph_limits(api):
    client, db = api
    schema = client.app.openapi()
    search = schema["paths"]["/sites/search"]["get"]
    assert "ignore spaces" not in search["description"]
    assert "up to 50" not in search["description"]
    assert "2000" not in schema["components"]["schemas"]["GraphResponse"]["description"]
    db.answers = {"SELECT COUNT(*) FROM research_nodes": [(0,)]}
    assert client.get("/graph").status_code == 200
    cap = db.statement_with("AS paper_slug").split("LIMIT")[-1].strip()
    assert cap in schema["paths"]["/graph"]["get"]["description"]
