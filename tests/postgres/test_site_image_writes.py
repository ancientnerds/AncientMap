# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL aborts the whole transaction on a refused UPDATE. The image run must say so."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from pipeline.site_images.wikimedia_fallback import SiteMatch, update_site_thumbnails

pytestmark = pytest.mark.integration


def test_a_refused_write_cannot_drop_the_batch_and_report_it_as_updated(pg_engine):
    sites = [str(uuid.UUID(int=n)) for n in (1, 2, 3)]
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE unified_sites (
                id uuid PRIMARY KEY, thumbnail_url text CHECK (thumbnail_url <> 'refused')
            )
        """)
        conn.execute(
            text("INSERT INTO unified_sites (id) VALUES (:id)"), [{"id": site} for site in sites]
        )
    matches = [
        SiteMatch(site, "Site", url, "wikidata")
        for site, url in zip(sites, ("first", "refused", "third"), strict=True)
    ]
    with sessionmaker(bind=pg_engine)() as session, pytest.raises(DBAPIError):
        reported = update_site_thumbnails(session, matches)
        with pg_engine.connect() as conn:
            stored = conn.execute(text("SELECT COUNT(thumbnail_url) FROM unified_sites")).scalar()
        pytest.fail(f"{reported} sites reported as updated, {stored} stored")
