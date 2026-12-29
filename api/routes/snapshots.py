"""Snapshot manifest and data endpoints for database version history.

The routes are not async: they parse whole snapshot files and query the database, so FastAPI
runs them in a worker thread.
"""

import json
import re
import time
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.cache import cache_delete_pattern
from api.services.jwt_auth import require_founder
from api.services.snapshots import CURATED_SOURCES, SNAPSHOTS_DIR
from pipeline.database import DiscordUser, get_db
from pipeline.lyra.theo_citations import source_domain
from pipeline.static_exporter import compact_reference_link

router = APIRouter()

MANIFEST_PATH = SNAPSHOTS_DIR / "manifest.json"

# Compact key → display name for diff comparison
FIELD_MAP = {
    "n": "Name",
    "t": "Type",
    "pn": "Period",
    "p": "Period Start",
    "c": "Country",
    "d": "Description",
    "u": "Source URL",
    "i": "Image URL",
    "la": "Latitude",
    "lo": "Longitude",
    "eb": "Edited By",
    "hu": "Hero URL",
    "ha": "Hero Attribution URL",
    "rf": "Reference Links",
}

# Files of the static export recorded these only from 2026-09-22 on. Before, no site of such a
# file has them. That is a missing record, not a site without a hero or links.
LATER_FIELDS = {"hu", "ha", "rf"}

# In-memory pins cache (shared with sites.py via getter)
_pins_cache: dict[str, str | None] | None = None
_pins_cache_ts: float = 0
_PINS_CACHE_TTL = 60  # seconds


def get_active_pins(db: Session) -> dict[str, str | None]:
    """Return active pins as {source_id: snapshot_date}. Cached 60s."""
    global _pins_cache, _pins_cache_ts
    now = time.time()
    pins = _pins_cache  # another thread can clear the cache between the check and the return
    if pins is not None and now - _pins_cache_ts < _PINS_CACHE_TTL:
        return pins
    rows = db.execute(text("SELECT source_id, snapshot_date FROM source_version_pins")).fetchall()
    pins = {r.source_id: r.snapshot_date for r in rows}
    _pins_cache = pins
    _pins_cache_ts = now
    return pins


def clear_pins_cache():
    """Clear the in-memory pins cache (called after pin changes)."""
    global _pins_cache, _pins_cache_ts
    _pins_cache = None
    _pins_cache_ts = 0


def _read_manifest() -> dict | None:
    """Only absence before the first export means there is no history."""
    try:
        with MANIFEST_PATH.open(encoding="utf-8") as f:
            manifest = json.load(f)
    except FileNotFoundError:
        return None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("snapshots"), list):
        raise ValueError("Invalid snapshot manifest: expected a snapshots array")
    return manifest


@router.get("/")
def get_snapshots():
    """Return the snapshot manifest listing all available dated versions."""
    manifest = _read_manifest()
    return {"snapshots": []} if manifest is None else manifest


def _check_date(date: str) -> None:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(_\d{6})?", date):
        raise HTTPException(status_code=400, detail="Invalid date format")


def _resolve_date(date_key: str) -> str:
    """Resolve 'latest' to the most recent snapshot date, or validate the key."""
    if date_key == "latest":
        manifest = _read_manifest()
        if manifest is None:
            raise HTTPException(status_code=400, detail="No snapshot manifest found")
        entries = manifest["snapshots"]
        if not entries:
            raise HTTPException(status_code=400, detail="No snapshots available")
        date_key = entries[0]["date"]
    _check_date(date_key)
    return date_key


def _rename_links(site: dict) -> dict:
    """Bring the "rl" of an older file into the shape of "rf".

    It recorded URL and title. The domain is part of the URL, the kind stays missing.
    """
    if "rl" in site:
        site["rf"] = []
        for old in site.pop("rl"):
            link = compact_reference_link(
                old["url"], old["title"], {"domain": source_domain(old["url"])}
            )
            del link["k"]
            site["rf"].append(link)
    return site


def load_snapshot(date: str) -> dict:
    """Read the same dated file for a pin, a diff and a direct download."""
    _check_date(date)
    path = SNAPSHOTS_DIR / f"{date}.json"
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Snapshot not found: {date}") from None
    if not isinstance(data, dict) or not isinstance(data.get("sites"), list):
        raise ValueError(f"Invalid snapshot {date}: expected a sites array")
    data["sites"] = [_rename_links(site) for site in data["sites"]]
    return data


def _field_text(key: str, value: Any) -> str:
    if value is None:
        return ""
    if key == "rf":
        # Older files list the links in another order and without domain and kind.
        links = sorted(value, key=lambda link: link["u"])
        return "; ".join(f"{link['t']} {link['u']}".strip() for link in links)
    return str(value)


@lru_cache(maxsize=16)
def _compute_diff(from_date: str, to_date: str) -> dict:
    """Compare two snapshots and return structured diff. Cached by date pair (exceptions not cached)."""
    from_sites = load_snapshot(from_date)["sites"]
    to_sites = load_snapshot(to_date)["sites"]

    from_map = {s["id"]: s for s in from_sites}
    to_map = {s["id"]: s for s in to_sites}

    from_ids = set(from_map.keys())
    to_ids = set(to_map.keys())

    added_ids = to_ids - from_ids
    removed_ids = from_ids - to_ids
    common_ids = from_ids & to_ids

    added = [to_map[sid] for sid in added_ids]
    removed = [from_map[sid] for sid in removed_ids]

    compared = {
        key: display
        for key, display in FIELD_MAP.items()
        if key not in LATER_FIELDS
        or all(any(key in site for site in rows) for rows in (from_sites, to_sites))
    }
    changed = []
    field_counts: dict[str, int] = {}

    for sid in common_ids:
        old = from_map[sid]
        new = to_map[sid]
        fields = {}
        for key, display in compared.items():
            old_val = _field_text(key, old.get(key))
            new_val = _field_text(key, new.get(key))
            if old_val != new_val:
                fields[display] = {"from": old_val, "to": new_val}
                field_counts[display] = field_counts.get(display, 0) + 1
        if fields:
            changed.append(
                {
                    "id": sid,
                    "n": new.get("n", old.get("n", "")),
                    "fields": fields,
                }
            )

    # Sort: changed by name, added/removed by name
    changed.sort(key=lambda x: x["n"].lower())
    added.sort(key=lambda x: x.get("n", "").lower())
    removed.sort(key=lambda x: x.get("n", "").lower())

    return {
        "from_date": from_date,
        "to_date": to_date,
        "from_count": len(from_sites),
        "to_count": len(to_sites),
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "fields": field_counts,
        },
        "added": added,
        "removed": removed,
        "changed": changed,
    }


@router.get("/diff")
def get_snapshot_diff(
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
):
    """Compare two snapshots and return added/removed/changed sites."""
    resolved_from = _resolve_date(from_date)
    resolved_to = _resolve_date(to_date)

    if resolved_from == resolved_to:
        raise HTTPException(status_code=400, detail="Cannot diff a snapshot against itself")

    result = _compute_diff(resolved_from, resolved_to)
    return JSONResponse(result)


# =============================================================================
# Version Pins (per-source snapshot pinning for public globe)
# =============================================================================


class PinRequest(BaseModel):
    snapshot_date: str | None = None


@router.get("/pins")
def get_pins(db: Session = Depends(get_db)):
    """Return active version pins per source."""
    pins = get_active_pins(db)
    result = {}
    for source_id, snap_date in pins.items():
        if snap_date is not None:
            result[source_id] = {"snapshot_date": snap_date}
    return {"pins": result}


@router.put("/pins/{source_id}")
def set_pin(
    source_id: str,
    body: PinRequest,
    user: DiscordUser = Depends(require_founder),
    db: Session = Depends(get_db),
):
    """Pin or unpin a source to a specific snapshot version (founders only)."""
    edited_by = user.username

    if source_id not in CURATED_SOURCES:
        raise HTTPException(status_code=400, detail=f"Unknown source: {source_id}")

    snap_date = body.snapshot_date

    # A missing or unreadable snapshot must never replace a working pin.
    if snap_date is not None:
        load_snapshot(snap_date)

    # Upsert
    if snap_date is None:
        # Unpin: delete the row
        db.execute(
            text("DELETE FROM source_version_pins WHERE source_id = :sid"), {"sid": source_id}
        )
    else:
        db.execute(
            text("""
            INSERT INTO source_version_pins (source_id, snapshot_date, pinned_at, pinned_by)
            VALUES (:sid, :snap, NOW(), :by)
            ON CONFLICT (source_id) DO UPDATE SET
                snapshot_date = EXCLUDED.snapshot_date,
                pinned_at = EXCLUDED.pinned_at,
                pinned_by = EXCLUDED.pinned_by
        """),
            {"sid": source_id, "snap": snap_date, "by": edited_by},
        )

    db.commit()

    # Clear caches
    clear_pins_cache()
    cache_delete_pattern("sites:*")

    return {"success": True, "source_id": source_id, "snapshot_date": snap_date}


@router.get("/{date}.json")
def get_snapshot_data(date: str):
    """Return a specific dated snapshot's site data."""
    return JSONResponse(load_snapshot(date))
