# SPDX-License-Identifier: AGPL-3.0-only
"""Site uploads, pinned reads and proposal identities without application startup or a DB."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.routes import contributions, proposals, sites, snapshots
from api.services import snapshots as snapshot_service
from api.services.jwt_auth import require_founder
from pipeline.database import get_db

SITE_ID = "abcdef01-aaaa-4444-9999-000000000001"
PIN = "2026-10-04_120000"


@pytest.fixture
def api(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(sites.router)
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = []
    db.execute.return_value.rowcount = 1
    app.dependency_overrides[require_founder] = lambda: SimpleNamespace(username="tester")
    app.dependency_overrides[get_db] = lambda: db
    store = {}
    monkeypatch.setattr(sites, "cache_get_bytes", store.get)
    monkeypatch.setattr(sites, "cache_set_bytes", lambda key, data, ttl: store.update({key: data}))
    monkeypatch.setattr(sites, "cache_delete_pattern", MagicMock())
    monkeypatch.setattr(sites._heavy_limiter, "check", lambda ip: True)
    monkeypatch.setattr(snapshots, "SNAPSHOTS_DIR", tmp_path)
    monkeypatch.setattr(snapshots, "get_active_pins", lambda db: {"ancient_nerds": PIN})
    with TestClient(app) as client:
        yield client, db


@pytest.mark.parametrize("endpoint", ["/batch-upload", "/replace-source"])
@pytest.mark.parametrize(
    "row",
    [
        {"name": "No coordinates"},
        {"name": "No latitude", "lat": None, "lon": 0},
        {"name": "No longitude", "lat": 0},
        {"lat": 0, "lon": 0},
        {"name": "Invalid ID", "lat": 0, "lon": 0, "existing_id": "not-a-uuid"},
        {"name": "Credit only", "lat": 0, "lon": 0, "hero_attribution_url": "https://e.invalid/c"},
        {"existing_id": SITE_ID, "hero_url": "", "hero_attribution_url": "https://e.invalid/c"},
    ],
)
def test_invalid_upload_rejected_before_snapshot_or_write(api, endpoint, row):
    client, db = api
    rows = [{"name": "Complete", "lat": 0, "lon": 0}, row]
    reply = client.post(endpoint, json={"target_source": "test", "sites": rows})
    assert reply.status_code == 422
    db.execute.assert_not_called()
    db.commit.assert_not_called()


def test_replacement_is_an_insert_even_if_it_reuses_a_site_id(api):
    client, db = api
    row = {"name": "No coordinates", "existing_id": SITE_ID}
    reply = client.post("/replace-source", json={"target_source": "test", "sites": [row]})
    assert reply.status_code == 422
    db.execute.assert_not_called()


@pytest.mark.parametrize("endpoint", ["/batch-upload", "/replace-source"])
@pytest.mark.parametrize("target", ["", "  "])
def test_missing_source_rejected_before_snapshot_or_write(api, endpoint, target):
    client, db = api
    row = {"name": "Site", "lat": 0, "lon": 0}
    reply = client.post(endpoint, json={"target_source": target, "sites": [row]})
    assert reply.status_code == 400
    db.execute.assert_not_called()


@pytest.mark.parametrize("endpoint", ["/batch-upload", "/replace-source"])
def test_zero_coordinates_are_present(api, endpoint):
    client, db = api
    row = {"name": "Zero", "lat": 0, "lon": 0, "period_name": "500 BC - 1 AD", "period_start": 0}
    reply = client.post(endpoint, json={"target_source": "test", "sites": [row]})
    assert reply.status_code == 200 and reply.json()["inserted"] == 1
    params = next(
        c.args[1]
        for c in db.execute.call_args_list
        if "INSERT INTO unified_sites" in str(c.args[0])
    )
    assert params[0]["lat"] == params[0]["lon"] == 0
    assert params[0]["period_start"] == 0


def test_batch_upload_still_allows_description_only_updates(api):
    client, db = api
    row = {"existing_id": SITE_ID.upper(), "description": "More detail"}
    reply = client.post(
        "/batch-upload", json={"target_source": "test", "sites": [row], "create_snapshot": False}
    )
    assert reply.status_code == 200 and reply.json()["updated"] == 1
    sql, params = db.execute.call_args.args
    assert "COALESCE(:lat, lat)" in str(sql) and "COALESCE(:lon, lon)" in str(sql)
    assert params[0]["id"] == SITE_ID
    assert params[0]["lat"] is params[0]["lon"] is None


@pytest.mark.parametrize("contents", [None, "{}", '{"sites": null}'])
def test_unavailable_pin_cannot_be_cached_as_no_sites(api, tmp_path, contents):
    client, _ = api
    path = tmp_path / f"{PIN}.json"
    if contents is not None:
        path.write_text(contents, encoding="utf-8")
    url = "/all?source=ancient_nerds"
    assert client.get(url).status_code == 500
    path.write_text('{"sites": []}', encoding="utf-8")
    assert client.get(url).json() == {"count": 0, "sites": [], "dataSource": "snapshot"}


def test_period_zero_does_not_share_the_unfiltered_cache(api, tmp_path):
    client, _ = api
    rows = [{"id": str(p), "s": "ancient_nerds", "p": p} for p in (0, 1, None)]
    (tmp_path / f"{PIN}.json").write_text(json.dumps({"sites": rows}), encoding="utf-8")
    url = "/all?source=ancient_nerds"
    assert client.get(url).json()["sites"] == rows
    assert client.get(url + "&period_max=0").json()["sites"] == [rows[0], rows[2]]


def test_legacy_import_distinguishes_absent_file_from_invalid_json(monkeypatch, tmp_path):
    path = tmp_path / "contributions.json"
    monkeypatch.setattr(contributions, "CONTRIBUTIONS_FILE", path)
    assert contributions.load_contributions() == []
    path.write_text("[", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        contributions.load_contributions()


def test_same_proposal_cannot_be_merged_under_different_uuid_spellings(monkeypatch):
    # PostgreSQL treats the two spellings as one UUID. Moving evidence to
    # itself then deleting the old evidence would remove every reference.
    load = MagicMock()
    monkeypatch.setattr(proposals, "_load", load)
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        proposals.same_as(SITE_ID, SITE_ID.upper(), user=SimpleNamespace(username="tester"), db=db)
    assert error.value.status_code == 422
    load.assert_not_called()
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"title": None},
        {"category": None},
        {"coordinates": None},
        {"period": None},
        {"coordinates": [-181, 0]},
        {"coordinates": [0, 91]},
        {"coordinates": [1]},
        {"coordinates": [0, 1, 2]},
        {"coordinates": [False, 1]},
        {"coordinates": ["0", 1]},
        {"title": "a" * 501},
        {"category": "a" * 101},
        {"period": "a" * 101},
        {"country": "a" * 101},
        {"description": "a" * 5001},
        {"sourceUrl": "a" * 2001},
        {"title": 7},
        {"title": "Changed", "source_id": "foreign"},
        {"country": "France", "location": "Germany"},
    ],
)
def test_bad_sparse_edits_are_rejected_before_the_snapshot(api, changes):
    client, db = api
    response = client.post("/batch-update", json=[{"id": SITE_ID, "changes": changes}])
    assert response.status_code == 422
    db.execute.assert_not_called()


def test_sparse_edit_cannot_replay_legacy_fields_in_the_same_request(api, monkeypatch):
    client, db = api
    monkeypatch.setattr(snapshot_service, "create_snapshot", MagicMock(return_value="snapshot"))
    monkeypatch.setattr(snapshot_service, "export_file_snapshot", MagicMock(return_value="file"))
    sparse = {"id": SITE_ID, "changes": {"title": "New"}}
    legacy = {
        "id": SITE_ID,
        "title": "Old",
        "coordinates": [1, 2],
        "category": "",
        "period": "Unknown",
    }
    for fields in [[{**legacy, **sparse}], [legacy, sparse]]:
        response = client.post("/batch-update", json=fields)
        assert response.status_code == 422
    db.execute.assert_not_called()


def test_sparse_edit_is_distinct_from_the_legacy_shape_and_only_writes_named_columns(
    api, monkeypatch
):
    client, db = api
    monkeypatch.setattr(snapshot_service, "create_snapshot", MagicMock(return_value="snapshot"))
    monkeypatch.setattr(snapshot_service, "export_file_snapshot", MagicMock(return_value="file"))
    sparse = {"id": SITE_ID, "changes": {"description": "New text"}}
    with pytest.raises(ValidationError):
        sites.BatchSiteUpdate.model_validate(sparse)
    response = client.post("/batch-update", json=[sparse])
    assert response.status_code == 200
    write = next(
        call for call in db.execute.call_args_list if "UPDATE unified_sites" in str(call.args[0])
    )
    assignments = str(write.args[0]).split("SET", 1)[1].split("WHERE", 1)[0]
    assert "description = :description" in assignments
    for untouched in ("name", "site_type", "country", "period", "geom", "lat", "lon", "source_url"):
        assert untouched not in assignments
    assert write.args[1]["description"] == "New text"
