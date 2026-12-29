# SPDX-License-Identifier: AGPL-3.0-only
"""A dated site file holds hero, credit and links as the live list does, on real JSONB."""

import json

import pytest
from sqlalchemy import text

from api.routes import sites, snapshots
from pipeline.database import WikiImage
from pipeline.static_exporter import write_file_snapshot
from tests.postgres.test_site_uploads import _seed
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration


def test_the_file_and_the_live_list_agree_on_hero_and_links(upload_db, tmp_path, monkeypatch):
    sid = _seed(upload_db, source="ancient_nerds")
    links = [
        ("https://example.net/entry", None, 0.5, None),
        (
            "https://example.org/museum",
            "Museum",
            0.9,
            {"domain": "example.org", "link_type": "museum"},
        ),
    ]
    for number, (url, title, score, metadata) in enumerate(links):
        upload_db.execute(
            text("""
                INSERT INTO site_content_links (site_id, content_type, content_source, content_id,
                    title, content_url, relevance_score, link_metadata)
                VALUES (CAST(:sid AS uuid), 'reference', 'test', :cid, :title, :url, :score,
                    CAST(:metadata AS jsonb))
            """),
            {
                "sid": sid,
                "cid": str(number),
                "title": title,
                "url": url,
                "score": score,
                "metadata": json.dumps(metadata) if metadata else None,
            },
        )
    upload_db.add(
        WikiImage(
            site_id=sid,
            filename="hero",
            original_url="https://example.org/hero.jpg",
            commons_page_url="https://example.org/credit",
            is_hero=True,
        )
    )
    upload_db.commit()

    key = write_file_snapshot(upload_db, tmp_path)
    monkeypatch.setattr(snapshots, "SNAPSHOTS_DIR", tmp_path)
    [recorded] = snapshots.load_snapshot(key)["sites"]
    plan = sites._SourcePlan({"ancient_nerds"}, {}, ["ancient_nerds"])
    [live] = sites._build_sites_payload(upload_db, plan, None, None, 0, 10)["sites"]

    assert [link["u"] for link in recorded["rf"]] == [links[1][0], links[0][0]]
    for field in ("hu", "ha", "rf"):
        assert recorded[field] == live[field]
