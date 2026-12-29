# SPDX-License-Identifier: AGPL-3.0-only
"""The contract DbAuditPage.tsx (uploadRow) relies on: an update keeps what it leaves out."""

import json

import pytest
from sqlalchemy import text

from tests.postgres.test_site_uploads import _seed, _upload
from tests.postgres.test_site_uploads import client as client
from tests.postgres.test_site_uploads import site_db as site_db
from tests.postgres.test_site_uploads import upload_db as upload_db

pytestmark = pytest.mark.integration

CITATIONS = [{"n": 1, "url": "https://example.invalid/source"}]
LIVE = {
    "name": "Gate",
    "site_type": "Temple",
    "period_name": "500 BC - 1 AD",
    "period_start": -312,
    "country": "Egypt",
    "description": "The complete live description",
    "source_url": "https://example.invalid/live",
    "thumbnail_url": "/live.jpg",
    "card_description": "Live card",
    "confidence_score": 0.8,
    "description_citations": CITATIONS,
    "hero_url": "https://example.invalid/hero.jpg",
    "hero_attribution_url": "https://example.invalid/credit",
}
_READ = """
    SELECT us.name, us.name_normalized, us.lat, us.lon, us.geom, us.site_type, us.period_name,
           us.period_start, us.country, us.description, us.source_url, us.thumbnail_url,
           us.raw_data, cs.card_description, cs.confidence_score,
           wi.original_url AS hero_url, wi.commons_page_url AS hero_attribution_url
    FROM unified_sites us
    LEFT JOIN card_stats cs ON cs.site_id = us.id
    LEFT JOIN wiki_images wi ON wi.site_id = us.id AND wi.is_hero
"""


def _read(db):
    row = dict(db.execute(text(_READ)).mappings().one())
    db.rollback()
    return row


@pytest.mark.parametrize(
    "sent,expected",
    [
        ({"country": "Sudan"}, {"country": "Sudan"}),
        ({"lat": 3, "lon": 4}, {"lat": 3, "lon": 4, "geom": [4, 3]}),
        # The year travels with its period. Alone the period takes the start of its band.
        (
            {"period_name": "1 - 500 AD", "period_start": -312},
            {"period_name": "1 - 500 AD", "period_start": -312},
        ),
        ({"period_name": "1 - 500 AD"}, {"period_name": "1 - 500 AD", "period_start": 1}),
        ({"card_description": "New card"}, {"card_description": "New card"}),
        # A hero image travels with its credit. Alone it loses the credit.
        (
            {"hero_url": LIVE["hero_url"], "hero_attribution_url": "new"},
            {"hero_attribution_url": "new"},
        ),
        ({"hero_url": LIVE["hero_url"]}, {"hero_attribution_url": None}),
    ],
    ids=lambda value: json.dumps(value) if isinstance(value, dict) else None,
)
def test_an_update_changes_only_the_fields_it_sends(client, upload_db, sent, expected):
    sid = _seed(upload_db)
    assert _upload(client, {"existing_id": sid, "lat": 1, "lon": 2, **LIVE}).status_code == 200
    before = _read(upload_db)
    assert before["period_start"] == -312

    response = _upload(client, {"existing_id": sid, "reference_links": None, **sent})

    assert response.status_code == 200, response.text
    assert response.json()["updated"] == 1
    assert _read(upload_db) == {**before, **expected}


def test_a_credit_without_its_image_is_refused_instead_of_dropped(client, upload_db):
    sid = _seed(upload_db)
    assert _upload(client, {"existing_id": sid, "lat": 1, "lon": 2, **LIVE}).status_code == 200
    before = _read(upload_db)
    other = {"name": "Other", "lat": 0, "lon": 1}

    response = _upload(client, {"existing_id": sid, "hero_attribution_url": "new"}, other)

    assert response.status_code == 422, response.text
    assert "hero image" in response.text.lower()
    assert _read(upload_db) == before
