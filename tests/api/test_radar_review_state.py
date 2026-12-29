# SPDX-License-Identifier: AGPL-3.0-only
"""What the Radar list tells a founder must match what the server accepts. No database."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import radar
from api.services.jwt_auth import FOUNDER_ROLE_ID, get_optional_user, require_founder
from pipeline.database import get_db

CID = "11111111-1111-1111-1111-111111111111"
SITE_ID = "22222222-2222-2222-2222-222222222222"
CASE = {
    "id": CID,
    "name": "Karahan Tepe",
    "source": "lyra",
    "status": "pending",
    "enrichment_status": "enriched",
    "promoted_site_id": None,
    "enrichment_data": {"news_item_ids": [10]},
    "lat": 37.09,
    "lon": 39.30,
    "country": "Turkey",
    "wikidata_id": "Q1",
    "location_hold": False,
    "review_version": "7",
}


def _row(fields):
    return SimpleNamespace(**fields, _mapping=fields)


def _list_row(case, total):
    """The columns _build_radar_query selects, taken from the stored row."""
    return _row(
        {
            **dict.fromkeys(
                "original_name site_type period_name period_start period_end thumbnail_url"
                " wikipedia_url source_url description aliases confidence data_sources"
                " last_mentioned videos all_facts latest_screenshot_url avg_significance"
                " top_news_category speculative_tag".split()
            ),
            **{k: v for k, v in case.items() if k not in ("name", "status", "promoted_site_id")},
            "display_name": case["name"],
            "submission_status": case["status"],
            "site_id": case["promoted_site_id"],
            "computed_score": 70,
            "mention_count": 1,
            "unique_videos": 0,
            "unique_channels": 0,
            "is_speculative": False,
            "_total_count": total,
        }
    )


class RadarSession:
    """Answers the radar statements from `cases`. A page past the end holds no rows."""

    def __init__(self, cases):
        self.cases = cases
        self.commits = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        rows, value = [], None
        if "FOR UPDATE" in sql:
            rows = [_row(self.cases[0])]
        elif "_total_count" in sql:
            page = self.cases[params["offset"] :][: params["limit"]]
            rows = [_list_row(case, len(self.cases)) for case in page]
        elif sql.startswith("SELECT 1 FROM radar_location_holds"):
            value = 1 if self.cases[0]["location_hold"] else None
        elif "WITH cases AS" in sql:
            rows = [_row(dict(case)) for case in self.cases]
        elif "FROM radar_revision" in sql:
            value = 41
        return SimpleNamespace(
            fetchall=lambda: rows,
            fetchone=lambda: rows[0] if rows else None,
            scalar=lambda: value,
            scalar_one=lambda: value,
        )

    def commit(self):
        self.commits += 1


@pytest.fixture
def radar_client(monkeypatch):
    cache = {}
    monkeypatch.setattr(radar, "cache_get", cache.get)
    monkeypatch.setattr(radar, "cache_set", lambda key, value, ttl: cache.update({key: value}))
    monkeypatch.setattr(radar, "cache_delete_pattern", lambda pattern: 0)
    monkeypatch.setattr(radar._radar_limiter, "check", lambda ip: True)
    founder = SimpleNamespace(username="tester", roles=[FOUNDER_ROLE_ID])
    app = FastAPI()
    app.include_router(radar.router)

    def connect(*cases, as_founder=True):
        session = RadarSession(cases)
        app.dependency_overrides = {
            get_db: lambda: session,
            require_founder: lambda: founder,
            get_optional_user: lambda: founder if as_founder else None,
        }
        return TestClient(app), session

    return connect


@pytest.mark.parametrize("as_founder", [True, False])
def test_a_page_past_the_end_keeps_the_number_of_matches(radar_client, as_founder):
    """Deciding the last card of the last page reloads that page, which is empty by then."""
    client, _ = radar_client(*[{**CASE, "id": str(i)} for i in range(4)], as_founder=as_founder)
    pages = [client.get(f"/list?page={n}&page_size=2").json() for n in (1, 2, 3)]
    assert [len(page["items"]) for page in pages] == [2, 2, 0]
    assert [page["total_count"] for page in pages] == [4, 4, 4]
    assert [page["has_more"] for page in pages] == [True, False, False]


def test_no_match_at_all_is_a_total_of_zero(radar_client):
    client, _ = radar_client()
    for number in (1, 2):
        page = client.get(f"/list?page={number}").json()
        assert (page["items"], page["total_count"], page["has_more"]) == ([], 0, False)


@pytest.mark.parametrize(
    "change,status",
    [
        ({}, 200),
        ({"lat": 0.0, "lon": 0.0, "country": None}, 200),
        ({"lat": None, "lon": None}, 409),
        ({"lat": None}, 409),
        ({"lon": None}, 409),
        ({"lat": 91.0}, 409),
        ({"lat": 48.85, "lon": 2.35}, 409),
        ({"location_hold": True}, 409),
        ({"promoted_site_id": SITE_ID}, 409),
        ({"wikidata_id": "Q189113"}, 422),
        ({"source": "user"}, 409),
        ({"status": "rejected"}, 409),
        ({"enrichment_status": "dismissed"}, 409),
        ({"enrichment_data": None}, 409),
        ({"enrichment_data": {"news_item_ids": [10], "ambiguous": True}}, 409),
    ],
    ids=lambda value: ",".join(value) or "complete" if isinstance(value, dict) else str(value),
)
def test_a_card_offers_the_source_review_only_when_the_server_takes_it(
    radar_client, change, status
):
    client, session = radar_client({**CASE, **change})
    [item] = client.get("/list").json()["items"]
    source = {
        "kind": "register",
        "url": "https://example.org/entry",
        "locator": "entry 5",
        "origin_id": "register-5",
    }
    review = client.post(
        f"/{CID}/sources?review_version=7", json={"confirmed": True, "sources": [source]}
    )
    assert review.status_code == status
    assert session.commits == (status == 200)
    assert item["source_review_eligible"] is (status == 200)


def test_a_missing_coordinate_is_shown_as_missing_and_not_as_a_conflict(radar_client):
    client, _ = radar_client({**CASE, "lat": None})
    [item] = client.get("/list").json()["items"]
    assert (item["lat"], item["lon"], item["location_conflict"]) == (None, 39.30, False)


@pytest.mark.parametrize(
    "change,ready",
    [
        ({}, True),
        ({"lat": 0.0, "country": "Unmapped"}, True),
        ({"lat": None}, False),
        ({"lat": 48.85, "lon": 2.35}, False),
        ({"location_hold": True}, False),
        ({"wikidata_id": "Q189113"}, False),
    ],
    ids=lambda value: ",".join(value) or "complete" if isinstance(value, dict) else str(value),
)
def test_the_queue_calls_a_case_ready_only_when_its_position_can_be_approved(
    radar_client, change, ready
):
    columns = {"kind": "radar", "status": "enriched", "aliases": [], "evidence_count": 1}
    client, _ = radar_client({**CASE, **columns, "core_fields": True, **change})
    [item] = client.get("/review-index").json()["items"]
    assert item["ready"] is ready
