# SPDX-License-Identifier: AGPL-3.0-only
"""A library source outlives its paper, but the library names only public papers."""

import json
import uuid

import pytest
from sqlalchemy import Column, LargeBinary, MetaData, Table, text
from sqlalchemy.orm import sessionmaker

from pipeline import database as db
from pipeline.library_aggregator import aggregate_library

pytestmark = pytest.mark.integration

FIRST, SECOND = uuid.UUID(int=1), uuid.UUID(int=2)
ONLY_FIRST, BOTH = "https://example.org/only-first", "https://example.org/both"


def _paper(request_id, title, *urls):
    references = "\n".join(f"[{n}] Source — {url}" for n, url in enumerate(urls, 1))
    return db.ResearchRequest(
        id=request_id,
        user_id="reader",
        question="Who cut the stones?",
        effort="deep",
        status="completed",
        is_public=True,
        slug=title.lower(),
        result_json=json.dumps({"title": title, "report": f"Text.\n\n## References\n{references}"}),
    )


@pytest.fixture
def library(pg_engine, monkeypatch):
    # No PostGIS in this cluster. A story loads its site eagerly, with the geometry NULL here.
    Table(
        "unified_sites",
        MetaData(),
        *[
            Column(c.name, LargeBinary if c.name == "geom" else c.type, primary_key=c.primary_key)
            for c in db.UnifiedSite.__table__.columns
        ],
    ).create(pg_engine)
    models = (
        db.NewsChannel,
        db.NewsVideo,
        db.NewsItem,
        db.NewsArticle,
        db.ResearchRequest,
        db.LibrarySource,
    )
    db.Base.metadata.create_all(pg_engine, tables=[m.__table__ for m in models])
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE FUNCTION st_asewkb(bytea) RETURNS bytea LANGUAGE SQL STRICT AS 'SELECT $1'"
        )
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=pg_engine))
    with db.get_session() as session:
        session.add(_paper(FIRST, "Quarry", ONLY_FIRST, BOTH))
        session.add(_paper(SECOND, "Harbour", BOTH))
    aggregate_library()

    def references():
        with pg_engine.connect() as conn:
            rows = conn.execute(text("SELECT url, parent_refs FROM library_sources")).all()
        return {url: {r["title"]: r["path"] for r in refs} for url, refs in rows}

    return references


def _run(pg_engine, sql):
    with pg_engine.begin() as conn:
        assert conn.execute(text(sql), {"id": FIRST}).rowcount == 1
    aggregate_library()


WITHDRAWALS = {
    "unpublished": "UPDATE research_requests SET is_public = FALSE, slug = NULL WHERE id = :id",
    "superseded": "UPDATE research_requests SET status = 'superseded' WHERE id = :id",
    "deleted": "DELETE FROM research_requests WHERE id = :id",
}


@pytest.mark.parametrize("withdraw", WITHDRAWALS.values(), ids=WITHDRAWALS)
def test_a_withdrawn_paper_leaves_the_library_and_its_source_stays(pg_engine, library, withdraw):
    assert library() == {
        ONLY_FIRST: {"Quarry": "/research/quarry"},
        BOTH: {"Quarry": "/research/quarry", "Harbour": "/research/harbour"},
    }
    _run(pg_engine, withdraw)
    assert library() == {ONLY_FIRST: {}, BOTH: {"Harbour": "/research/harbour"}}


def test_a_paper_published_again_gets_its_new_link(pg_engine, library):
    _run(pg_engine, WITHDRAWALS["unpublished"])
    _run(
        pg_engine,
        "UPDATE research_requests SET is_public = TRUE, slug = 'quarry-2' WHERE id = :id",
    )
    assert library() == {
        ONLY_FIRST: {"Quarry": "/research/quarry-2"},
        BOTH: {"Quarry": "/research/quarry-2", "Harbour": "/research/harbour"},
    }


def test_a_public_paper_that_dropped_a_source_keeps_its_link(pg_engine, library):
    _run(
        pg_engine,
        """UPDATE research_requests SET result_json = '{"title": "Quarry", "report": "Text."}'
           WHERE id = :id""",
    )
    assert library()[ONLY_FIRST] == {"Quarry": "/research/quarry"}


def test_a_retired_site_and_a_withdrawn_paper_leave_the_same_source(pg_engine, library):
    """Both refs go, every other ref stays."""
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO unified_sites (id, source_id, name, scope_status) VALUES (%s, %s, %s, %s)",
            (str(FIRST), "ancient_nerds", "Hawara", "retired"),
        )
        story = {"type": "story", "id": "7", "title": "Story", "path": None}
        site = {"type": "site", "id": str(FIRST), "title": "Hawara", "path": "/sites/hawara"}
        conn.execute(
            text(
                "UPDATE library_sources SET parent_refs = CAST(:refs AS jsonb) || parent_refs"
                " WHERE url = :url"
            ),
            {"refs": json.dumps([story, site]), "url": ONLY_FIRST},
        )
    _run(pg_engine, WITHDRAWALS["unpublished"])
    assert library()[ONLY_FIRST] == {"Story": None}


def test_a_withdrawn_paper_stored_without_its_link_leaves_too(pg_engine, library):
    """Until 2026-12-29 a refresh dropped only the link and kept the title."""
    with pg_engine.begin() as conn:
        conn.execute(text(WITHDRAWALS["unpublished"]), {"id": FIRST})
        conn.exec_driver_sql(
            "UPDATE library_sources SET parent_refs = jsonb_set(parent_refs, '{0,path}', 'null')"
        )
    aggregate_library()
    assert library()[ONLY_FIRST] == {}
