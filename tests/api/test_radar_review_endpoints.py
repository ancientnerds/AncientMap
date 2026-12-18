# SPDX-License-Identifier: AGPL-3.0-only
"""Radar review endpoint guards (mocked DB via dependency overrides — no PG)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import radar
from api.services.jwt_auth import require_founder
from pipeline.database import get_db

app = FastAPI()
app.include_router(radar.router, prefix="/api/radar")


class FakeRow:
    def __init__(self, mapping):
        self._mapping = mapping
        for k, v in mapping.items():
            setattr(self, k, v)


ENRICHED_ITEM = {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Test Site",
    "corrected_name": None,
    "source": "lyra",
    "enrichment_status": "enriched",
    "promoted_site_id": None,
    "enrichment_data": None,
    "lat": None,  # missing core field
    "lon": None,
    "country": "Turkey",
    "site_type": "settlement",
    "period_name": None,
    "period_start": None,
    "period_end": None,
    "description": "A sufficiently long description for the core fields gate to accept.",
    "wikipedia_url": None,
    "thumbnail_url": None,
    "wikidata_id": None,
}


@pytest.fixture
def founder_client(monkeypatch):
    monkeypatch.setattr(radar, "cache_delete_pattern", MagicMock())
    monkeypatch.setattr(radar, "insert_promoted_site", MagicMock(return_value=ENRICHED_ITEM["id"]))
    session = MagicMock()
    session.execute.return_value.scalar.return_value = None
    app.dependency_overrides[require_founder] = lambda: SimpleNamespace(username="tester")
    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client, session
    app.dependency_overrides.clear()


class TestPromoteGuards:
    def test_source_review_is_bound_to_case_and_does_not_promote(self, founder_client):
        client, session = founder_client
        item = {
            **ENRICHED_ITEM,
            "lat": 37.2,
            "lon": 38.9,
            "enrichment_data": {"news_item_ids": [10]},
            "review_version": "7",
            "status": "pending",
        }
        session.execute.return_value.fetchone.return_value = FakeRow(item)
        url = "/api/radar/" + item["id"] + "/sources?review_version=7"
        citation = {
            "kind": "other",
            "url": "https://example.org/article",
            "locator": "page 5",
            "origin_id": "doi-1",
        }
        other = {**citation, "url": "https://example.com/copy"}
        assert (
            client.post(url, json={"confirmed": True, "sources": [citation, other]}).status_code
            == 422
        )
        session.commit.assert_not_called()
        response = client.post(
            url, json={"confirmed": True, "sources": [{**citation, "kind": "register"}]}
        )
        assert response.status_code == 200
        assert response.json()["success"]
        session.commit.assert_called_once()
        radar.insert_promoted_site.assert_not_called()

    def test_source_review_needs_authentication(self):
        with TestClient(app) as client:
            response = client.post(
                "/api/radar/" + ENRICHED_ITEM["id"] + "/sources?review_version=7", json={}
            )
        assert response.status_code in (401, 403)

    def test_partial_pair_is_rejected(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = FakeRow({**ENRICHED_ITEM, "lon": 38.9})
        resp = client.post("/api/radar/" + ENRICHED_ITEM["id"] + "/promote", json={"lat": 37.2})
        assert resp.status_code == 422

    def test_location_hold_blocks_even_complete_founder_changes(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = FakeRow(ENRICHED_ITEM)
        session.execute.return_value.scalar.return_value = 1
        resp = client.post(
            "/api/radar/" + ENRICHED_ITEM["id"] + "/promote", json={"lat": 37.2, "lon": 38.9}
        )
        assert resp.status_code == 409
        session.commit.assert_not_called()

    def test_stale_review_cannot_write(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = FakeRow(
            {**ENRICHED_ITEM, "review_version": "12"}
        )
        response = client.post("/api/radar/" + ENRICHED_ITEM["id"] + "/dismiss?review_version=11")
        assert response.status_code == 409
        session.commit.assert_not_called()

    def test_queue_is_private_and_groups_aliases_and_qids(self, founder_client):
        client, session = founder_client
        base = {
            "kind": "proposal",
            "name": "One",
            "aliases": [],
            "status": "new",
            "country": None,
            "lat": None,
            "lon": None,
            "location_hold": False,
            "wikidata_id": "Q123",
            "evidence_count": 1,
        }
        session.execute.return_value.fetchall.return_value = [
            FakeRow({**base, "id": "a"}),
            FakeRow({**base, "id": "b", "name": "Other"}),
            FakeRow({**base, "id": "c", "wikidata_id": None, "name": "Third", "aliases": ["One"]}),
        ]
        response = client.get("/api/radar/review-index")
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        rows = response.json()["items"]
        assert set(rows[0]["related"]) == {"b", "c"}
        assert not any(row["ready"] for row in rows)

    def test_unknown_contribution_404(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = None
        resp = client.post("/api/radar/nope/promote")
        assert resp.status_code == 404

    def test_wrong_status_409(self, founder_client):
        client, session = founder_client
        row = FakeRow({**ENRICHED_ITEM, "enrichment_status": "pending"})
        session.execute.return_value.fetchone.return_value = row
        resp = client.post("/api/radar/11111111-1111-1111-1111-111111111111/promote")
        assert resp.status_code == 409
        assert "pending" in resp.json()["detail"]

    def test_already_promoted_409(self, founder_client):
        client, session = founder_client
        row = FakeRow({**ENRICHED_ITEM, "promoted_site_id": "22222222-2222-2222-2222-222222222222"})
        session.execute.return_value.fetchone.return_value = row
        resp = client.post("/api/radar/11111111-1111-1111-1111-111111111111/promote")
        assert resp.status_code == 409

    def test_missing_core_fields_422_lists_missing(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = FakeRow(ENRICHED_ITEM)
        resp = client.post("/api/radar/11111111-1111-1111-1111-111111111111/promote")
        assert resp.status_code == 422
        assert resp.json()["detail"]["missing"] == ["coordinates"]

    def test_overrides_fill_missing_field_passes_gate(self, founder_client):
        # With lat/lon supplied as overrides the gate must pass — request then
        # proceeds into (mocked) inserts, so we assert it's not a 4xx gate error.
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = FakeRow(ENRICHED_ITEM)
        resp = client.post(
            "/api/radar/11111111-1111-1111-1111-111111111111/promote",
            json={"lat": 37.2, "lon": 38.9},
        )
        assert resp.status_code == 200

    def test_invalid_coordinates_rejected_by_validation(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = FakeRow(ENRICHED_ITEM)
        resp = client.post(
            "/api/radar/11111111-1111-1111-1111-111111111111/promote",
            json={"lat": 137.2, "lon": 38.9},
        )
        assert resp.status_code == 422


class TestDismissGuards:
    def test_unknown_404(self, founder_client):
        client, session = founder_client
        session.execute.return_value.fetchone.return_value = None
        resp = client.post("/api/radar/nope/dismiss")
        assert resp.status_code == 404

    def test_wrong_status_409(self, founder_client):
        client, session = founder_client
        row = FakeRow({"enrichment_status": "promoted", "enrichment_data": None})
        session.execute.return_value.fetchone.return_value = row
        resp = client.post("/api/radar/11111111-1111-1111-1111-111111111111/dismiss")
        assert resp.status_code == 409


class TestMergeGuards:
    def test_target_site_not_found_404(self, founder_client):
        client, session = founder_client
        contrib_result = MagicMock()
        contrib_result.fetchone.return_value = FakeRow(
            {
                "name": "X",
                "corrected_name": None,
                "enrichment_status": "enriched",
                "enrichment_data": None,
            }
        )
        site_result = MagicMock()
        site_result.fetchone.return_value = None
        session.execute.side_effect = [MagicMock(), contrib_result, site_result]
        resp = client.post(
            "/api/radar/11111111-1111-1111-1111-111111111111/merge",
            json={"site_id": "22222222-2222-2222-2222-222222222222"},
        )
        assert resp.status_code == 404
        assert "Target site" in resp.json()["detail"]

    def test_wrong_status_409(self, founder_client):
        client, session = founder_client
        contrib_result = MagicMock()
        contrib_result.fetchone.return_value = FakeRow(
            {
                "name": "X",
                "corrected_name": None,
                "enrichment_status": "matched",
                "enrichment_data": None,
            }
        )
        session.execute.side_effect = [MagicMock(), contrib_result]
        resp = client.post(
            "/api/radar/11111111-1111-1111-1111-111111111111/merge",
            json={"site_id": "22222222-2222-2222-2222-222222222222"},
        )
        assert resp.status_code == 409
