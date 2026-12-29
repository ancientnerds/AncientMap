# SPDX-License-Identifier: AGPL-3.0-only
"""A push to main is a live deploy: the hook must run the one check command and obey it."""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.git_env import own_env

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("git-lfs") is None, reason="git-lfs is not installed")


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        cwd=cwd,
        env=own_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.fixture
def push(tmp_path):
    """Push a throwaway repository, whose check command ends with `status`, to `branch`."""
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    assert _git(tmp_path, "init", "-q", "--bare", str(remote)).returncode == 0
    assert _git(tmp_path, "init", "-q", "-b", "main", str(work)).returncode == 0
    (work / "scripts").mkdir()
    (work / "hooks").mkdir()
    hook = work / "hooks" / "pre-push"
    hook.write_bytes((ROOT / ".githooks" / "pre-push").read_bytes())
    hook.chmod(0o755)

    def run(status: int, branch: str, *, dirty: bool = False):
        check = work / "scripts" / "check.sh"
        check.write_bytes(f"echo the-check-ran\necho ran >> ../ran\nexit {status}\n".encode())
        assert _git(work, "add", "-A").returncode == 0
        assert _git(work, "commit", "-q", "-m", "a").returncode == 0
        if dirty:
            check.write_bytes(b"exit 0\n")
        done = _git(
            work, "-c", "core.hooksPath=hooks", "push", str(remote), f"HEAD:refs/heads/{branch}"
        )
        arrived = _git(remote, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")
        return done, arrived.returncode == 0, (tmp_path / "ran").exists()

    return run


def test_red_check_blocks_a_push_to_main(push):
    done, arrived, ran = push(1, "main")
    assert ran, done.stderr
    assert done.returncode != 0 and not arrived
    assert "the-check-ran" in done.stderr


def test_green_check_lets_a_push_to_main_through(push):
    done, arrived, ran = push(0, "main")
    assert ran and arrived and done.returncode == 0, done.stderr


def test_uncommitted_change_blocks_before_the_check(push):
    done, arrived, ran = push(0, "main", dirty=True)
    assert done.returncode != 0 and not arrived and not ran
    assert "working tree differs" in done.stderr


def test_other_branches_skip_the_check(push):
    done, arrived, ran = push(1, "topic")
    assert arrived and not ran and done.returncode == 0, done.stderr
