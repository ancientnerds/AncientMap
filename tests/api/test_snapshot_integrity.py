# SPDX-License-Identifier: AGPL-3.0-only
"""Bad snapshot files must not stand for empty history or a mass deletion."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.routes import snapshots as files
from api.services import snapshots
from tests.fake_sql import RecordingSession


@pytest.fixture
def snapshot_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "SNAPSHOTS_DIR", tmp_path)
    monkeypatch.setattr(files, "MANIFEST_PATH", tmp_path / "manifest.json")
    monkeypatch.setattr(files, "_diff_cache", {})
    monkeypatch.setattr(files, "cache_delete_pattern", lambda pattern: 0)
    return tmp_path


def test_missing_manifest_is_empty_but_corrupt_history_is_an_error(snapshot_dir):
    assert asyncio.run(files.get_snapshots()) == {"snapshots": []}
    files.MANIFEST_PATH.write_text('{"snapshots":', encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        asyncio.run(files.get_snapshots())


def test_invalid_manifest_is_not_an_empty_latest_snapshot(snapshot_dir):
    files.MANIFEST_PATH.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest"):
        asyncio.run(files.get_snapshots())
    with pytest.raises(ValueError, match="manifest"):
        files._resolve_date("latest")


def test_a_missing_site_list_is_not_a_cached_mass_deletion(snapshot_dir):
    old, new = "2026-10-12", "2026-10-13_111111"
    (snapshot_dir / f"{old}.json").write_text('{"sites":[{"id":"first"}]}', encoding="utf-8")
    path = snapshot_dir / f"{new}.json"
    path.write_text('{"count":1}', encoding="utf-8")
    with pytest.raises(ValueError, match="sites"):
        files._compute_diff(old, new)
    with pytest.raises(ValueError, match="sites"):
        asyncio.run(files.get_snapshot_data(new))
    path.write_text('{"sites":[]}', encoding="utf-8")
    assert files._compute_diff(old, new)["summary"]["removed"] == 1


def test_the_manifest_is_not_a_snapshot_to_pin(snapshot_dir):
    files.MANIFEST_PATH.write_text('{"snapshots":[]}', encoding="utf-8")
    db = RecordingSession()
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            files.set_pin(
                "ancient_nerds",
                files.PinRequest(snapshot_date="manifest"),
                user=SimpleNamespace(username="founder"),
                db=db,
            )
        )
    assert exc.value.status_code == 400
    assert db.log == []


def _snapshot_db(site, before):
    header = {
        "created_at": datetime(2026, 12, 1),
        "created_by": "founder",
        "description": "batch edit",
        "snapshot_type": "edit",
    }
    return RecordingSession(
        {
            "FROM db_snapshots WHERE": [
                SimpleNamespace(id="snap", source_id="ancient_nerds", row_count=1, **header)
            ],
            "FROM snapshot_rows": [SimpleNamespace(site_id="x", old_data=before, **header)],
            "FROM unified_sites": [SimpleNamespace(id="x", **site)],
        }
    )


def test_preview_and_history_show_the_location_and_period_a_restore_would_change():
    site = {"name": "Gate", "lat": 0.0, "lon": 50.25, "period_end": 200}
    before = dict(site, lat=1.5, lon=0.0, period_end=None)
    db = _snapshot_db(site, before)
    preview = snapshots.preview_snapshot(db, "snap")
    assert preview["changed_count"] == 1
    expected = {"lat": ("1.5", "0.0"), "lon": ("0.0", "50.25"), "period_end": (None, "200")}
    assert {
        f["field"]: (f["restore_to"], f["current"]) for f in preview["sites"][0]["fields"]
    } == expected
    (entry,) = snapshots.site_edit_history(db, "x")
    assert {f["field"]: (f["before"], f["after"]) for f in entry["changes"]} == expected
    for sql in db.statements():
        if "FROM unified_sites" in sql:
            assert all(field in sql for field in expected)


def test_json_integer_coordinates_match_the_same_database_floats():
    db = _snapshot_db({"lat": 0.0, "lon": 30.0}, {"lat": 0, "lon": 30})
    assert snapshots.preview_snapshot(db, "snap")["changed_count"] == 0
    assert snapshots.site_edit_history(db, "x")[0]["changes"] == []


def test_scope_reason_change_requires_a_snapshot_that_recorded_scope():
    current = {"scope_status": "retired", "scope_reason": "duplicate"}
    db = _snapshot_db(current, dict(current, scope_reason="outside"))
    assert snapshots.preview_snapshot(db, "snap")["sites"][0]["fields"] == [
        {"field": "scope_reason", "current": "duplicate", "restore_to": "outside"}
    ]
    assert snapshots.preview_snapshot(_snapshot_db(current, {}), "snap")["changed_count"] == 0
