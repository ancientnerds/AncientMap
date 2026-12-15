# SPDX-License-Identifier: AGPL-3.0-only
"""The independent ancient_nerds index uses the globe's marker format."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline import static_exporter as static
from pipeline.utils.job_locks import JobAlreadyRunning
from tests.fake_sql import RecordingSession

FIRST = "11111111-0000-4000-8000-000000000001"
SECOND = "22222222-0000-4000-8000-000000000002"


def marker(site_id=FIRST, **overrides):
    fields = {
        "id": site_id,
        "source_id": "ancient_nerds",
        "name": "Åby",
        "lat": 56.123456,
        "lon": 12.5,
        "site_type": "Fort",
        "period_start": -100,
        "period_end": None,
        "period_name": "500 BC - 1 AD",
        "country": "Sweden",
        "description": "A" * 570,
        "thumbnail_url": "/thumb.jpg",
        "source_url": "https://example.org",
        "card_description": "Fort",
        "best_wiki_url": "https://sv.wikipedia.org/",
        "source_language": "sv",
        "raw_data": {"description_citations": [{"n": 1}]},
        "hero_filename": "hero.webp",
    }
    return SimpleNamespace(**(fields | overrides))


def database(*rows, retired=()):
    return RecordingSession(
        {
            "AS shown": [
                *(SimpleNamespace(id=row.id, shown=True) for row in rows),
                *(SimpleNamespace(id=site_id, shown=False) for site_id in retired),
            ],
            "FROM unified_site_names": [SimpleNamespace(site_id=FIRST, name="Aby")],
            "AS hero_filename": list(rows),
        }
    )


def test_curated_query_reuses_the_full_marker_format_and_limits_both_queries(
    tmp_path: Path, monkeypatch
):
    full = database(marker())
    monkeypatch.setattr(static, "get_session", lambda: nullcontext(full))
    exporter = static.StaticExporter(tmp_path)
    exporter._export_site_index()
    normal = json.loads((tmp_path / "sites/index.json").read_text(encoding="utf-8"))
    session = database(marker())
    rows = exporter.site_index_rows(session, curated_only=True)
    assert rows == normal["sites"]
    assert rows[0]["an"] == ["Aby"] and len(rows[0]["d"]) == 500
    assert rows[0]["im"] == "/data/images/wiki/11111111/hero.webp"
    assert rows[0]["cd"] == "Fort" and rows[0]["dc"] == [{"n": 1}]
    assert len(session.statements()) == 2
    for sql in session.statements():
        assert "us.source_id = 'ancient_nerds'" in sql
        assert "us.scope_status IS DISTINCT FROM 'retired'" in sql
    assert "ORDER BY usn.site_id, usn.name" in session.statement_with("FROM unified_site_names")
    assert "sort_order, id" in session.statement_with("AS hero_filename")
    assert not any("us.source_id = 'ancient_nerds'" in sql for sql in full.statements())


@pytest.fixture
def job(monkeypatch, tmp_path):
    from pipeline import curated_export as ce

    lock = Mock()
    lock.try_acquire.return_value = True
    lock_factory = Mock(return_value=lock)
    session = database(marker(), marker(SECOND))
    monkeypatch.setattr(ce, "InstanceLock", lock_factory)
    monkeypatch.setattr(ce, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(static.os, "geteuid", lambda: 1000, raising=False)
    return SimpleNamespace(
        module=ce,
        lock=lock,
        factory=lock_factory,
        session=session,
        manifest=tmp_path / "ancient_nerds/manifest.json",
        run=lambda action, **kw: ce.run(action, tmp_path, **kw),
    )


def test_build_is_scoped_read_only_and_verifies_all_fields(job, tmp_path, monkeypatch):
    public = tmp_path / "sites/index.json"
    public.parent.mkdir()
    public.write_bytes(b"untouched")
    current = job.run("build")
    job.factory.assert_called_once_with("rebuild-static")
    job.lock.release.assert_called_once()
    statements = job.session.statements()
    assert statements[0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    assert len(statements) == 4
    assert all("us.source_id = 'ancient_nerds'" in sql for sql in statements[1:])
    assert current["count"] == 2 and current["retired"] == 0
    assert len(current["sha256"]) == 64
    assert job.run("check") == current
    assert public.read_bytes() == b"untouched"
    assert not (tmp_path / "snapshots").exists()
    assert job.run("build") == current
    assert json.loads(job.manifest.read_bytes())["previous"] is None
    # A gallery-only edit can leave updated_at, journal and text hashes unchanged.
    job.session.answers["AS hero_filename"][0].hero_filename = "replacement.webp"
    with pytest.raises(ValueError, match="differs"):
        job.run("check")
    monkeypatch.setattr(job.module, "get_session", lambda: pytest.fail("verify touched the DB"))
    assert job.run("verify") == current


def test_retirements_and_edits_switch_atomically_and_can_be_rolled_back(job, tmp_path):
    original = job.run("build")
    job.session.answers = database(marker(card_description="New"), retired=[SECOND]).answers
    updated = job.run("build")
    assert updated["sha256"] != original["sha256"]
    assert updated["count"] == updated["retired"] == 1
    active = job.module.read_index(tmp_path)
    assert active["retired_ids"] == [SECOND]
    assert [r["cd"] for r in active["sites"]] == ["New"]
    assert active["by_source"] == {"ancient_nerds": 1}
    with pytest.raises(ValueError, match="expected"):
        job.run("rollback", expected=original["sha256"])
    assert job.run("rollback", expected=updated["sha256"]) == original
    assert job.module.read_index(tmp_path)["retired_ids"] == []
    assert job.run("verify") == original
    with pytest.raises(ValueError, match="differs"):
        job.run("check")


@pytest.mark.parametrize("problem", ["duplicate", "foreign", "absent", "retired", "empty"])
def test_invalid_populations_never_switch(job, problem):
    job.run("build")
    before = job.manifest.read_bytes()
    rows = job.session.answers["AS hero_filename"]
    if problem == "duplicate":
        rows[1] = rows[0]
    elif problem == "foreign":
        rows[0].source_id = "lyra"
    elif problem == "absent":
        rows.pop()
    elif problem == "retired":
        job.session.answers["AS shown"][1].shown = False
    else:
        job.session.answers = database().answers
    with pytest.raises(ValueError):
        job.run("build")
    assert job.manifest.read_bytes() == before
    assert job.lock.release.call_count == 2


def test_failed_switch_leaves_the_previous_version_readable(job, monkeypatch):
    current = job.run("build")
    job.session.answers = database(marker(), retired=[SECOND]).answers
    replace = os.replace

    def interrupt(src, dst):
        if dst == job.manifest:
            assert job.run("verify") == current
            raise OSError("interrupted")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        job.run("build")
    assert job.run("verify") == current
    assert job.lock.release.call_count == 2


def test_checksums_protect_current_and_rollback_target(job):
    old = job.run("build")
    job.session.answers = database(marker(), retired=[SECOND]).answers
    newer = job.run("build")
    (job.manifest.parent / (old["sha256"] + ".json")).write_bytes(b"{}")
    with pytest.raises(ValueError, match="checksum"):
        job.run("rollback", expected=newer["sha256"])
    assert job.run("verify") == newer
    (job.manifest.parent / (newer["sha256"] + ".json")).write_bytes(b"{}")
    with pytest.raises(ValueError, match="checksum"):
        job.run("verify")


def test_corrupt_manifest_cannot_be_trusted_or_replaced(job):
    job.run("build")
    data = json.loads(job.manifest.read_bytes())
    data["current"]["count"] += 1
    job.manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="count"):
        job.run("build")
    data["current"]["sha256"] = "../outside"
    job.manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="revision"):
        job.run("verify")


def test_preflight_then_lock_before_read_or_write(job, monkeypatch):
    monkeypatch.setattr(static.os, "geteuid", lambda: 0, raising=False)
    with pytest.raises(PermissionError, match="root"):
        job.run("build")
    job.factory.assert_not_called()
    monkeypatch.setattr(static.os, "geteuid", lambda: 1000)
    job.lock.try_acquire.return_value = False
    with pytest.raises(JobAlreadyRunning):
        job.run("build")
    job.lock.release.assert_not_called()
    assert not job.manifest.exists() and not job.session.statements()


def test_offline_verify_works_without_importing_the_web_app(job, tmp_path):
    current = job.run("build")
    # Importing api starts api.main, including unrelated database reads at import time.
    code = (
        f"import sys, {job.module.__name__} as ce; "
        "assert 'api.main' not in sys.modules; "
        "sys.exit(ce.main(['verify', '--output', sys.argv[1]]))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["sha256"] == current["sha256"]


def test_invalid_staged_bytes_never_reach_readers(job, monkeypatch):
    original = job.run("build")
    job.session.answers = database(marker(), retired=[SECOND]).answers
    save = static.save_json

    def damage(path, data, **kwargs):
        save(path, data, **kwargs)
        if path != job.manifest:
            path.write_bytes(b"partial")

    monkeypatch.setattr(job.module, "save_json", damage)
    with pytest.raises(ValueError, match="checksum"):
        job.run("build")
    assert job.run("verify") == original
