# SPDX-License-Identifier: AGPL-3.0-only
"""Source selection must protect stored sites before any destructive loader work."""

import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline import backup
from pipeline import unified_loader as loader
from pipeline.config import settings
from tests.fake_sql import RecordingSession


@pytest.fixture
def job(tmp_path, monkeypatch):
    session = RecordingSession(
        {"INSERT INTO unified_sites": [("site",)], "UPDATE source_meta": [("pleiades",)]}
    )
    monkeypatch.setattr(loader, "get_session", lambda: session)
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)
    monkeypatch.setattr(
        loader,
        "SOURCE_CONFIG",
        {key: loader.SOURCE_CONFIG[key] for key in ("ancient_nerds", "pleiades")},
    )
    run = loader.UnifiedLoader(skip_backup=True)
    run.raw_dir = tmp_path
    inputs = tmp_path / "pleiades"
    inputs.mkdir()
    csv = inputs / "pleiades-places.csv"
    csv.write_text("id,title,reprLat,reprLong,country\n1,Rome,41,12,Italy\n", encoding="utf-8")
    return SimpleNamespace(session=session, run=run, csv=csv)


def test_loader_reads_the_ingesters_configured_directory(job):
    assert loader.UnifiedLoader().raw_dir == job.csv.parent.parent


@pytest.mark.parametrize(
    "source", ["ancient_nerds", "community", "ancient_nerds_community", "lyra", "typo", ""]
)
def test_refuse_protected_unknown_and_empty_selectors_before_side_effects(job, source):
    with pytest.raises(ValueError):
        job.run.load_all(source_filter=source)
    assert not job.session.log


def test_full_load_replaces_only_the_selected_unprotected_sources(job):
    job.run.load_all()
    deleted = [params["sid"] for sql, params in job.session.log if "DELETE FROM" in sql]
    assert deleted == list(job.run.stats) == ["pleiades"]
    assert job.run.stats["pleiades"]["count"] == 1


def test_loader_verifies_exactly_the_api_site_owned_fk_exceptions():
    # The import contract forbids importing the API from the pipeline itself.
    from api.boot_schema import FK_POLICY

    exceptions = FK_POLICY.satisfied_sql.split("NOT IN (", 1)[1].split(")", 1)[0]
    assert loader.SITE_OWNED_CASCADE_TABLES == set(re.findall(r"'([a-z_]+)'", exceptions))


def test_an_insert_that_accepts_no_rows_cannot_replace_the_source(job):
    job.session.answers["INSERT INTO unified_sites"] = []
    with pytest.raises(RuntimeError, match="pleiades"):
        job.run.load_all()
    assert job.session.rollbacks == 1


def test_a_suppressed_metadata_update_cannot_report_success(job):
    job.session.answers["UPDATE source_meta"] = []
    with pytest.raises(RuntimeError, match="pleiades"):
        job.run.load_all()
    assert job.session.rollbacks == 1


def test_unknown_batch_size_cannot_be_credited_as_a_success(job, monkeypatch):
    # DBAPI uses -1 when the number of rows affected is unknown.
    monkeypatch.setattr(loader, "affected_rows", Mock(side_effect=[-1, 1]))
    with pytest.raises(RuntimeError, match="pleiades"):
        job.run.load_all()
    assert job.session.rollbacks == 1


def test_loader_respects_the_connection_statement_timeout(job):
    job.run.load_all("pleiades")
    assert not any("statement_timeout" in sql for sql in job.session.statements())


@pytest.mark.parametrize("source", [None, "pleiades"])
@pytest.mark.parametrize("problem", ["missing", "empty", "no_parser"])
def test_invalid_input_never_starts_a_reload(job, source, problem):
    if problem == "missing":
        job.csv.unlink()
    elif problem == "empty":
        job.csv.write_bytes(b"")
    else:
        loader.SOURCE_CONFIG["pleiades"] = {**loader.SOURCE_CONFIG["pleiades"], "format": "bad"}
    with pytest.raises((FileNotFoundError, ValueError), match="pleiades"):
        job.run.load_all(source_filter=source)
    assert not job.session.log


def test_an_already_loaded_source_needs_no_raw_file(job):
    job.csv.unlink()
    job.session.answers["GROUP BY source_id"] = [SimpleNamespace(source_id="pleiades", count=9)]
    job.run.load_all(skip_loaded=True, source_filter="pleiades")
    assert job.run.stats["pleiades"]["skipped"]
    assert not any("DELETE FROM" in sql for sql in job.session.statements())


def test_failed_backup_aborts_before_entering_a_session(job, monkeypatch):
    job.run.skip_backup = False
    monkeypatch.setattr(backup, "BACKUP_DIR", job.csv.parent / "backups")
    monkeypatch.setattr(backup, "DATA_DIR", job.csv.parent)
    monkeypatch.setattr(backup.subprocess, "run", Mock(side_effect=FileNotFoundError("pg_dump")))
    with pytest.raises(RuntimeError, match="pg_dump"):
        job.run.load_all(source_filter="pleiades")
    assert not job.session.log


def test_parse_failure_propagates_to_the_build_script(job, monkeypatch):
    monkeypatch.setattr(job.run, "_parse_csv", Mock(side_effect=ValueError("broken row")))
    with pytest.raises(RuntimeError, match="pleiades"):
        job.run.load_all(source_filter="pleiades")
    assert job.run.stats["pleiades"] == {"success": False, "error": "broken row"}


def test_previous_full_load_cannot_disable_the_next_single_source_replacement(job):
    job.run.load_all()
    job.session.log.clear()
    job.run.load_all(source_filter="pleiades")
    assert any(
        "DELETE FROM unified_sites WHERE source_id = :sid" in s for s in job.session.statements()
    )


def test_a_failed_country_lookup_is_distinct_from_no_country(monkeypatch):
    record = {"lat": 1.0, "lon": 2.0}
    monkeypatch.setattr(loader, "lookup_country", Mock(return_value=None))
    assert loader.enrich_country(record).get("country") is None
    monkeypatch.setattr(loader, "lookup_country", Mock(side_effect=RuntimeError("bad geometry")))
    with pytest.raises(RuntimeError, match="bad geometry"):
        loader.enrich_country(record)
