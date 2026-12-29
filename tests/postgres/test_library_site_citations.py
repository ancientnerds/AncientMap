# SPDX-License-Identifier: AGPL-3.0-only
"""The library names a site only while the site still cites the source."""

import json
import uuid

import pytest
from sqlalchemy import text

from pipeline.library_aggregator import aggregate_library
from tests.postgres.test_library_withdrawn_papers import ONLY_FIRST
from tests.postgres.test_library_withdrawn_papers import library as library

pytestmark = pytest.mark.integration

KEPT, DROPPED = "https://example.org/kept", "https://example.org/dropped"
SITE = str(uuid.UUID(int=77))
PAGE = {"Gate": f"/globe.html#focus={SITE}"}


def _cite(engine, *urls):
    cited = [{"n": n, "url": url, "title": "Source"} for n, url in enumerate(urls, 1)]
    raw = {"description_citations": cited} if cited else {}
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE unified_sites SET raw_data = CAST(:raw AS jsonb)"),
            {"raw": json.dumps(raw)},
        )
    aggregate_library()


@pytest.fixture
def cited_site(pg_engine, library):
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO unified_sites (id, source_id, name) VALUES (%s, 'lyra', 'Gate')", (SITE,)
        )
    _cite(pg_engine, KEPT, DROPPED, ONLY_FIRST)
    paper = {"Quarry": "/research/quarry"}
    listed = library()
    assert listed[KEPT] == listed[DROPPED] == PAGE and listed[ONLY_FIRST] == {**paper, **PAGE}
    return paper


@pytest.mark.parametrize("left", [[KEPT], []])
def test_a_site_that_dropped_a_citation_leaves_that_source(pg_engine, library, cited_site, left):
    _cite(pg_engine, *left)
    listed = library()
    assert listed[KEPT] == (PAGE if left else {})
    assert listed[DROPPED] == {}
    assert listed[ONLY_FIRST] == cited_site


def test_a_citation_restored_by_an_undo_returns(pg_engine, library, cited_site):
    _cite(pg_engine, KEPT)
    _cite(pg_engine, KEPT, DROPPED)
    assert library()[DROPPED] == PAGE
