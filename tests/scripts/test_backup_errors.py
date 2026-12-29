"""Use only local fixtures and shell stubs, including for destructive commands."""

import subprocess
from pathlib import Path

import pytest

from tests.scripts.test_ci_deploy import BASH

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
STUBS = """
PATH=
POSTGRES_PASSWORD=fixture
mkdir() { :; }
date() { echo today; }
cp() { echo copy; return "$COPY_CODE"; }
pg_restore() { echo restore; return "$RESTORE_CODE"; }
ls() { :; }
tail() { :; }
xargs() { echo rotate >&2; }
"""


def _run(script, tmp_path, *, copy=0, restore=0):
    source = (SCRIPTS / script).read_text(encoding="utf-8").replace("/var/www/", "./")
    setup = f"COPY_CODE={copy}\nRESTORE_CODE={restore}\n"
    return subprocess.run(
        [BASH, "--noprofile", "--norc", "-s", "--", "today"],
        input=(STUBS + setup + source).encode(),
        capture_output=True,
        cwd=tmp_path,
    )


def test_failed_backup_does_not_rotate_out_the_last_copy(tmp_path):
    path = tmp_path / "ancientnerds.com/data"
    path.mkdir(parents=True)
    (path / "contributions.json").write_bytes(b"[]")
    (tmp_path / "ancientnerds/backups/contributions").mkdir(parents=True)
    result = _run("backup_contributions.sh", tmp_path, copy=7)
    assert result.returncode == 7
    assert b"Backed up" not in result.stdout
    assert b"rotate" not in result.stderr


@pytest.mark.parametrize(("copy", "restore"), [(7, 0), (0, 9), (0, 0)])
def test_restore_reports_the_first_failing_command(tmp_path, copy, restore):
    backup = tmp_path / "ancientnerds/backups"
    backup.mkdir(parents=True)
    (backup / "contributions_today.json").write_bytes(b"[]")
    (backup / "database_today.dump").write_bytes(b"fixture")
    result = _run("vps_restore.sh", tmp_path, copy=copy, restore=restore)
    assert result.returncode == (copy or restore)
    assert (b"\nrestore\n" in result.stdout) == (copy == 0)
    assert (b"Restore complete" in result.stdout) == (copy == restore == 0)


def test_restore_cannot_succeed_when_neither_backup_exists(tmp_path):
    result = _run("vps_restore.sh", tmp_path)
    assert result.returncode != 0
    assert b"Restore complete" not in result.stdout
