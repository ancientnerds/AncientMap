# SPDX-License-Identifier: AGPL-3.0-only
"""Live site pages must be stable across physical updates that do not change membership."""

from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from api.routes import sites

pytestmark = pytest.mark.integration


def test_reloading_pages_after_an_edit_does_not_duplicate_or_lose_sites(pg_engine):
    plan = sites._SourcePlan({"archive"}, {}, ["archive"])
    ids = [str(UUID(int=n)) for n in range(1, 6)]
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE unified_sites (
                id uuid PRIMARY KEY, source_id text, scope_status text, name text,
                site_type text, lat float, lon float, period_start int, period_name text,
                thumbnail_url text, source_url text, edited_by text, country text,
                description text, updated_at timestamp, last_audited timestamp, raw_data jsonb
            );
            CREATE TABLE card_stats (site_id uuid, card_description text, confidence_score float);
            CREATE TABLE wiki_images (
                id int, site_id uuid, is_hero bool, original_url text, commons_page_url text
            );
            CREATE TABLE site_content_links (
                site_id uuid, content_url text, title text, link_metadata jsonb,
                relevance_score float, content_type text
            )
        """)
        for i in [3, 0, 1, 4, 2]:
            conn.exec_driver_sql(
                "INSERT INTO unified_sites (id,source_id,name) VALUES (%s,'archive','A')",
                (ids[i],),
            )

    def page(offset):
        with Session(pg_engine) as db:
            data = sites._build_sites_payload(db, plan, None, None, skip=offset, limit=2)
            assert data["dataSource"] == "postgres"
            assert data["count"] == len(data["sites"])
            return [row["id"] for row in data["sites"]]

    first = page(0)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE unified_sites SET name = 'Corrected' WHERE id = %s", (first[0],)
        )
    ids_from_pages = first + page(2) + page(4)
    assert len(set(ids_from_pages)) == len(ids)
    assert ids_from_pages == ids
    assert page(0) == first
    assert page(6) == []
