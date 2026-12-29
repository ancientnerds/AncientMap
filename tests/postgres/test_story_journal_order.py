# SPDX-License-Identifier: AGPL-3.0-only
"""The story tools journal what PostgreSQL committed, proved with a refusal at COMMIT."""

import json
import uuid
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import Column, LargeBinary, MetaData, Table, event
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from pipeline import database as db
from pipeline.lyra import story_reverify, story_site_link

pytestmark = pytest.mark.integration

SITE = uuid.UUID(int=1)
PUBLIC, WITHDRAWN = 1, 2
CORRECTED = {"verdict": "CORRECTED", "corrected_headline": "Checked headline"}


@pytest.fixture
def stories(pg_engine, monkeypatch, tmp_path):
    # No PostGIS in this cluster. A story loads its site eagerly, with the geometry NULL here.
    Table(
        "unified_sites",
        MetaData(),
        *[
            Column(c.name, LargeBinary if c.name == "geom" else c.type, primary_key=c.primary_key)
            for c in db.UnifiedSite.__table__.columns
        ],
    ).create(pg_engine)
    db.Base.metadata.create_all(
        pg_engine,
        tables=[m.__table__ for m in (db.NewsChannel, db.NewsVideo, db.NewsItem)],
    )
    factory = sessionmaker(bind=pg_engine, autoflush=db.SessionLocal.kw["autoflush"])
    monkeypatch.setattr(db, "SessionLocal", factory)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE FUNCTION st_asewkb(bytea) RETURNS bytea LANGUAGE SQL STRICT AS 'SELECT $1'"
        )
        conn.exec_driver_sql("""
            CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN RAISE EXCEPTION 'refused at commit'; END $$
        """)
        conn.exec_driver_sql(
            "INSERT INTO unified_sites (id, source_id, name, country) VALUES (%s, %s, %s, %s)",
            (str(SITE), "ancient_nerds", "Hawara", "Egypt"),
        )
    with db.get_session() as session:
        session.add(db.NewsChannel(id="channel", name="Ancient Architects"))
        session.flush()
        session.add(db.NewsVideo(id="video", channel_id="channel", title="Field notes"))
        session.flush()
        for item_id, significance in ((PUBLIC, 7), (WITHDRAWN, 1)):
            session.add(
                db.NewsItem(
                    id=item_id,
                    video_id="video",
                    headline="First headline",
                    summary="Summary",
                    post_text="Post",
                    significance=significance,
                    created_at=datetime(2026, 9, 1),
                )
            )
    monkeypatch.setattr(story_reverify, "_get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(story_reverify, "open_web_verifier", lambda settings: object())
    monkeypatch.setattr(story_reverify, "web_verify_item", lambda *a: ("ok", dict(CORRECTED), None))
    monkeypatch.setattr(
        story_reverify,
        "score_item",
        lambda *a: {"significance": 4, "news_category": "architecture", "reason": "solid"},
    )
    for module in (story_reverify, story_site_link):
        monkeypatch.setattr(module, "JOURNAL_DIR", tmp_path)
        monkeypatch.setattr(module, "submit", Mock())
    return SimpleNamespace(engine=pg_engine, journal=tmp_path / "journal.jsonl")


@contextmanager
def _refused_at_commit(engine):
    """A deferred trigger lets every UPDATE through and fails the COMMIT itself."""
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE CONSTRAINT TRIGGER refuse_commit AFTER UPDATE ON news_items
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION refuse()
        """)
    yield
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER refuse_commit ON news_items")


def _rows(engine):
    # A separate connection sees what is committed, nothing else.
    with engine.connect() as conn:
        return conn.exec_driver_sql(
            "SELECT id, headline, significance, news_category, site_id FROM news_items ORDER BY id"
        ).all()


def _entries(journal):
    return (
        [json.loads(x) for x in journal.read_text("utf-8").splitlines()] if journal.exists() else []
    )


def _link():
    proposal = {"story_id": PUBLIC, "site_id": str(SITE), "current_site_id": None, "approved": True}
    return story_site_link.apply([proposal], dry_run=False)


#: What runs first, the write, and the outcome it journals.
WRITES = {
    "correct": (None, lambda: story_reverify.run_wave(10, dry_run=False), "corrected"),
    "reinstate": (None, lambda: story_reverify.reinstate([WITHDRAWN], dry_run=False), "reinstated"),
    "withdraw": (None, lambda: story_reverify.withdraw([PUBLIC], "junk", False), "withdrawn"),
    "link": (None, _link, "linked"),
    "unlink": (_link, lambda: story_site_link.rollback(PUBLIC), "rolled_back"),
}


@pytest.mark.parametrize("name", WRITES)
def test_a_refused_commit_is_never_journalled_as_done(stories, name):
    prepare, write, outcome = WRITES[name]
    if prepare:
        prepare()
    before, journalled = _rows(stories.engine), _entries(stories.journal)
    with _refused_at_commit(stories.engine), pytest.raises(DBAPIError, match="refused at commit"):
        write()
    assert _rows(stories.engine) == before
    [entry] = _entries(stories.journal)[len(journalled) :]
    assert (entry["outcome"], entry["after"]) == ("commit_failed", {})
    # Nothing is settled: the same write goes through once PostgreSQL accepts it.
    write()
    assert _rows(stories.engine) != before
    assert _entries(stories.journal)[-1]["outcome"] == outcome


@pytest.mark.parametrize("name", WRITES)
def test_the_entry_is_written_after_the_commit(stories, name):
    prepare, write, outcome = WRITES[name]
    if prepare:
        prepare()
    at_commit = []
    event.listen(
        stories.engine, "commit", lambda conn: at_commit.append(len(_entries(stories.journal)))
    )
    journalled = len(_entries(stories.journal))
    write()
    assert at_commit[0] == journalled
    assert _entries(stories.journal)[-1]["outcome"] == outcome


def test_a_rollback_skips_a_change_that_never_committed(stories):
    public = _rows(stories.engine)
    story_reverify.withdraw([PUBLIC], "junk", dry_run=False)
    with _refused_at_commit(stories.engine), pytest.raises(DBAPIError, match="refused at commit"):
        story_reverify.reinstate([PUBLIC], dry_run=False, include_withdrawn=True)
    story_reverify.rollback(PUBLIC)
    assert _rows(stories.engine) == public
