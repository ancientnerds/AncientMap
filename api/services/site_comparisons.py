# SPDX-License-Identifier: AGPL-3.0-only
"""A shared question and current catalogue record for a pair of curated sites."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from pipeline.sites_html_renderer import site_path
from pipeline.utils.public_sites import curated_page

# Six pairs from the search pilot and a separate Stonehenge/Avebury story pair. Resolve both directions
# by ID and only expose a counterpart that still has a public curated page.
_PAIRS = (
    (
        "21b2278e-c3f2-4723-ae40-fa8a6161e3fb",
        "4c6ce4c1-8c8c-4982-a0fc-8df781a35ef6",
        "How do the stone circles at Stonehenge and Avebury differ in scale and layout?",
    ),
    (
        "469a11d9-f643-4a16-a4d5-bd02ffa78850",
        "f59ecbfb-c882-4ae2-8f30-8e979f49b266",
        "How do the layouts of these two Pompeian houses differ?",
    ),
    (
        "9c64a3f6-8874-4441-b6c8-52428a1d45e5",
        "e3cf8ea1-6146-400c-a642-6f855dd88031",
        "What evidence of occupation was found in each cave?",
    ),
    (
        "257fe33f-735b-46d0-9cb6-83ca0e03937f",
        "50f9ccc8-06b1-4283-af88-a6769d0b9083",
        "How do the sources describe the stones still standing in each circle?",
    ),
    (
        "ad2b103b-1296-40b2-895d-98f7dc8558be",
        "b1135e25-0b17-4daf-ab6f-57b3cfb9a1fa",
        "Which subjects appear in the rock art at each site?",
    ),
    (
        "0ed9dd74-23c1-45e4-9d4e-8b80dfe46b0c",
        "7cf17ac2-f8e5-43a4-a31d-3c89370c7cea",
        "What can the earthworks tell us about each hillfort?",
    ),
    (
        "0fa4a18f-2bf1-4461-8538-0d6a071fab43",
        "19df2778-fb6e-4298-be94-c98d979a5f9a",
        "How do the sources describe the Roman military presence at each site?",
    ),
)
_COMPARISONS = {
    current: (other, question) for a, b, question in _PAIRS for current, other in ((a, b), (b, a))
}


def site_comparison(site_id: str, db: Session) -> dict | None:
    if site_id not in _COMPARISONS:
        return None
    other, question = _COMPARISONS[site_id]
    row = db.execute(
        text(f"""
            SELECT id::text AS id, name, country, site_type, period_name, lat, lon, source_url
            FROM unified_sites
            WHERE {curated_page()} AND id = CAST(:sid AS uuid)
              AND NULLIF(TRIM(description), '') IS NOT NULL AND source_url IS NOT NULL
        """),
        {"sid": other},
    ).fetchone()
    if row is None:
        return None
    return {
        "question": question,
        "id": row.id,
        "name": row.name,
        "country": row.country,
        "path": site_path(row.country, row.name, row.id),
        "site_type": row.site_type,
        "period_name": row.period_name,
        "lat": row.lat,
        "lon": row.lon,
        "source_url": row.source_url,
    }
