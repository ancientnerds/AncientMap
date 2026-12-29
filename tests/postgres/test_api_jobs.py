# SPDX-License-Identifier: AGPL-3.0-only
"""API job locks, restore boundaries and image exclusion on private PostgreSQL."""

from __future__ import annotations

import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import ARRAY, Column, Float, MetaData, Table, text
from sqlalchemy.orm import Session, sessionmaker

from api.routes import wiki_images
from api.services import background_jobs, snapshots
from pipeline import database
from pipeline.utils import job_locks

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("failure", ["thread", "thread.start", "hostname"])
def test_job_setup_failure_releases_the_session_lock(pg_engine, monkeypatch, failure):
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE pipeline_heartbeats (
                pipeline_name text PRIMARY KEY, last_heartbeat timestamp,
                status text, last_error text, step_data jsonb
            )
        """)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    monkeypatch.setattr(job_locks, "engine", pg_engine)
    name = f"fixture-{uuid4()}"
    lock = job_locks.InstanceLock(name)
    target = {
        "thread": "threading.Thread",
        "thread.start": "threading.Thread.start",
        "hostname": "socket.gethostname",
    }[failure]
    with (
        patch(target, side_effect=RuntimeError("unavailable")),
        pytest.raises(RuntimeError, match="unavailable"),
    ):
        background_jobs.start_job(name, dict, lock)
    with Session(pg_engine) as reader:
        held = background_jobs.lock_is_held(reader, name)
        if held:
            lock.release()
        assert not held
        status = background_jobs.read_status(reader, name)
        if failure != "hostname":
            assert status["state"] == "error"
            assert status["error"] == "RuntimeError: unavailable"
            assert status["finished_at"] >= status["started_at"]
        assert background_jobs.run_job(name, dict)
        assert background_jobs.read_status(reader, name)["state"] == "ok"


@pytest.fixture
def site_db(pg_engine, monkeypatch):
    # This cluster has no PostGIS. Only the two point constructors are stand-ins.
    sites = Table(
        "unified_sites",
        MetaData(),
        *[
            Column(
                col.name,
                ARRAY(Float) if col.name == "geom" else col.type,
                primary_key=col.primary_key,
                nullable=col.nullable,
                server_default=col.server_default.arg if col.server_default else None,
            )
            for col in database.UnifiedSite.__table__.columns
        ],
    )
    sites.create(pg_engine)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION st_makepoint(double precision, double precision)
            RETURNS double precision[] LANGUAGE SQL STRICT AS 'SELECT ARRAY[$1,$2]'
        """)
        conn.exec_driver_sql("""
            CREATE FUNCTION st_setsrid(double precision[], integer)
            RETURNS double precision[] LANGUAGE SQL STRICT AS 'SELECT $1'
        """)
    database.Base.metadata.create_all(
        pg_engine,
        tables=[
            database.DbSnapshot.__table__,
            database.SnapshotRow.__table__,
            database.WikiImage.__table__,
        ],
    )
    monkeypatch.setattr(snapshots, "cache_delete_pattern", lambda pattern: 0)
    monkeypatch.setattr(wiki_images, "cache_delete_pattern", lambda pattern: 0)
    with Session(pg_engine) as session:
        yield session


def _insert_site(db, name, source="ancient_nerds", thumbnail=None):
    sid = str(uuid4())
    db.execute(
        text("""
            INSERT INTO unified_sites (id, name, source_id, source_record_id, lat, lon, thumbnail_url)
            VALUES (:id, :name, :source, :id, 1, 2, :thumbnail)
        """),
        {"id": sid, "name": name, "source": source, "thumbnail": thumbnail},
    )
    return sid


@pytest.mark.parametrize("kind", ["manual", "unified", "edit"])
def test_preview_lists_only_the_sites_the_restore_will_remove(site_db, kind):
    original = _insert_site(site_db, "Gate")
    snap = snapshots.create_snapshot(
        site_db,
        [original],
        "tester",
        "before additions",
        "edit" if kind == "edit" else "manual",
        None if kind == "unified" else "ancient_nerds",
    )
    tower = _insert_site(site_db, "Tower")
    arch = _insert_site(site_db, "Arch", "lyra")
    external = _insert_site(site_db, "Pillar", "wikidata")
    site_db.commit()
    before = snapshots.preview_snapshot(site_db, snap)
    result = snapshots.restore_snapshot(site_db, snap)
    removed = {tower: "Tower", arch: "Arch"} if kind == "unified" else {}
    if kind == "manual":
        removed = {tower: "Tower"}
    assert result["deleted"] == len(removed)
    assert (
        set(site_db.scalars(text("SELECT id::text FROM unified_sites")))
        == {original, tower, arch, external} - removed.keys()
    )
    assert {r["site_id"]: r["name"] for r in before["remove_sites"]} == removed
    assert before["unchanged_count"] == 1


@pytest.mark.parametrize("action", ["preview_snapshot", "restore_snapshot"])
@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM snapshot_rows",
        "UPDATE snapshot_rows SET old_data = old_data - 'source_id'",
        "UPDATE snapshot_rows SET old_data = old_data - 'id'",
    ],
)
def test_incomplete_manual_snapshot_cannot_remove_uncaptured_rows(site_db, action, damage):
    gate = _insert_site(site_db, "Gate")
    arch = _insert_site(site_db, "Arch")
    snap = snapshots.create_manual_snapshot(site_db, "ancient_nerds", "tester", "full")
    site_db.execute(text(damage + " WHERE site_id = :id"), {"id": arch})
    site_db.commit()
    with pytest.raises(ValueError, match="incomplete"):
        getattr(snapshots, action)(site_db, snap["snapshot_id"])
    assert set(site_db.scalars(text("SELECT id::text FROM unified_sites"))) == {gate, arch}


@pytest.mark.parametrize(
    "phase", ["SELECT COUNT(*) FROM unified_sites", "INSERT INTO snapshot_rows"]
)
def test_site_disappearing_during_capture_cannot_produce_a_partial_manual_snapshot(site_db, phase):
    gate = _insert_site(site_db, "Gate")
    _insert_site(site_db, "Arch")
    site_db.commit()
    execute = site_db.execute

    def delete_before_capture(statement, *args, **kwargs):
        if phase in str(statement):
            with site_db.get_bind().begin() as other:
                other.execute(text("DELETE FROM unified_sites WHERE id = :id"), {"id": gate})
        return execute(statement, *args, **kwargs)

    with (
        patch.object(site_db, "execute", side_effect=delete_before_capture),
        pytest.raises(ValueError, match="incomplete"),
    ):
        snapshots.create_manual_snapshot(site_db, "ancient_nerds", "tester", "full")
    site_db.rollback()
    assert site_db.scalar(text("SELECT COUNT(*) FROM db_snapshots")) == 0


@pytest.mark.parametrize("kind", ["edit", "upload"])
def test_change_requires_a_snapshot_of_every_existing_target_without_duplicates(site_db, kind):
    gate = _insert_site(site_db, "Gate")
    with pytest.raises(snapshots.SnapshotIntegrityError, match="incomplete"):
        snapshots.create_snapshot(site_db, [gate, str(uuid4())], "tester", "batch", kind)
    assert snapshots.create_snapshot(site_db, [gate, gate], "tester", "batch", kind)
    assert site_db.scalar(text("SELECT COUNT(*) FROM snapshot_rows")) == 1


def test_missing_raw_data_still_accepts_object_updates_after_restore(site_db):
    gate = _insert_site(site_db, "Gate")
    snap = snapshots.create_snapshot(site_db, [gate], "tester", "before edit", "edit")
    site_db.commit()
    snapshots.restore_snapshot(site_db, snap)
    # Upload and Sketchfab append object fields with this expression. A JSON
    # null would turn the value into an array, unlike the original SQL NULL.
    assert site_db.scalar(
        text("""SELECT COALESCE(raw_data, '{}'::jsonb) || jsonb_build_object('key', 'value')
                FROM unified_sites""")
    ) == {"key": "value"}


def test_restore_never_deletes_an_addition_that_missed_the_undo_snapshot(site_db):
    _insert_site(site_db, "Gate")
    snap = snapshots.create_manual_snapshot(site_db, "ancient_nerds", "tester", "full")
    _insert_site(site_db, "Arch")
    site_db.commit()
    execute = site_db.execute

    def insert_before_upsert(statement, *args, **kwargs):
        if "INSERT INTO unified_sites" in str(statement):
            with Session(site_db.get_bind()) as other:
                _insert_site(other, "Tower")
                other.commit()
        return execute(statement, *args, **kwargs)

    with patch.object(site_db, "execute", side_effect=insert_before_upsert):
        result = snapshots.restore_snapshot(site_db, snap["snapshot_id"])
    assert result["deleted"] == 1
    assert set(site_db.scalars(text("SELECT name FROM unified_sites"))) == {"Gate", "Tower"}
    snapshots.restore_snapshot(site_db, result["undo_snapshot_id"])
    assert set(site_db.scalars(text("SELECT name FROM unified_sites"))) == {"Gate", "Arch", "Tower"}


IMAGE_URL = "https://example.invalid/temple.jpg"


def _add_image(db, sid, url=IMAGE_URL, *, excluded=False):
    db.add(
        database.WikiImage(
            site_id=sid,
            original_url=url,
            filename="hero.webp",
            is_hero=not excluded,
            is_excluded=excluded,
        )
    )


@pytest.mark.parametrize("kind", ["local", "remote", "uncached", "unrelated", "old-exclusion"])
def test_remove_image_clears_only_its_own_thumbnail(site_db, monkeypatch, kind):
    invalidated = []
    monkeypatch.setattr(wiki_images, "cache_delete_pattern", invalidated.append)
    sid = _insert_site(site_db, "Gate")
    local = f"/data/images/wiki/{sid[:8]}/hero.webp?v=123"
    thumbnail = {
        "local": local,
        "remote": IMAGE_URL,
        "uncached": IMAGE_URL,
        "unrelated": "https://example.invalid/unrelated.jpg",
        "old-exclusion": local,
    }[kind]
    site_db.execute(
        text("UPDATE unified_sites SET thumbnail_url = :url WHERE id = :id"),
        {"id": sid, "url": thumbnail},
    )
    if kind != "uncached":
        _add_image(site_db, sid, excluded=kind == "old-exclusion")
    if kind == "old-exclusion":
        _add_image(site_db, sid, url="https://example.invalid/current.jpg")
    site_db.commit()
    body = wiki_images.RemoveImageRequest(image_url=IMAGE_URL)
    asyncio.run(wiki_images.remove_image(sid, body, db=site_db, _user=None))
    with Session(site_db.get_bind()) as reader:
        keep = kind in {"unrelated", "old-exclusion"}
        assert reader.scalar(text("SELECT thumbnail_url FROM unified_sites")) == (
            thumbnail if keep else None
        )
        assert invalidated == ([] if keep else ["sites:all:*"])
        gallery = asyncio.run(wiki_images.get_wiki_images(sid, db=reader))
        assert gallery["excluded"] == [IMAGE_URL]
        assert len(gallery["images"]) == int(kind == "old-exclusion")


def test_excluded_image_cannot_become_hero_through_the_download_path(
    site_db, tmp_path, monkeypatch
):
    monkeypatch.setattr(wiki_images, "IMAGE_DIR", tmp_path)
    sid = _insert_site(site_db, "Gate")
    _add_image(site_db, sid, excluded=True)
    _add_image(site_db, sid, url="https://example.invalid/current.jpg")
    site_db.commit()
    body = wiki_images.SetHeroRequest(image_url=IMAGE_URL, attribution_url="")
    with (
        patch.object(
            wiki_images.httpx, "AsyncClient", side_effect=AssertionError("download")
        ) as client,
        pytest.raises(HTTPException) as error,
    ):
        asyncio.run(wiki_images.set_hero(sid, body, db=site_db, _user=None))
    assert error.value.status_code == 409
    client.assert_not_called()
    assert list(tmp_path.iterdir()) == []
    assert site_db.scalar(text("SELECT original_url FROM wiki_images WHERE is_hero")) == (
        "https://example.invalid/current.jpg"
    )


@pytest.mark.parametrize("cached", [False, True])
def test_hero_change_publishes_exactly_one_available_image(site_db, tmp_path, monkeypatch, cached):
    wiki = tmp_path / "wiki"
    monkeypatch.setattr(wiki_images, "IMAGE_DIR", wiki)
    monkeypatch.setattr(wiki_images, "render_hero_webp", lambda data: (data, 1, 1))
    sid = _insert_site(site_db, "Gate")
    current = "https://example.invalid/current.jpg"
    _add_image(site_db, sid, url=current)
    if cached:
        site_db.add(database.WikiImage(site_id=sid, original_url=IMAGE_URL, filename="gate.webp"))
    site_db.commit()
    with patch.object(wiki_images.httpx, "AsyncClient") as client:
        response = client.return_value.__aenter__.return_value.get.return_value
        response.status_code = 200
        response.content = b"new"
        body = wiki_images.SetHeroRequest(image_url=IMAGE_URL, attribution_url="")
        result = asyncio.run(wiki_images.set_hero(sid, body, db=site_db, _user=None))
    assert (wiki / sid[:8] / "hero.webp").read_bytes() == b"new"
    with Session(site_db.get_bind()) as reader:
        assert reader.scalar(text("SELECT thumbnail_url FROM unified_sites")) == result["path"]
        gallery = asyncio.run(wiki_images.get_wiki_images(sid, db=reader))
        assert gallery["excluded"] == [current]
        assert [img["originalUrl"] for img in gallery["images"] if img["isHero"]] == [IMAGE_URL]
        status = asyncio.run(wiki_images.get_hero_status(db=reader))
        assert status[sid]["path"] == result["path"].split("?")[0]


@pytest.mark.parametrize("cached", [False, True])
def test_exclusion_committed_during_download_preserves_the_previous_hero(
    site_db, tmp_path, monkeypatch, cached
):
    wiki = tmp_path / "wiki"
    monkeypatch.setattr(wiki_images, "IMAGE_DIR", wiki)
    sid = _insert_site(site_db, "Gate")
    current = "https://example.invalid/current.jpg"
    _add_image(site_db, sid, url=current)
    if cached:
        site_db.add(database.WikiImage(site_id=sid, original_url=IMAGE_URL, filename="gate.webp"))
    site_db.commit()
    previous = wiki / sid[:8] / "hero.webp"
    previous.parent.mkdir(parents=True)
    previous.write_bytes(b"previous")

    def exclude_while_rendering(image_bytes):
        with Session(site_db.get_bind()) as other:
            if cached:
                other.execute(
                    text("UPDATE wiki_images SET is_excluded = true WHERE original_url = :url"),
                    {"url": IMAGE_URL},
                )
            else:
                _add_image(other, sid, excluded=True)
            other.commit()
        return b"new", 1, 1

    monkeypatch.setattr(wiki_images, "render_hero_webp", exclude_while_rendering)
    with (
        patch.object(wiki_images.httpx, "AsyncClient") as client,
        pytest.raises(HTTPException) as error,
    ):
        response = client.return_value.__aenter__.return_value.get.return_value
        response.status_code = 200
        response.content = b"mock"
        body = wiki_images.SetHeroRequest(image_url=IMAGE_URL, attribution_url="")
        asyncio.run(wiki_images.set_hero(sid, body, db=site_db, _user=None))
    assert previous.read_bytes() == b"previous"
    assert error.value.status_code == 409
    with Session(site_db.get_bind()) as reader:
        assert reader.scalars(text("SELECT original_url FROM wiki_images WHERE is_hero")).all() == [
            current
        ]
