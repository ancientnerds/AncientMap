"""Lyra's published Radar finds as one list, for /api/v1/radar and the chat's search_radar.

A row holds what the visitor feed publishes: no pending find, the approved values in place of
the contributor's, and the hold with which ``public_position`` withholds a position.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session

from api.services.radar_feed import LOCATION_HOLD, PUBLIC_RADAR, approved_field
from pipeline.lyra.site_search import escape_ilike

# Project the approved fields before filtering. The count, search and page must
# all see the same public candidates, including a reviewer's explicit removals.
_ROWS = f"""
    FROM (
        SELECT uc.id::text, {approved_field("name")},
               COALESCE(approved.name, uc.corrected_name) AS corrected_name,
               {approved_field("country")}, {approved_field("site_type")},
               {approved_field("period_name")}, {approved_field("lat")},
               {approved_field("lon")}, {approved_field("description")},
               uc.enrichment_status, uc.mention_count, uc.score, uc.wikipedia_url,
               {approved_field("thumbnail_url")}, {LOCATION_HOLD} AS location_hold
        FROM user_contributions uc
        LEFT JOIN radar_visible_sites approved ON approved.id=uc.promoted_site_id
        WHERE {PUBLIC_RADAR}
    ) visible
"""


def prepare_radar_read(db: Session) -> None:
    """PostgreSQL overestimates the expanded visibility views and spends seconds compiling
    plans for them. This holds until the transaction ends."""
    db.execute(text("SELECT set_config('jit', 'off', true)"))


def _matching(
    query: str | None, country: str | None, status: str | None
) -> tuple[str, dict[str, Any]]:
    conditions = []
    params: dict[str, Any] = {}
    if status:
        conditions.append("enrichment_status = :status")
        params["status"] = status
    if query:
        conditions.append("(name ILIKE :q OR corrected_name ILIKE :q)")
        params["q"] = f"%{escape_ilike(query.strip())}%"
    if country:
        conditions.append("country ILIKE :country")
        params["country"] = f"%{escape_ilike(country.strip())}%"
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    return _ROWS + where, params


def count_finds(db: Session, *, query: str | None, country: str | None, status: str | None) -> int:
    rows, params = _matching(query, country, status)
    prepare_radar_read(db)
    return db.execute(text("SELECT COUNT(*) " + rows), params).scalar_one()


def list_finds(
    db: Session,
    *,
    query: str | None,
    country: str | None,
    status: str | None,
    limit: int,
    offset: int = 0,
) -> Sequence[RowMapping]:
    """The most mentioned finds first."""
    rows, params = _matching(query, country, status)
    prepare_radar_read(db)
    page = text(
        "SELECT * "
        + rows
        + " ORDER BY mention_count DESC, score DESC NULLS LAST, id LIMIT :limit OFFSET :offset"
    )
    return db.execute(page, params | {"limit": limit, "offset": offset}).mappings().all()
