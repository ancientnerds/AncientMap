# SPDX-License-Identifier: AGPL-3.0-only
"""A failed database backup must never authorise the unified loader to proceed."""

import subprocess
from contextlib import nullcontext
from datetime import datetime
from unittest.mock import Mock

import pytest

from pipeline import backup
from pipeline.config import DatabaseSettings, settings


@pytest.fixture(autouse=True)
def workspace(monkeypatch, tmp_path):
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(backup, "DATA_DIR", tmp_path / "data")
    database = DatabaseSettings(
        _env_file=None, host="db.invalid", port=6543, user="loader", db="sample", password=""
    )
    monkeypatch.setattr(settings, "database", database)
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=FileNotFoundError("missing tool")))


@pytest.mark.parametrize("failure", ["missing", "partial", "empty"])
def test_failed_dump_is_not_a_backup(monkeypatch, failure):
    def dump(command, *, stdout, **kwargs):
        if failure == "missing":
            raise FileNotFoundError("missing pg_dump")
        if failure == "partial":
            stdout.write(b"incomplete")
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", dump)
    result = backup.create_backup(include_contributions=False)
    assert not result.success and "pg_dump" in result.error
    assert result.database_path is None
    assert backup.list_backups() == []


def test_second_failed_dump_cannot_truncate_previous_archive(monkeypatch):
    fixed = datetime(2026, 12, 29, 11)
    monkeypatch.setattr(backup, "datetime", Mock(now=lambda: fixed))
    backup.BACKUP_DIR.mkdir()
    existing = backup.BACKUP_DIR / "database_20261229_110000.dump"
    existing.write_bytes(b"valid")
    result = backup.create_backup(include_contributions=False)
    assert existing.read_bytes() == b"valid"
    assert not result.success


def test_no_contributions_is_optional_only_when_there_is_a_database_backup():
    result = backup.create_backup(include_db=False)
    assert not result.success and "contributions" in result.error


def test_no_backup_component_selected_cannot_report_success():
    assert not backup.create_backup(include_db=False, include_contributions=False).success
    assert not backup.restore_backup("abc", restore_db=False, restore_contributions=False)


def test_missing_contributions_stops_a_combined_restore_before_pg_restore():
    backup.BACKUP_DIR.mkdir()
    (backup.BACKUP_DIR / "database_abc.dump").write_bytes(b"archive")
    backup.restore_backup("abc")
    assert subprocess.run.call_count == 0


@pytest.fixture
def postgres(monkeypatch):
    """pg_dump writes an archive, pg_restore succeeds. Lists the tools called."""
    tools = []

    def run(command, *, stdout=None, **kwargs):
        tools.append(command[0])
        if stdout is not None:
            stdout.write(b"archive")

    monkeypatch.setattr(subprocess, "run", run)
    return tools


@pytest.mark.parametrize("include", [True, False], ids=["new-install", "left-out"])
def test_default_restore_accepts_a_backup_that_never_held_contributions(postgres, include):
    result = backup.create_backup(include_contributions=include)
    assert result.success and result.contributions_path is None
    assert backup.restore_backup(result.backup_id)
    assert postgres == ["pg_dump", "pg_restore"]


def test_default_restore_refuses_a_backup_that_lost_its_contributions(postgres):
    backup.DATA_DIR.mkdir()
    (backup.DATA_DIR / "contributions.json").write_bytes(b"[]")
    result = backup.create_backup()
    result.contributions_path.unlink()
    assert not backup.restore_backup(result.backup_id)
    assert postgres == ["pg_dump"]


def test_contributions_alone_cannot_be_restored_from_a_backup_without_them(postgres):
    result = backup.create_backup()
    assert not backup.restore_backup(result.backup_id, restore_db=False)


def test_cleanup_removes_the_record_of_a_backup_with_its_last_file(monkeypatch, postgres):
    clock = iter(datetime(2026, 12, 29, hour) for hour in (10, 11))
    monkeypatch.setattr(backup, "datetime", Mock(now=lambda: next(clock)))
    backup.create_backup()
    kept = backup.create_backup()
    backup.cleanup_old_backups(keep_count=1)
    assert [timestamp for timestamp, _ in backup.list_backups()] == [kept.backup_id]
    assert all(kept.backup_id in path.name for path in backup.BACKUP_DIR.iterdir())
    assert backup.restore_backup(kept.backup_id)


def test_dump_and_restore_use_the_same_database_as_the_loader(monkeypatch):
    commands = []

    def run(command, *, check, stdout=None, **kwargs):
        assert check
        commands.append(command)
        if stdout is not None:
            stdout.write(b"archive")

    monkeypatch.setattr(subprocess, "run", run)
    result = backup.create_backup(include_contributions=False)
    assert result.success and result.database_path.read_bytes() == b"archive"
    assert backup.restore_backup(result.backup_id, restore_contributions=False)
    assert [cmd[0] for cmd in commands] == ["pg_dump", "pg_restore"]
    for cmd in commands:
        assert cmd[cmd.index("-h") + 1] == "db.invalid"
        assert cmd[cmd.index("-p") + 1] == "6543"
        assert cmd[cmd.index("-U") + 1] == "loader"
        assert "sample" in cmd


@pytest.mark.parametrize("missing", ["dump", "pg_restore", "contributions"])
def test_requested_restore_cannot_succeed_without_its_input_or_tool(missing):
    if missing == "pg_restore":
        backup.BACKUP_DIR.mkdir()
        (backup.BACKUP_DIR / "database_abc.dump").write_bytes(b"archive")
    assert not backup.restore_backup(
        "abc",
        restore_db=missing != "contributions",
        restore_contributions=missing == "contributions",
    )


def test_failed_database_restore_does_not_replace_contributions():
    backup.BACKUP_DIR.mkdir()
    backup.DATA_DIR.mkdir()
    (backup.BACKUP_DIR / "contributions_abc.json").write_text("[]", encoding="utf-8")
    current = backup.DATA_DIR / "contributions.json"
    current.write_text("[1]", encoding="utf-8")
    backup.restore_backup("abc")
    assert current.read_bytes() == b"[1]"


@pytest.mark.parametrize("data", [b"", b"[", b"null", b"[1]"])
def test_invalid_contributions_cannot_be_published(data):
    backup.DATA_DIR.mkdir()
    current = backup.DATA_DIR / "contributions.json"
    current.write_bytes(data)
    result = backup.create_backup(include_db=False)
    assert not result.success and not backup.list_backups()


@pytest.mark.parametrize("data", [b"", b"[", b"null", b"[1]"])
def test_invalid_contributions_cannot_be_restored(data):
    backup.DATA_DIR.mkdir()
    backup.BACKUP_DIR.mkdir()
    current = backup.DATA_DIR / "contributions.json"
    current.write_bytes(b"[]")
    (backup.BACKUP_DIR / "contributions_abc.json").write_bytes(data)
    assert not backup.restore_backup("abc", restore_db=False)
    assert current.read_bytes() == b"[]"


def test_existing_contributions_archive_cannot_be_overwritten(monkeypatch):
    fixed = datetime(2026, 12, 29, 11)
    monkeypatch.setattr(backup, "datetime", Mock(now=lambda: fixed))
    backup.DATA_DIR.mkdir()
    current = backup.DATA_DIR / "contributions.json"
    data = b'[\r\n  {"id": 1}\r\n]'
    current.write_bytes(data)
    result = backup.create_backup(include_db=False)
    assert result.success
    current.write_bytes(b"[]")
    assert not backup.create_backup(include_db=False).success
    assert backup.restore_backup(result.backup_id, restore_db=False)
    assert current.read_bytes() == data


@pytest.mark.parametrize("success", [True, False])
def test_ingest_cli_reports_a_failed_source_to_its_caller(monkeypatch, success):
    pytest.importorskip("rich", reason="Pipeline CLI dependency from requirements-pipeline.txt")
    from click.testing import CliRunner

    from pipeline import main

    ingester = Mock()
    ingester.run.return_value = main.IngesterResult(source_id="pleiades", success=success)
    monkeypatch.setitem(main.INGESTERS, "pleiades", lambda: nullcontext(ingester))
    result = CliRunner().invoke(main.cli, ["ingest", "pleiades", "--skip-fetch"])
    ingester.run.assert_called_once()
    assert result.exit_code == (0 if success else 1)


@pytest.mark.parametrize("args", [["create"], ["restore", "abc", "--yes"]])
def test_backup_cli_reports_failed_operations_to_its_caller(args):
    pytest.importorskip("rich", reason="Pipeline CLI dependency from requirements-pipeline.txt")
    from click.testing import CliRunner

    from pipeline.main import cli

    result = CliRunner().invoke(cli, ["backup", *args])
    assert result.exit_code == 1
    assert "failed" in result.output.lower()
