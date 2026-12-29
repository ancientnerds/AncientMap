# SPDX-License-Identifier: AGPL-3.0-only
"""Published snapshots, region files and library stats must match the export."""

import gzip
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from pipeline import static_exporter as export
from tests.fake_sql import OrmSession, RecordingSession


def test_snapshot_hero_uses_only_visible_images(tmp_path):
    session = RecordingSession()
    export.write_file_snapshot(session, tmp_path)
    sql = session.statement_with("FROM wiki_images")
    pick = sql.split("FROM wiki_images")[1].split("ORDER BY")[0]
    assert "is_hero = true" in pick
    assert "is_excluded IS NOT TRUE" in pick


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "MAX_FILE_SNAPSHOTS", 1)
    keys = ["2020-01-02_000000", "2020-01-01_000000"]
    entries = [{"date": key, "file": f"{key}.json"} for key in keys]
    for entry in entries:
        (tmp_path / entry["file"]).write_text("{}", encoding="utf-8")
    (tmp_path / "manifest.json").write_text(json.dumps({"snapshots": entries}), encoding="utf-8")
    return keys


def test_retention_keeps_pinned_versions_until_unpinned(history, tmp_path):
    unpinned, pinned = history
    session = RecordingSession(
        {"FROM source_version_pins": [SimpleNamespace(snapshot_date=pinned)]}
    )
    newest = export.write_file_snapshot(session, tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    assert [entry["date"] for entry in manifest["snapshots"]] == [newest, pinned]
    assert (tmp_path / f"{pinned}.json").exists()
    assert not (tmp_path / f"{unpinned}.json").exists()

    export.write_file_snapshot(RecordingSession(), tmp_path)
    assert not (tmp_path / f"{pinned}.json").exists()


def test_pin_read_failure_preserves_history(history, tmp_path):
    class BrokenPins(RecordingSession):
        def execute(self, stmt, params=None):
            if "FROM source_version_pins" in str(stmt):
                raise SQLAlchemyError("pins unavailable")
            return super().execute(stmt, params)

    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    with pytest.raises(SQLAlchemyError, match="pins unavailable"):
        export.write_file_snapshot(BrokenPins(), tmp_path)
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_last_site_retired_clears_the_region_including_gzip(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "get_session", RecordingSession)
    monkeypatch.setattr(export, "REGIONS", {"asia": export.REGIONS["asia"]})
    path = tmp_path / "sites" / "details" / "asia.json"
    export.save_json(path, {"sites": {"retired": {}}, "count": 1})
    export.StaticExporter(tmp_path)._export_site_details()
    for data in (path.read_bytes(), gzip.decompress(path.with_suffix(".json.gz").read_bytes())):
        region = json.loads(data)
        assert region["sites"] == {}
        assert region["count"] == 0


def test_empty_library_keeps_the_stats_contract(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "get_session", lambda: nullcontext(OrmSession()))
    export.StaticExporter(tmp_path)._export_library()
    stats = json.loads((tmp_path / "library" / "stats.json").read_bytes())
    assert stats["total_sources"] == stats["period_count"] == 0
    assert stats["by_type"] == stats["by_tier"] == {}
    assert stats["top_domains"] == []
