# SPDX-License-Identifier: AGPL-3.0-only
"""Verify source replacement and advisory locks against the private PG16 fixture."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import sessionmaker

from pipeline import database, unified_loader
from pipeline.utils import job_locks

pytestmark = pytest.mark.integration
HEADER = "id,title,reprLat,reprLong,country,minDate\n"
ROW = "1,New site,41,12,Italy,-100\n"


@pytest.fixture
def job(pg_engine, tmp_path, monkeypatch):
    """Two tiny synthetic sources. The CSV parser never writes a PostGIS column."""
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    run = unified_loader.UnifiedLoader(skip_backup=True)
    run.raw_dir = tmp_path
    sources = {}
    for source in ("first", "second"):
        sources[source] = {"name": source, "format": "csv", "file_pattern": "sites.csv"}
        (tmp_path / source).mkdir()
        (tmp_path / source / "sites.csv").write_text(HEADER + ROW, encoding="utf-8")
    monkeypatch.setattr(unified_loader, "SOURCE_CONFIG", sources)
    database.SourceMeta.__table__.create(pg_engine)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE unified_sites (
                id uuid PRIMARY KEY, source_id text NOT NULL, source_record_id text NOT NULL,
                name text NOT NULL, name_normalized text, lat float, lon float,
                site_type text, period_start int, period_end int, period_name text,
                country text, description text, source_url text, thumbnail_url text,
                parent_site_id uuid REFERENCES unified_sites(id) ON DELETE SET NULL,
                UNIQUE(source_id, source_record_id)
            );
            INSERT INTO unified_sites (id,source_id,source_record_id,name)
                SELECT gen_random_uuid(), s, 'old', 'Original' FROM
                (VALUES ('first'),('second'),('ancient_nerds')) AS sources(s);
            INSERT INTO source_meta
                (id,name,record_count,last_loaded,enabled,is_primary,enabled_by_default,priority)
                SELECT source_id, 'Original', 1, '2000-01-01', TRUE, FALSE, FALSE, 10 FROM unified_sites;
            CREATE TABLE wiki_images (
                site_id uuid PRIMARY KEY REFERENCES unified_sites(id) ON DELETE CASCADE
            );
            INSERT INTO wiki_images SELECT id FROM unified_sites;
            CREATE TABLE news_items (
                site_id uuid REFERENCES unified_sites(id) ON DELETE SET NULL
            );
            INSERT INTO news_items SELECT id FROM unified_sites;
        """)

    forbidden = []

    @event.listens_for(pg_engine, "before_cursor_execute", retval=True)
    def prohibit_interference(conn, cursor, statement, params, context, executemany):
        # Record regressions without ever sending session-control or schema SQL to PG.
        markers = ("pg_terminate_backend", "pg_cancel_backend", "alter table", "pg_stat_activity")
        for marker in markers:
            if marker in statement.lower():
                forbidden.append(marker)
                return "SELECT 1 WHERE FALSE", {}
        return statement, params

    def read(source="first"):
        # A separate connection must always see one complete generation.
        with pg_engine.connect() as conn:
            return conn.execute(
                text("""
                    SELECT s.id, s.name, m.name, m.record_count, m.last_loaded,
                           w.site_id IS NOT NULL, n.site_id IS NOT NULL
                    FROM unified_sites s JOIN source_meta m ON m.id=s.source_id
                    LEFT JOIN wiki_images w ON w.site_id=s.id
                    LEFT JOIN news_items n ON n.site_id=s.id
                    WHERE s.source_id=:source ORDER BY s.name
                """),
                {"source": source},
            ).all()

    return SimpleNamespace(
        run=run, read=read, first=tmp_path / "first" / "sites.csv", forbidden=forbidden
    )


def test_loader_leaves_other_sessions_and_schema_to_their_owners(job):
    protected = job.read("ancient_nerds")
    job.run.load_all()
    assert not job.forbidden
    assert job.read("ancient_nerds") == protected
    assert job.read()[0][1:4] == ("New site", "first", 1)


@pytest.mark.parametrize(
    ("table", "action", "required"),
    [
        ("unexpected_children", "CASCADE", ""),
        ("user_notes", "SET NULL", "NOT NULL"),
        ("site_external_ids", "SET NULL", ""),
        ("user_notes", "NO ACTION", ""),
    ],
)
def test_wrong_fk_policy_stops_before_writing(pg_engine, job, table, action, required):
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE TABLE {table} (site_id uuid {required} REFERENCES unified_sites(id) ON DELETE {action})"
        )
    before = job.read()
    with pytest.raises(RuntimeError, match="api/boot_schema.py") as error:
        job.run.load_all("first")
    assert table in str(error.value)
    assert job.read() == before and not job.forbidden


@pytest.mark.parametrize(
    "contents",
    [HEADER, "wrong,headings\n1,2\n", HEADER + "2,Late,51,15,Poland,1100\n"],
)
@pytest.mark.parametrize("source", ["first", None])
def test_empty_or_entirely_filtered_source_keeps_previous_generation(job, source, contents):
    before = job.read()
    job.first.write_text(contents, encoding="utf-8")
    with pytest.raises(RuntimeError, match="first"):
        job.run.load_all(source)
    assert job.read() == before
    if source is None:
        assert job.read("second")[0][1] == "New site"


def test_bulk_reader_never_sees_deletion_and_failed_batches_are_rolled_back(job, monkeypatch):
    before = job.read()
    observed = []
    original = job.run._parse_csv

    def input_stream(path, source, config):
        yield from original(path, source, config)
        if source == "first":
            observed.append(job.read())
            raise ValueError("late parse failure")

    monkeypatch.setattr(job.run, "_parse_csv", input_stream)
    with pytest.raises(RuntimeError, match="first"):
        job.run.load_all(batch_size=1)
    assert observed == [before]
    assert job.read() == before
    assert job.read("second")[0][1] == "New site"


def test_metadata_failure_rolls_back_insert_and_related_rows(pg_engine, job):
    before = job.read()
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION refuse_load() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'metadata failure'; END $$;
            CREATE TRIGGER reject_refresh BEFORE UPDATE OF last_loaded ON source_meta
                FOR EACH ROW EXECUTE FUNCTION refuse_load();
        """)
    with pytest.raises(RuntimeError, match="first"):
        job.run.load_all("first")
    assert job.read() == before


def test_busy_source_aborts_without_disrupting_the_other_session(pg_engine, job):
    before = job.read()
    with pg_engine.connect() as busy:
        busy.exec_driver_sql("SELECT id FROM unified_sites WHERE source_id='first' FOR UPDATE")

        @event.listens_for(pg_engine, "begin")
        def short_fixture_timeout(conn):
            conn.exec_driver_sql("SET LOCAL statement_timeout = '200ms'")

        with pytest.raises(RuntimeError, match="first"):
            job.run.load_all("first")
        assert "lock timeout" in job.run.stats["first"]["error"]
        assert busy.exec_driver_sql("SELECT 1").scalar_one() == 1
        assert not job.forbidden and job.read() == before


def test_duplicate_ids_count_rows_actually_inserted(job):
    job.first.write_text(HEADER + ROW + ROW, encoding="utf-8")
    job.run.load_all("first")
    assert job.read()[0][3] == job.run.stats["first"]["count"] == 1


@pytest.mark.parametrize("during", ["acquire", "release"])
def test_lost_lock_reply_discards_the_pooled_session(pg_engine, during):
    connection = pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    lock = job_locks.InstanceLock(f"loader-{uuid4()}", connect=lambda: connection)
    if during == "release":
        assert lock.try_acquire()

    # Lose the acquire acknowledgement after PG grants the session-level lock,
    # or fail to send the release command while that same lock is still held.
    event_name = "after_cursor_execute" if during == "acquire" else "before_cursor_execute"

    @event.listens_for(connection, event_name)
    def lose_reply(*args):
        raise RuntimeError("lost reply")

    try:
        with pytest.raises(RuntimeError, match="lost reply"):
            lock.try_acquire() if during == "acquire" else lock.release()
        assert connection.closed
        assert pg_engine.pool.checkedout() == 0
        with pg_engine.connect() as observer:
            assert not observer.execute(
                text("""
                    SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory'
                        AND classid=:ns AND objid=:key AND granted)
                """),
                {"ns": job_locks.LOCK_NAMESPACE, "key": lock.key},
            ).scalar_one()
    finally:
        if not connection.closed:
            connection.invalidate()
            connection.close()


def test_losing_an_overlapping_acquire_closes_only_its_own_connection(pg_engine):
    first = pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    second = pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    connections = iter((first, second))
    lock = job_locks.InstanceLock(f"loader-{uuid4()}", connect=lambda: next(connections))

    @event.listens_for(first, "before_cursor_execute", once=True)
    def let_the_second_attempt_win(*args):
        assert lock.try_acquire()

    try:
        assert not lock.try_acquire()
        assert first.closed and not second.closed
        assert pg_engine.pool.checkedout() == 1
    finally:
        lock.release()
        first.close()
        second.close()
