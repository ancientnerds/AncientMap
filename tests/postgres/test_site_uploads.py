# SPDX-License-Identifier: AGPL-3.0-only
"""Site edits and uploads against a private PG16 schema with independently visible commits."""

from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.cardgame.models import CardStats
from api.routes import radar, sites
from api.services import snapshots
from api.services.jwt_auth import require_founder
from pipeline import database
from tests.postgres.test_api_jobs import _insert_site
from tests.postgres.test_api_jobs import site_db as site_db

pytestmark = pytest.mark.integration
FOUNDER = SimpleNamespace(username="tester")
SOURCE = "external"
SITE = {"name": "Gate (East)", "lat": 0, "lon": 1}
EDIT = {
    "title": "Gate (East)",
    "coordinates": [0, 1],
    "category": "Temple",
    "period": "500 BC - 1 AD",
}


@pytest.fixture
def upload_db(pg_engine, site_db, monkeypatch, tmp_path):
    """Reuse the snapshot tests' site table and two point constructor stand-ins."""
    database.Base.metadata.create_all(
        pg_engine,
        tables=[
            database.SiteContentLink.__table__,
            database.UnifiedSiteName.__table__,
            database.UserContribution.__table__,
            CardStats.__table__,
        ],
    )
    site_db.execute(text("CREATE EXTENSION unaccent"))
    # Only the foreign-key columns of these unrelated tables participate in replacement.
    for table in ("news_items", "site_likes", "site_bookmarks"):
        site_db.execute(text(f"CREATE TABLE {table} (site_id uuid)"))
    site_db.commit()
    monkeypatch.setattr(sites, "cache_delete_pattern", MagicMock())
    monkeypatch.setattr(radar, "cache_delete_pattern", MagicMock())
    monkeypatch.setattr(snapshots, "export_file_snapshot", MagicMock(return_value="file"))
    monkeypatch.setattr(sites, "STATIC_SITES_PATH", tmp_path / "dist.json")
    monkeypatch.setattr(sites, "PUBLIC_SITES_PATH", tmp_path / "public.json")
    return site_db


@pytest.fixture
def client(pg_engine, upload_db):
    app = FastAPI()
    app.include_router(sites.router)

    def db():
        with Session(pg_engine) as session:
            yield session

    app.dependency_overrides[database.get_db] = db
    app.dependency_overrides[require_founder] = lambda: FOUNDER
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _seed(db, name="Old", source=SOURCE):
    sid = _insert_site(db, name, source)
    db.commit()
    return sid


def _upload(client, *rows, replace=False, snapshot=True):
    payload = {"sites": list(rows), "target_source": SOURCE}
    if not replace:
        payload["create_snapshot"] = snapshot
    return client.post("/replace-source" if replace else "/batch-upload", json=payload)


@pytest.mark.parametrize("route", ["create?source_id=lyra", "create", "export"])
def test_snapshot_is_committed_before_success(client, upload_db, route):
    _seed(upload_db, source="lyra")
    response = client.post(f"/snapshots/{route}")
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["row_count"] == 1
    assert (
        upload_db.scalar(text("SELECT snapshot_id::text FROM snapshot_rows"))
        == snapshot["snapshot_id"]
    )


@pytest.mark.parametrize("action", ["preview", "restore"])
def test_incomplete_snapshot_is_a_conflict(client, upload_db, action):
    _seed(upload_db, source="lyra")
    other = _seed(upload_db, name="Other", source="lyra")
    snapshot = snapshots.create_manual_snapshot(upload_db, "lyra", "tester", "full")
    upload_db.execute(text("DELETE FROM snapshot_rows WHERE site_id=:id"), {"id": other})
    upload_db.commit()
    route = f"/snapshots/{snapshot['snapshot_id']}/{action}"
    response = client.get(route) if action == "preview" else client.post(route)
    assert response.status_code == 409
    assert "incomplete" in response.json()["detail"].lower()
    assert upload_db.scalar(text("SELECT count(*) FROM unified_sites")) == 2


def test_requested_snapshot_failure_cannot_turn_into_an_unsnapshotted_write(
    client, upload_db, monkeypatch
):
    sid = _seed(upload_db)
    monkeypatch.setattr(
        snapshots, "create_snapshot", MagicMock(side_effect=RuntimeError("test failure"))
    )
    response = _upload(client, {"existing_id": sid, "name": "Rename"}, SITE)
    assert response.status_code == 500
    assert "snapshot" in response.json()["detail"].lower()
    assert "test failure" not in response.text
    assert upload_db.scalars(text("SELECT name FROM unified_sites")).all() == ["Old"]


@pytest.mark.parametrize("kind", ["batch-update", "batch-upload", "no-snapshot"])
def test_one_missing_update_target_cancels_the_batch(client, upload_db, kind):
    ids = [_seed(upload_db), str(uuid4())]
    if kind == "batch-update":
        response = client.post("/batch-update", json=[{"id": sid, **EDIT} for sid in ids])
    else:
        response = _upload(
            client,
            *({"existing_id": sid, "name": "Rename"} for sid in ids),
            SITE,
            snapshot=kind != "no-snapshot",
        )
    assert response.status_code == 409
    assert upload_db.scalars(text("SELECT name FROM unified_sites")).all() == ["Old"]
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0


@pytest.mark.parametrize("kind", ["hero", "links"])
def test_failed_enrichment_never_reports_success(client, upload_db, kind):
    sid = _seed(upload_db)
    if kind == "hero":
        upload_db.execute(text("ALTER TABLE wiki_images ADD CHECK (original_url <> 'bad')"))
        details = {"hero_url": "bad"}
    else:
        upload_db.execute(text("ALTER TABLE site_content_links ADD CHECK (content_url <> 'bad')"))
        details = {"reference_links": [{"url": "bad"}]}
    upload_db.commit()
    response = _upload(client, {"existing_id": sid, "name": "Changed", **details})
    assert response.status_code == 500
    assert "INSERT" not in response.text
    assert upload_db.scalar(text("SELECT name FROM unified_sites")) == "Old"
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0
    sites.cache_delete_pattern.assert_not_called()


def test_upload_writes_a_real_hero_and_preserves_a_hidden_image(client, upload_db):
    sid = _seed(upload_db)
    upload_db.add(
        database.WikiImage(
            site_id=sid, original_url="hidden", filename="hidden.jpg", is_excluded=True
        )
    )
    upload_db.commit()
    response = _upload(client, {"existing_id": sid, "hero_url": "hero"})
    assert response.status_code == 200
    assert upload_db.scalar(text("SELECT original_url FROM wiki_images WHERE is_hero")) == "hero"
    response = _upload(client, {"existing_id": sid, "hero_url": "hidden"})
    assert response.status_code == 409
    assert upload_db.scalar(text("SELECT original_url FROM wiki_images WHERE is_hero")) == "hero"


@pytest.mark.parametrize("replace", [False, True])
def test_uploaded_sites_have_real_key_and_link_counts(client, upload_db, replace):
    links = [{"url": "one"}, {"url": "two"}, {"url": "three"}]
    response = _upload(
        client,
        {**SITE, "reference_links": links},
        {**SITE, "name": "Second"},
        replace=replace,
    )
    assert response.status_code == 200, response.text
    assert response.json()["inserted"] == 2
    assert (
        response.json()["reflinks_written"]
        == upload_db.scalar(text("SELECT count(*) FROM site_content_links"))
        == 3
    )
    assert (
        upload_db.scalar(
            text("SELECT name_normalized FROM unified_sites WHERE lat = 0 AND name LIKE 'Gate%'")
        )
        == "gate (east)"
    )


@pytest.mark.parametrize("kind", ["popup", "batch-update", "upload"])
def test_rename_rekeys_with_the_postgres_expression(client, upload_db, kind):
    sid = _seed(upload_db)
    if kind == "popup":
        response = client.put(f"/{sid}", json=EDIT)
    elif kind == "batch-update":
        response = client.post("/batch-update", json=[{"id": sid, **EDIT}])
    else:
        response = _upload(client, {"existing_id": sid, **SITE})
    assert response.status_code == 200, response.text
    assert upload_db.scalar(text("SELECT name_normalized FROM unified_sites")) == "gate (east)"


def _suppress_write(db, operation):
    db.execute(
        text(
            "CREATE FUNCTION suppress() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NULL; END'"
        )
    )
    db.execute(
        text(
            f"CREATE TRIGGER suppress BEFORE {operation} ON unified_sites FOR EACH ROW EXECUTE FUNCTION suppress()"
        )
    )
    db.commit()


@pytest.mark.parametrize("operation", ["DELETE", "INSERT"])
def test_replacement_row_count_mismatch_rolls_back_but_retains_first_snapshot(
    client, upload_db, operation
):
    sid = _seed(upload_db)
    upload_db.add(database.UnifiedSiteName(site_id=sid, name="Alias", name_normalized="alias"))
    upload_db.commit()
    _suppress_write(upload_db, operation)
    response = _upload(client, SITE, replace=True)
    assert response.status_code == 409
    assert upload_db.scalars(text("SELECT name FROM unified_sites")).all() == ["Old"]
    assert upload_db.scalar(text("SELECT name FROM unified_site_names")) == "Alias"
    assert upload_db.scalar(text("SELECT site_id::text FROM snapshot_rows")) == sid


def test_reference_import_retains_successes_on_either_side_of_a_bad_row(client, upload_db):
    sid = _seed(upload_db)
    row = {"site_id": sid, "content_url": "example"}
    response = client.post(
        "/reference-links/import",
        json=[
            {**row, "content_id": "first"},
            {**row, "content_id": "bad", "site_id": str(uuid4())},
            {**row, "content_id": "last"},
        ],
    )
    assert response.json() == {"inserted": 2, "skipped": 1}
    assert sorted(upload_db.scalars(text("SELECT content_id FROM site_content_links"))) == [
        "first",
        "last",
    ]


@pytest.mark.parametrize("kind", ["popup", "batch-update", "upload", "replace"])
def test_values_wider_than_the_country_column_are_request_errors(client, upload_db, kind):
    sid = _seed(upload_db)
    country = "a" * 101
    if kind == "popup":
        response = client.put(f"/{sid}", json={**EDIT, "location": country})
    elif kind == "batch-update":
        response = client.post("/batch-update", json=[{"id": sid, **EDIT, "country": country}])
    else:
        response = _upload(client, {**SITE, "country": country}, replace=kind == "replace")
    assert response.status_code == 422
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0


@pytest.mark.parametrize("fields", [{"lat": 91}, {"lon": -181}, {"card_description": "x" * 201}])
def test_upload_invalid_fields_do_not_start_a_replacement(client, upload_db, fields):
    _seed(upload_db)
    response = _upload(client, {**SITE, **fields}, replace=True)
    assert response.status_code == 422
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0


@pytest.mark.parametrize("kind", ["popup", "batch-update"])
def test_bad_editor_coordinates_do_not_change_the_site(client, upload_db, kind):
    sid = _seed(upload_db)
    edit = {**EDIT, "coordinates": [-181, 0]}
    if kind == "popup":
        response = client.put(f"/{sid}", json=edit)
    else:
        response = client.post("/batch-update", json=[{"id": sid, **edit}])
    assert response.status_code == 422
    assert upload_db.scalar(text("SELECT name FROM unified_sites")) == "Old"


def test_merge_keeps_alias_disambiguation_in_the_key(upload_db):
    upload_db.execute(
        text("""
        CREATE TABLE site_proposals (id uuid, contribution_id uuid, status text, reviewed_by text,
            reviewed_at timestamp, updated_at timestamp, promoted_site_id uuid, merged_into_site_id uuid)
    """)
    )
    upload_db.execute(text("CREATE TABLE site_proposal_evidence (id integer, proposal_id uuid)"))
    upload_db.execute(
        text("CREATE TABLE radar_location_holds (contribution_id uuid, resolved_at timestamp)")
    )
    sid = _seed(upload_db)
    candidate = database.UserContribution(
        name="Gate (East)", corrected_name="Gate (West)", enrichment_status="enriched"
    )
    upload_db.add(candidate)
    upload_db.commit()
    cid = str(candidate.id)
    version = upload_db.execute(text(radar.LOCK_CANDIDATE), {"id": cid}).one().review_version
    radar.merge_into_site(cid, radar.MergeRequest(site_id=sid), FOUNDER, upload_db, version)
    assert sorted(upload_db.scalars(text("SELECT name_normalized FROM unified_site_names"))) == [
        "gate (east)",
        "gate (west)",
    ]


def test_suppressed_single_delete_does_not_confirm_a_deletion(client, upload_db):
    sid = _seed(upload_db)
    _suppress_write(upload_db, "DELETE")
    response = client.delete(f"/{sid}")
    assert response.status_code == 409
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0
    assert upload_db.scalar(text("SELECT id::text FROM unified_sites")) == sid


def test_suppressed_batch_edit_does_not_confirm_an_update(client, upload_db):
    sid = _seed(upload_db)
    _suppress_write(upload_db, "UPDATE")
    response = client.post("/batch-update", json=[{"id": sid, **EDIT}])
    assert response.status_code == 409
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0
    assert upload_db.scalar(text("SELECT name FROM unified_sites")) == "Old"


def test_batch_edit_file_failure_does_not_commit_a_hidden_change(client, upload_db):
    sid = _seed(upload_db)
    snapshots.export_file_snapshot.side_effect = OSError("no space")
    response = client.post("/batch-update", json=[{"id": sid, **EDIT}])
    assert response.status_code == 500
    assert upload_db.scalar(text("SELECT name FROM unified_sites")) == "Old"
    assert upload_db.scalar(text("SELECT count(*) FROM db_snapshots")) == 0


def test_batch_upload_does_not_ignore_a_missing_snapshot_id(client, upload_db, monkeypatch):
    sid = _seed(upload_db)
    monkeypatch.setattr(snapshots, "create_snapshot", MagicMock(return_value=None))
    response = _upload(client, {"existing_id": sid, "name": "New"})
    assert response.status_code == 500
    assert upload_db.scalar(text("SELECT name FROM unified_sites")) == "Old"


def test_replace_conflict_keeps_previous_site_and_does_not_echo_sql(client, upload_db):
    _seed(upload_db)
    sid = _seed(upload_db, name="Protected", source="lyra")
    response = _upload(client, {**SITE, "existing_id": sid}, replace=True)
    assert response.status_code == 500
    assert "INSERT" not in response.text and sid not in response.text
    assert sorted(upload_db.scalars(text("SELECT name FROM unified_sites"))) == ["Old", "Protected"]


def test_reference_import_counts_missing_metadata_as_skipped(client, upload_db):
    sid = _seed(upload_db)
    row = {"site_id": sid, "content_url": "example"}
    response = client.post(
        "/reference-links/import",
        json=[
            {**row, "content_id": "first"},
            {**row, "content_id": "bad", "link_metadata": "{"},
            {**row, "content_id": "last"},
        ],
    )
    assert response.status_code == 200
    assert response.json() == {"inserted": 2, "skipped": 1}
    assert sorted(upload_db.scalars(text("SELECT content_id FROM site_content_links"))) == [
        "first",
        "last",
    ]


def test_replacement_does_not_hide_added_site_ids_in_a_count(client, upload_db, monkeypatch):
    old_site = _seed(upload_db)
    new_site = str(uuid4())
    create_snapshot = snapshots.create_snapshot

    def swapped_site(*args, **kwargs):
        snapshot_id = create_snapshot(*args, **kwargs)
        # Simulate another writer swapping a source row after it was snapshotted.
        upload_db.execute(text("DELETE FROM unified_sites WHERE id=:id"), {"id": old_site})
        upload_db.execute(
            text("""
            INSERT INTO unified_sites (id, name, source_id, source_record_id, lat, lon)
            VALUES (:id, 'New arrival', :source, :id, 1, 2)
        """),
            {"id": new_site, "source": SOURCE},
        )
        upload_db.commit()
        return snapshot_id

    monkeypatch.setattr(snapshots, "create_snapshot", swapped_site)
    response = _upload(client, SITE, replace=True)
    assert response.status_code == 409
    assert upload_db.scalar(text("SELECT id::text FROM unified_sites")) == new_site
    assert upload_db.scalar(text("SELECT site_id::text FROM snapshot_rows")) == old_site


def test_restore_all_uploads_preserves_null_raw_data(client, upload_db):
    sid = _seed(upload_db)
    snapshots.create_snapshot(upload_db, [sid], "tester", "before edit", "upload", SOURCE)
    upload_db.execute(text("UPDATE unified_sites SET raw_data='{}'::jsonb"))
    upload_db.commit()
    response = client.post("/snapshots/restore-all-uploads")
    assert response.status_code == 200
    assert upload_db.scalar(text("SELECT raw_data IS NULL FROM unified_sites"))


def test_upload_treats_legacy_json_null_as_absent_metadata(client, upload_db):
    sid = _seed(upload_db)
    upload_db.execute(text("UPDATE unified_sites SET raw_data='null'::jsonb"))
    upload_db.commit()
    citations = [{"n": 1, "url": "https://example.invalid"}]
    response = _upload(client, {"existing_id": sid, "description_citations": citations})
    assert response.status_code == 200
    assert upload_db.scalar(text("SELECT raw_data FROM unified_sites")) == {
        "description_citations": citations
    }


def test_source_longer_than_the_storage_limit_is_rejected(client, upload_db):
    response = client.post("/batch-upload", json={"sites": [SITE], "target_source": "a" * 51})
    assert response.status_code == 422
    assert upload_db.scalar(text("SELECT count(*) FROM unified_sites")) == 0


@pytest.mark.parametrize("links", [[{}], [{"url": "   "}], [{"url": str(i)} for i in range(6)]])
def test_invalid_links_are_reported_before_any_sites_are_written(client, upload_db, links):
    response = _upload(client, {**SITE, "reference_links": links})
    assert response.status_code == 422
    assert upload_db.scalar(text("SELECT count(*) FROM unified_sites")) == 0


@pytest.mark.parametrize("failure", ["missing_snapshot_row", "suppressed_update"])
def test_incomplete_upload_restore_rolls_back_all_changes(client, upload_db, failure):
    ids = [_seed(upload_db), _seed(upload_db, name="Second")]
    snapshots.create_snapshot(upload_db, ids, "tester", "before edit", "upload", SOURCE)
    upload_db.execute(text("UPDATE unified_sites SET name='Updated'"))
    if failure == "missing_snapshot_row":
        upload_db.execute(text("DELETE FROM snapshot_rows WHERE site_id=:id"), {"id": ids[-1]})
    else:
        _suppress_write(upload_db, "UPDATE")
    upload_db.commit()
    response = client.post("/snapshots/restore-all-uploads")
    assert response.status_code == 409
    assert upload_db.scalars(text("SELECT name FROM unified_sites")).all() == ["Updated", "Updated"]


def test_upload_restore_leaves_newer_spoken_name_and_parent_alone(client, upload_db):
    sid = _seed(upload_db)
    old_parent = _seed(upload_db, name="Old parent")
    new_parent = _seed(upload_db, name="New parent")
    upload_db.execute(
        text(
            "UPDATE unified_sites SET spoken_name='Original', parent_site_id=:parent WHERE id=:id"
        ),
        {"parent": old_parent, "id": sid},
    )
    snapshots.create_snapshot(upload_db, [sid], "tester", "before edit", "upload", SOURCE)
    upload_db.execute(
        text("""
            UPDATE unified_sites SET name='Changed', spoken_name='Different', parent_site_id=:parent
            WHERE id=:id
        """),
        {"parent": new_parent, "id": sid},
    )
    upload_db.commit()
    response = client.post("/snapshots/restore-all-uploads")
    assert response.status_code == 200
    # D23 gives these two fields their own journal. Regular site fields still revert.
    row = upload_db.execute(
        text("SELECT name, spoken_name, parent_site_id::text FROM unified_sites WHERE id=:id"),
        {"id": sid},
    ).one()
    assert tuple(row) == ("Old", "Different", new_parent)


@pytest.mark.parametrize("replace", [False, True])
def test_full_payload_preserves_its_linked_fields_and_zero_confidence(client, upload_db, replace):
    citations = [{"n": 1, "url": "https://example.invalid"}]
    hero = "https://example.invalid/picture.jpg"
    response = _upload(
        client,
        {
            **SITE,
            "card_description": "Old site",
            "confidence_score": 0,
            "description_citations": citations,
            "hero_url": hero,
            "hero_attribution_url": "owner",
        },
        replace=replace,
    )
    assert response.status_code == 200
    assert response.json()["citations_written"] == 1
    assert upload_db.scalar(text("SELECT raw_data FROM unified_sites")) == {
        "description_citations": citations
    }
    assert tuple(
        upload_db.execute(text("SELECT card_description, confidence_score FROM card_stats")).one()
    ) == ("Old site", 0)
    assert tuple(
        upload_db.execute(
            text("SELECT original_url, commons_page_url FROM wiki_images WHERE is_hero")
        ).one()
    ) == (hero, "owner")


@pytest.mark.parametrize("source", [SOURCE, "ancient_nerds"])
def test_replacing_a_source_deletes_its_image_rows_and_a_curated_source_keeps_them(
    client, upload_db, source
):
    sid = _seed(upload_db, source=source)
    upload_db.add(database.WikiImage(site_id=sid, original_url="gate", filename="gate.jpg"))
    upload_db.commit()
    response = client.post("/replace-source", json={"sites": [SITE], "target_source": source})
    curated = source == "ancient_nerds"
    assert response.status_code == (400 if curated else 200), response.text
    assert upload_db.scalar(text("SELECT count(*) FROM wiki_images")) == (1 if curated else 0)
