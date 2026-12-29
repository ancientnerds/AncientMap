# SPDX-License-Identifier: AGPL-3.0-only
"""Sparse site edits on the private PostgreSQL 16 fixture.

The site_db point constructors only record [longitude, latitude] as an array.
These tests check coordinate order, preservation and writes, not PostGIS itself.
"""

from uuid import uuid4

import pytest
from sqlalchemy import text

from api.services import snapshots
from pipeline import database
from pipeline.normalizers.site_type import normalize_site_type
from pipeline.utils.text import bucket_edge
from tests.postgres.test_site_uploads import EDIT, _seed
from tests.postgres.test_site_uploads import client as client
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration


def _current_site(db):
    sid = _seed(db)
    # A display label would lose the year. Rebuilding the point or deriving the
    # type from the historical UI would change an unrelated field.
    db.execute(
        text("""
            UPDATE unified_sites SET name_normalized='retained key',
                site_type='Legacy spelling', description='More recent description',
                source_url='https://example.invalid/new', country='Senegal',
                period_start=-317, period_end=-105, period_name=NULL,
                lat=12.345678901, lon=0, geom=NULL
        """)
    )
    db.add(database.UserContribution(name="Submitted", promoted_site_id=sid))
    db.commit()
    return sid


def _stored(db):
    return dict(
        db.execute(
            text("""
        SELECT name, name_normalized, description, site_type, country, source_url,
               period_start, period_end, period_name, lat, lon, geom
        FROM unified_sites
    """)
        )
        .mappings()
        .one()
    )


def test_title_only_changes_current_name_without_replaying_historical_fields(client, upload_db):
    sid = _current_site(upload_db)
    before = _stored(upload_db)
    title = "Gate (East)"
    response = client.post("/batch-update", json=[{"id": sid, "changes": {"title": title}}])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["updated"] == result["synced_radar"] == 1
    assert result["file_snapshot"] == "file"
    saved = upload_db.scalar(
        text("SELECT old_data FROM snapshot_rows WHERE snapshot_id=:id"),
        {"id": result["snapshot_id"]},
    )
    assert saved["name"] == before["name"] and saved["country"] == before["country"]
    assert _stored(upload_db) == {**before, "name": title, "name_normalized": "gate (east)"}
    radar = upload_db.execute(
        text("""
        SELECT corrected_name, description, period_start, country, lon FROM user_contributions
    """)
    ).one()
    assert tuple(radar) == (title, before["description"], -317, "Senegal", 0)


def test_only_supplied_nullable_fields_clear_and_other_fields_stay_unchanged(client, upload_db):
    sid = _current_site(upload_db)
    before = _stored(upload_db)
    changes = {"description": None, "sourceUrl": None, "country": None}
    response = client.post("/batch-update", json=[{"id": sid, "changes": changes}])
    assert response.status_code == 200, response.text
    assert _stored(upload_db) == {
        **before,
        "description": None,
        "source_url": None,
        "country": None,
    }


def test_only_changed_type_period_and_coordinates_are_normalized(client, upload_db):
    sid = _current_site(upload_db)
    before = _stored(upload_db)
    changes = {"category": "Temple", "period": "< 4500 BC", "coordinates": [15, 0]}
    response = client.post("/batch-update", json=[{"id": sid, "changes": changes}])
    assert response.status_code == 200, response.text
    assert _stored(upload_db) == {
        **before,
        "site_type": normalize_site_type(changes["category"]),
        "period_name": changes["period"],
        "period_start": bucket_edge(changes["period"]),
        "lon": 15,
        "lat": 0,
        "geom": [15, 0],
    }


def test_nonempty_optional_values_and_same_band_preserve_the_precise_year(client, upload_db):
    sid = _current_site(upload_db)
    before = _stored(upload_db)
    changes = {
        "description": "Revised",
        "sourceUrl": "https://example.invalid/correction",
        "country": "Egypt",
        "period": "500 BC - 1 AD",
    }
    response = client.post("/batch-update", json=[{"id": sid, "changes": changes}])
    assert response.status_code == 200, response.text
    assert _stored(upload_db) == {
        **before,
        "description": "Revised",
        "source_url": changes["sourceUrl"],
        "country": "Egypt",
        "period_name": changes["period"],
    }


@pytest.mark.parametrize("failure", ["missing", "export"])
def test_failed_sparse_batch_rolls_back_the_database_snapshot_and_radar(client, upload_db, failure):
    sid = _current_site(upload_db)
    before = _stored(upload_db)
    edits = [{"id": sid, "changes": {"title": "Changed"}}]
    if failure == "missing":
        edits.append({"id": str(uuid4()), "changes": {"country": "France"}})
    else:
        snapshots.export_file_snapshot.side_effect = OSError("no space")
    response = client.post("/batch-update", json=edits)
    assert response.status_code == (409 if failure == "missing" else 500)
    assert _stored(upload_db) == before
    assert upload_db.scalar(text("SELECT COUNT(*) FROM db_snapshots")) == 0
    assert upload_db.scalar(text("SELECT corrected_name FROM user_contributions")) is None


def test_full_legacy_batch_keeps_its_existing_semantics(client, upload_db):
    sid = _current_site(upload_db)
    response = client.post("/batch-update", json=[{"id": sid, **EDIT}])
    assert response.status_code == 200, response.text
    row = _stored(upload_db)
    assert row["name"] == EDIT["title"] and row["geom"] == EDIT["coordinates"]
    assert row["country"] == "Senegal" and row["period_start"] == -317
    assert row["description"] is None and row["source_url"] is None
