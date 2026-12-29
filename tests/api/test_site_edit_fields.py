# SPDX-License-Identifier: AGPL-3.0-only
"""Verify the stored year, country and geometry in the SQL sent by the site editors."""

import asyncio
import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, text

from api.routes import radar, sites, sources
from api.services import snapshots
from pipeline.utils.text import PERIOD_BUCKETS, bucket_edge, categorize_period


def test_source_periods_use_every_canonical_band_and_only_null_is_unknown(monkeypatch):
    monkeypatch.setattr(sources, "cache_get", lambda key: None)
    monkeypatch.setattr(sources, "cache_set", lambda *args, **kwargs: None)
    years = [None, -2000000, 0, 2000000, *(lo for _, lo, _ in PERIOD_BUCKETS)]
    with create_engine("sqlite://").connect() as db:
        db.execute(
            text("CREATE TABLE unified_sites (source_id, site_type, scope_status, period_start)")
        )
        db.execute(
            text("INSERT INTO unified_sites VALUES ('test', NULL, NULL, :year)"),
            [{"year": year} for year in years],
        )
        response = asyncio.run(sources.get_source_detail("test", db))
    assert response["periods"] == Counter(categorize_period(year) or "Unknown" for year in years)


@pytest.fixture
def editor(monkeypatch, tmp_path):
    """Run the actual field assignments against one in-memory row, no real snapshots.

    Adapt the text cast and stub PostGIS and the PostgreSQL unaccent key.
    No locking or transaction behavior is tested here.
    """
    path = tmp_path / "index.json"
    path.write_text(
        json.dumps({"sites": [{"i": "id", "n": "Old", "c": "Old", "p": [-312, -4]}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(sites, "PUBLIC_SITES_PATH", path)
    monkeypatch.setattr(sites, "STATIC_SITES_PATH", tmp_path / "absent.json")
    monkeypatch.setattr(sites, "cache_delete_pattern", MagicMock())
    monkeypatch.setattr(sites, "site_key_sql", lambda expr: expr)
    # PostgreSQL JSON. tests/postgres/test_edit_citations.py runs the real expression.
    monkeypatch.setattr(sites, "_EDIT_CITATIONS_SQL", "raw_data")
    monkeypatch.setattr(snapshots, "create_snapshot", MagicMock(return_value="snapshot"))
    monkeypatch.setattr(snapshots, "export_file_snapshot", MagicMock(return_value="file"))
    with create_engine("sqlite://").connect() as conn:
        conn.connection.create_function("NOW", 0, lambda: "today")
        conn.connection.create_function("ST_MakePoint", 2, lambda lon, lat: f"{lon},{lat}")
        conn.connection.create_function("ST_SetSRID", 2, lambda point, srid: point)
        conn.execute(
            text("""
            CREATE TABLE unified_sites (
                id, source_id, name, name_normalized, description, lat, lon, geom, site_type, period_name,
                period_start, period_end, country, source_url, thumbnail_url, edited_by,
                updated_at, last_audited, raw_data
            )
        """)
        )
        conn.execute(
            text("""
            INSERT INTO unified_sites
                (id, source_id, lat, lon, geom, country, period_name, period_start, period_end)
            VALUES ('id', 'test', 12.0, 3.0, '3.0,12.0', 'Old', '500 BC - 1 AD', -312, -4)
        """)
        )
        conn.execute(
            text("""
            CREATE TABLE user_contributions (
                id, promoted_site_id, corrected_name, description, lat, lon, site_type, country,
                period_name, period_start, period_end, thumbnail_url, wikipedia_url
            )
        """)
        )
        conn.execute(text("INSERT INTO user_contributions (id, promoted_site_id) VALUES (1, 'id')"))

        def execute(statement, params):
            return conn.execute(text(str(statement).replace("::text", "")), params)

        user = SimpleNamespace(username="tester")
        db = MagicMock()
        db.execute.side_effect = execute
        yield conn, user, db, path


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("old_label", ["500 BC - 1 AD", None, "HR"])
def test_unchanged_display_period_preserves_exact_year(editor, batch, old_label):
    conn, user, db, _ = editor
    conn.execute(text("UPDATE unified_sites SET period_name = :label"), {"label": old_label})
    values = {
        "title": "New",
        "coordinates": [0, 1],
        "category": "Temple",
        "period": old_label or "500 BC - 1 AD",
    }
    if batch:
        sites.batch_update_sites([sites.BatchSiteUpdate(id="id", **values)], user, db)
    else:
        sites.update_site("id", sites.SiteUpdateRequest(**values), user, db)
    row = conn.execute(text("SELECT period_start, country FROM unified_sites")).one()
    assert tuple(row) == (-312, "Old")


def test_location_and_year_sync_to_site_radar_and_static_index(editor):
    conn, user, db, path = editor
    value = sites.SiteUpdateRequest(
        title="New",
        coordinates=[0, 1],
        category="Temple",
        period="500 BC - 1 AD",
        location="France",
    )
    sites.update_site("id", value, user, db)
    assert tuple(conn.execute(text("SELECT country, period_start FROM unified_sites")).one()) == (
        "France",
        -312,
    )
    assert tuple(
        conn.execute(text("SELECT country, period_start FROM user_contributions")).one()
    ) == ("France", -312)
    item = json.loads(path.read_text(encoding="utf-8"))["sites"][0]
    assert item["c"] == "France" and item["p"] == [-312, -4]


def test_changed_band_uses_its_edge(editor):
    conn, user, db, _ = editor
    value = sites.SiteUpdateRequest(
        title="New", coordinates=[0, 1], category="Temple", period="< 4500 BC"
    )
    sites.update_site("id", value, user, db)
    assert conn.execute(text("SELECT period_start FROM unified_sites")).scalar_one() == bucket_edge(
        value.period
    )


def test_explicit_null_country_can_still_clear_a_batch_field(editor):
    conn, user, db, _ = editor
    update = sites.BatchSiteUpdate(
        id="id",
        title="New",
        coordinates=[0, 1],
        category="Temple",
        period="500 BC - 1 AD",
        country=None,
    )
    sites.batch_update_sites([update], user, db)
    assert conn.execute(text("SELECT country FROM unified_sites")).scalar_one() is None


def test_cleared_fields_are_removed_from_static_index(editor):
    _, user, db, path = editor
    item = {"i": "id", "n": "Old", "d": "Old", "u": "https://example.org"}
    path.write_text(json.dumps({"sites": [item]}), encoding="utf-8")
    update = sites.SiteUpdateRequest(
        title="New",
        coordinates=[0, 1],
        category="Temple",
        period="500 BC - 1 AD",
        sourceUrl="",
        description="",
    )
    sites.update_site("id", update, user, db)
    item = json.loads(path.read_text(encoding="utf-8"))["sites"][0]
    assert "d" not in item and "u" not in item


def test_public_map_uses_approved_values_even_when_null(monkeypatch):
    monkeypatch.setattr(radar, "cache_get", lambda key: None)
    monkeypatch.setattr(radar, "cache_set", MagicMock())
    monkeypatch.setattr(radar, "current_revision", lambda db: "1")
    monkeypatch.setattr(radar, "_prepare_radar_read", MagicMock())
    monkeypatch.setattr(radar, "_score_sql", lambda alias: "100")
    with create_engine("sqlite://").connect() as conn:
        conn.execute(
            text("""
            CREATE TABLE user_contributions (
                id, source, corrected_name, name, enrichment_status, country, site_type, period_name,
                period_start, lat, lon, description, wikipedia_url, thumbnail_url, wikidata_id,
                mention_count, promoted_site_id, status)
        """)
        )
        conn.execute(
            text("""
            INSERT INTO user_contributions
                (id, source, name, enrichment_status, description, thumbnail_url, promoted_site_id)
            VALUES (1, 'lyra', 'Draft', 'promoted', 'draft text', 'draft image', 2)
        """)
        )
        conn.execute(
            text("""
            CREATE TABLE radar_visible_sites (
                id, name, country, site_type, period_name, period_start, lat, lon, description, thumbnail_url)
        """)
        )
        conn.execute(
            text("INSERT INTO radar_visible_sites (id, name, lat, lon) VALUES (2, 'Public', 0, 3)")
        )
        conn.execute(text("CREATE TABLE radar_location_holds (contribution_id, resolved_at)"))
        conn.execute(text("CREATE TABLE site_proposals (contribution_id, status)"))
        db = MagicMock()

        def execute(statement):
            sql = str(statement).replace("::text", "").replace("SELECT FROM", "SELECT 1 FROM")
            return conn.execute(text(sql))

        db.execute.side_effect = execute
        [pin] = radar.get_radar_map_data(db)
        assert pin["display_name"] == "Public" and pin["lat"] == 0
        assert pin["description"] is None and pin["thumbnail_url"] is None


@pytest.mark.parametrize("year,expected", [(None, -312), (0, 0)])
def test_upload_prefers_explicit_date_and_keeps_old_year_when_only_band_is_repeated(
    editor, year, expected
):
    conn, user, db, _ = editor
    site_id = "00000000-0000-0000-0000-000000000001"
    conn.execute(text("UPDATE unified_sites SET id = :id"), {"id": site_id})
    row = sites.ParsedSitePayload(
        existing_id=site_id, period_name="500 BC - 1 AD", period_start=year, lat=0
    )
    body = sites.BatchUploadRequest(sites=[row], target_source="test", create_snapshot=False)
    sites.batch_upload_sites(body, user, db)
    result = conn.execute(text("SELECT period_start, lat, lon, geom FROM unified_sites")).one()
    assert tuple(result) == (expected, 0, 3, "3.0,0.0")
