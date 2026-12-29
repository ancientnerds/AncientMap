# SPDX-License-Identifier: AGPL-3.0-only
"""A citation-only upload is a change a founder can see and restore."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from api.services import snapshots
from tests.fake_sql import RecordingSession

OLD = [{"n": 1, "url": "https://example.org/a", "title": "Museum", "domain": "example.org"}]
NEW = [{"n": 1, "url": "https://example.org/a", "title": "Musée", "domain": "example.org"}]


def _db(raw_data, citations):
    """One snapshot row and the current row as the query of _DIFF_COLUMNS returns it."""
    header = {
        "created_at": datetime(2026, 12, 1),
        "created_by": "founder",
        "description": "batch upload",
        "snapshot_type": "upload",
    }
    old_data = {"name": "Gate", "raw_data": raw_data}
    return RecordingSession(
        {
            "FROM db_snapshots WHERE": [
                SimpleNamespace(id="snap", source_id="ancient_nerds", row_count=1, **header)
            ],
            "FROM snapshot_rows": [SimpleNamespace(site_id="x", old_data=old_data, **header)],
            "FROM unified_sites": [
                SimpleNamespace(id="x", name="Gate", description_citations=citations)
            ],
        }
    )


@pytest.mark.parametrize(
    ("raw_data", "citations"),
    [
        ({"description_citations": OLD}, NEW),
        ({"description_citations": OLD}, None),
        ({"wikidata": "Q1"}, NEW),
        (None, NEW),
    ],
)
def test_preview_and_history_show_a_citation_only_change(raw_data, citations):
    db = _db(raw_data, citations)
    before = raw_data.get("description_citations") if raw_data else None
    preview = snapshots.preview_snapshot(db, "snap")
    assert preview["changed_count"] == 1
    (field,) = preview["sites"][0]["fields"]
    assert field["field"] == "description_citations"
    (entry,) = snapshots.site_edit_history(db, "x")
    (change,) = entry["changes"]
    assert change["field"] == "description_citations"
    for value, text in [
        (before, field["restore_to"]),
        (before, change["before"]),
        (citations, field["current"]),
        (citations, change["after"]),
    ]:
        assert (None if text is None else json.loads(text)) == value


def test_other_raw_metadata_is_neither_compared_nor_returned():
    db = _db({"description_citations": OLD, "note": "internal"}, OLD)
    preview = snapshots.preview_snapshot(db, "snap")
    history = snapshots.site_edit_history(db, "x")
    assert preview["changed_count"] == 0
    assert history[0]["changes"] == []
    assert "internal" not in json.dumps([preview, history])
    for sql in db.statements():
        if "FROM unified_sites" in sql:
            assert "raw_data->'description_citations' AS description_citations" in sql
            assert sql.count("raw_data") == 1


def test_history_compares_the_citations_of_two_snapshots():
    db = _db({"description_citations": OLD}, NEW)
    (row,) = db.answers["FROM snapshot_rows"]
    earlier = {**vars(row), "old_data": {"name": "Gate", "raw_data": {"wikidata": "Q1"}}}
    db.answers["FROM snapshot_rows"].append(SimpleNamespace(**earlier))
    newest, older = snapshots.site_edit_history(db, "x")
    assert [c["field"] for c in newest["changes"]] == ["description_citations"]
    (change,) = older["changes"]
    assert change["before"] is None
    assert json.loads(change["after"]) == OLD
