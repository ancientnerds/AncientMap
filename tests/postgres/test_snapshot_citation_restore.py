# SPDX-License-Identifier: AGPL-3.0-only
"""The preview of a citation-only change matches what the restore writes in PostgreSQL."""

import json

import pytest
from sqlalchemy import text

from api.services import snapshots
from tests.postgres.test_api_jobs import _insert_site
from tests.postgres.test_api_jobs import site_db as site_db

pytestmark = pytest.mark.integration

OLD = [{"n": 1, "url": "https://example.org/a", "title": "Museum", "domain": "example.org"}]
NEW = [{**OLD[0], "title": "Musée"}]


def _set_raw(db, sid, raw):
    db.execute(
        text("UPDATE unified_sites SET raw_data = CAST(:raw AS jsonb) WHERE id = :id"),
        {"raw": None if raw is None else json.dumps(raw), "id": sid},
    )
    db.commit()


@pytest.mark.parametrize(
    "before", [{"description_citations": OLD, "note": "x"}, {"note": "x"}, None]
)
def test_a_citation_only_change_is_previewed_and_restored(site_db, before):
    sid = _insert_site(site_db, "Gate")
    _set_raw(site_db, sid, before)
    snap = snapshots.create_snapshot(site_db, [sid], "tester", "before upload", "upload")
    site_db.commit()
    assert snapshots.preview_snapshot(site_db, snap)["changed_count"] == 0
    _set_raw(site_db, sid, {**(before or {}), "description_citations": NEW})

    preview = snapshots.preview_snapshot(site_db, snap)
    assert preview["changed_count"] == 1
    (field,) = preview["sites"][0]["fields"]
    old = (before or {}).get("description_citations")
    assert field["field"] == "description_citations"
    assert json.loads(field["current"]) == NEW
    assert (json.loads(field["restore_to"]) if old else field["restore_to"]) == old
    (entry,) = snapshots.site_edit_history(site_db, sid)
    assert entry["changes"] == [
        {
            "field": "description_citations",
            "before": field["restore_to"],
            "after": field["current"],
        }
    ]

    snapshots.restore_snapshot(site_db, snap)
    assert site_db.scalar(text("SELECT raw_data FROM unified_sites")) == before
    assert snapshots.preview_snapshot(site_db, snap)["changed_count"] == 0
