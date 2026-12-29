# SPDX-License-Identifier: AGPL-3.0-only
"""The deploy's ASN download and its nginx step (.github/workflows/ci.yml).

pipeline/asn.py reads iptoasn.com's table from the bind mount ./asn. dockerd creates a missing
mount source as root, after which the deploy user could never write the download into it, so the
directory must exist before the first `docker compose up`. A corrupt download must abort the
deploy (set -e) before it replaces the old file. And a failed `nginx -t` must really restore the
previous config: until 2026-10-22 the step printed "Restoring previous config" and left the broken
file in sites-available.
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from tests.git_env import own_env

ROOT = Path(__file__).resolve().parents[2]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
LINES = [line.strip() for line in CI.splitlines()]
# Use Git Bash on Windows. The system bash.exe launches WSL, which does not
# share the Git environment of the temporary repository created below.
GIT_BASH = Path(shutil.which("git") or "git").parent.parent / "bin" / "bash.exe"
# A Git hook can resolve git.exe under mingw64/libexec/git-core. In that case
# pass the full PATH match to CreateProcess, which otherwise tries System32
# before PATH and launches WSL without the environment for the test scripts.
BASH = str(GIT_BASH) if GIT_BASH.is_file() else (shutil.which("bash") or "bash")
TAG_BODY = textwrap.dedent(CI.split("  daily-release:", 1)[1].split("run: |", 1)[1])


def _first(prefix: str) -> int:
    return next(i for i, line in enumerate(LINES) if line.startswith(prefix))


def test_the_asn_directory_exists_before_any_compose_up():
    assert _first("mkdir -p asn") < _first("docker compose up")
    assert _first("mkdir -p asn") < _first('BUILD_HASH="$HEAD_SHORT" docker compose up')


def test_the_download_is_checked_on_its_own_line_before_it_replaces_the_file():
    test = LINES.index("gzip -t asn/ip2asn-v4-u32.tsv.gz.new")
    curl = LINES.index(
        "curl -sfRL -o asn/ip2asn-v4-u32.tsv.gz.new https://iptoasn.com/data/ip2asn-v4-u32.tsv.gz"
    )
    move = LINES.index("mv asn/ip2asn-v4-u32.tsv.gz.new asn/ip2asn-v4-u32.tsv.gz")
    assert curl < test < move
    assert LINES[curl - 1] == "if ! find asn -name ip2asn-v4-u32.tsv.gz -mtime -7 | grep -q .; then"
    # After the log streaming restart: a failed download must not stop the follow_logs restart.
    assert (
        _first("nohup ./scripts/follow_logs.sh") < curl < LINES.index('echo "==> Deploy complete!"')
    )


def test_the_asn_table_reaches_the_api_and_stays_out_of_git_and_the_image():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    api = compose[compose.index("  api: &api-service") : compose.index("  api2:")]
    assert "- ./asn:/app/asn:ro" in api
    assert "asn" in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "/asn/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_a_failed_nginx_test_restores_the_previous_config_and_fails_the_deploy():
    start = LINES.index('echo "ERROR: nginx config test failed! Restoring previous config."')
    restore = [line for line in LINES[start + 1 : start + 12] if line and not line.startswith("#")]
    assert restore[:5] == [
        "git show $BEFORE:ancientnerds-nginx-config > ancientnerds-nginx-config",
        "sudo /bin/cp /var/www/ancientnerds/ancientnerds-nginx-config "
        "/etc/nginx/sites-available/ancientnerds.com",
        "sudo /usr/sbin/nginx -t",
        "git checkout -- ancientnerds-nginx-config",
        "exit 1",
    ]


def test_the_new_deploy_lines_carry_no_apostrophe():
    """The deploy body is one single-quoted ssh argument: an apostrophe would end it."""
    start = CI.index('echo "==> Refreshing the ASN database..."')
    block = CI[CI.index("# The ASN database (pipeline/asn.py)") : CI.index("mkdir -p asn")]
    block += CI[
        CI.index("# sudo may copy only the repo file") : CI.index(
            "git checkout -- ancientnerds-nginx"
        )
    ]
    block += CI[CI.rindex("# IP-to-ASN table", 0, start) : CI.index('echo "==> Deploy complete!"')]
    assert not re.search("'", block)


def test_deploy_checks_tested_commit_before_cleanup_and_after_rollout():
    assert _first("EXPECTED_SHA=${{ github.sha }}") < _first("git checkout -- .")
    assert _first('if [ "$(git rev-parse FETCH_HEAD)" != "$EXPECTED_SHA" ]') < _first(
        'echo "==> Preserving snapshots'
    )
    assert _first('git merge --ff-only "$EXPECTED_SHA"') < _first("git lfs pull")
    assert _first('test "$(git rev-parse HEAD)" = "$EXPECTED_SHA"') < _first(
        'echo "==> Applying pending SQL'
    )
    assert "git pull origin main" not in CI
    for build in (line for line in LINES if line.startswith("BUILD_HASH=")):
        assert build.startswith('BUILD_HASH="$HEAD_SHORT" ')
    assert _first("wait_api 8001") < _first('echo "==> Verifying deployed revision..."')
    assert "for port in 8000 8001" in CI.split('echo "==> Verifying deployed revision..."')[1]
    assert 'test "$served" = "$HEAD_SHORT"' in LINES
    assert 'test "$(cat ancient-nerds-map/dist/.built-commit)" = "$EXPECTED_SHA"' in LINES
    assert "an-build-hash" in CI


def _deploy_command():
    step = CI.split("- name: Deploy via SSH", 1)[1].split("  daily-release:", 1)[0]
    script = textwrap.dedent(step.split("run: |", 1)[1])
    return re.sub(r"\$\{\{[^}]+\}\}", "placeholder", script)


def test_deploy_sends_a_single_script_and_all_shell_bodies_parse():
    command = _deploy_command()
    *args, remote = shlex.split(command)
    assert args[-1] == "placeholder@placeholder"
    assert remote.startswith("set -e\n") and remote.rstrip().endswith("exit 0")
    for script in (command, remote, TAG_BODY):
        subprocess.run([BASH, "-n"], input=script.encode(), check=True)


@pytest.mark.parametrize(
    ("primary", "secondary", "expected"),
    [
        ("abc12345", "abc12345", []),
        ("old", "abc12345", ["api", "lyra", "ssr"]),
        ("abc12345", "old", ["api", "lyra", "ssr"]),
        ("down", "abc12345", ["api", "lyra", "ssr"]),
        ("abc12345", "down", ["api", "lyra", "ssr"]),
    ],
)
def test_retry_with_empty_git_diff_checks_both_running_replicas(primary, secondary, expected):
    remote = shlex.split(_deploy_command())[-1]
    guard = remote[remote.index('REBUILD=""') : remote.index("# The research worker shares")]
    assert "'" not in guard
    mock = r"""
    CHANGED=""
    git() { echo abc12345; }
    curl() {
      case "$*" in
        *:8000/*) value=$PRIMARY ;;
        *:8001/*) value=$SECONDARY ;;
        *) exit 99 ;;
      esac
      # Even a failed transfer with a valid-looking partial response is drift.
      if [ "$value" = down ]; then echo '{"commit":"abc12345"}'; return 22; fi
      printf '{"commit":"%s"}\n' "$value"
    }
    """
    result = subprocess.run(
        [BASH, "-es"],
        input=(mock + guard + 'echo "services=$REBUILD"\n').encode(),
        env={**own_env(), "PRIMARY": primary, "SECONDARY": secondary},
        capture_output=True,
        check=True,
    )
    assert result.stdout.decode().split("services=")[-1].split() == expected


def test_final_verification_rejects_failed_transfer_even_with_expected_commit():
    remote = shlex.split(_deploy_command())[-1]
    verify = remote[remote.index('echo "==> Verifying deployed revision..."') :]
    probes = verify[verify.index("for port in") : verify.index("# Sitemaps")]
    mock = """
    HEAD_SHORT=abc12345
    curl() { echo '{"commit":"abc12345"}'; [[ "$*" != *:8001/* ]]; }
    jq() { read -r body; echo abc12345; }
    """
    result = subprocess.run([BASH, "-es"], input=(mock + probes).encode(), capture_output=True)
    assert b"API 8000 reports abc12345" in result.stdout
    assert result.returncode != 0


def test_daily_tag_requires_success_and_allows_skipped_optional_ancestors():
    job = CI.split("  daily-release:", 1)[1]
    assert "needs: [deploy]" in job
    assert "if: always() && !cancelled() && needs.deploy.result == 'success'" in job
    assert "ref: ${{ github.sha }}" in job


@pytest.fixture(params=["UTC-14", "UTC+12"])
def far_zone(request, monkeypatch):
    """14 hours ahead of UTC and 12 behind: at every moment one of them has another date."""
    monkeypatch.setenv("TZ", request.param)


@pytest.fixture
def release_job(tmp_path):
    """Run the actual daily job with a local remote and an offline gh stand-in."""
    env = {**own_env(), "GIT_ALLOW_PROTOCOL": "file"}

    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=tmp_path, env=env, text=True, encoding="utf-8"
        ).strip()

    git("init", "--quiet")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.org")
    git("commit", "--allow-empty", "-m", "initial")
    git("tag", "v1.4.9")
    git("init", "--bare", "remote.git")
    git("remote", "add", "origin", "./remote.git")
    git("commit", "--allow-empty", "-m", "candidate")
    # Model yesterday's release independently of the test commit's timestamp.
    env["GIT_COMMITTER_DATE"] = "2024-01-01T00:00:00Z"
    git("tag", "-a", "-m", "prior", "v1.4.10")
    del env["GIT_COMMITTER_DATE"]

    def run(commit, interrupt=False, api_error=False):
        mock = """
        gh() {
          case "$1 $2" in
            "release view") test -f published ;;
            "api repos/test/repo/releases?per_page=100")
              test "$API_ERROR" = no || return 7
              if test -f published; then echo v1.4.11; fi ;;
            "release create")
              echo "$@" >> attempts
              test "$3" = v1.4.11 || exit 3
              test "$INTERRUPT" = no || exit 4
              echo "$@" >> published ;;
            *) exit 5 ;;
          esac
        }
        """
        return subprocess.run(
            [BASH, "-es"],
            input=(mock + TAG_BODY).encode(),
            cwd=tmp_path,
            env={
                **env,
                "GITHUB_SHA": commit,
                "GITHUB_REPOSITORY": "test/repo",
                "INTERRUPT": "yes" if interrupt else "no",
                "API_ERROR": "yes" if api_error else "no",
            },
            capture_output=True,
        )

    return git, run


def test_tag_is_bound_to_commit_and_can_resume_after_interrupted_publication(
    far_zone, tmp_path, release_job
):
    git, run = release_job
    sha = git("rev-parse", "HEAD")
    assert run("0" * 40).returncode != 0
    assert git("tag", "--list", "v1.4.11") == ""
    assert run(sha, interrupt=True).returncode == 4
    assert git("rev-list", "-n1", "v1.4.11") == sha
    assert run(sha).returncode == 0
    assert run(sha).returncode == 0
    assert len((tmp_path / "published").read_text().splitlines()) == 1
    assert git("tag", "--list", "v1.4.12") == ""


@pytest.mark.parametrize("kind", ["lightweight", "different-author", "different-message"])
def test_unpublished_manual_tag_is_never_released(tmp_path, release_job, kind):
    git, run = release_job
    tag = "v1.4.11"
    if kind == "lightweight":
        git("tag", tag)
    elif kind == "different-author":
        git("tag", "-a", tag, "-m", tag)
    else:
        git("config", "user.name", "github-actions[bot]")
        git("config", "user.email", "github-actions[bot]@users.noreply.github.com")
        git("tag", "-a", tag, "-m", "manual")
    git("push", "--quiet", "origin", tag)
    assert run(git("rev-parse", "HEAD")).returncode != 0
    assert not (tmp_path / "attempts").exists()


@pytest.mark.parametrize("reason", ["later-deploy", "tag-moved", "api-error"])
def test_interrupted_release_does_not_publish_an_unverified_target(tmp_path, release_job, reason):
    git, run = release_job
    sha = git("rev-parse", "HEAD")
    assert run(sha, interrupt=True).returncode == 4
    if reason == "later-deploy":
        git("commit", "--allow-empty", "-m", "newer candidate")
    elif reason == "tag-moved":
        git("--git-dir=remote.git", "update-ref", "refs/tags/v1.4.11", sha)
    result = run(git("rev-parse", "HEAD"), api_error=reason == "api-error")
    assert result.returncode != 0
    if reason != "api-error":
        assert b"v1.4.11" in result.stdout + result.stderr
    assert len((tmp_path / "attempts").read_text().splitlines()) == 1
    assert git("tag", "--list", "v1.4.12") == ""


def test_finished_paper_audio_reaches_nginx_and_survives_a_deploy():
    # Lyra writes the MP3 in its container, nginx serves the host folder, and the deploy
    # cleans public/data/ of everything that is neither tracked nor ignored.
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    lyra = compose[compose.index("\n  lyra:") : compose.index("\n  webcam-proxy:")]
    assert "- ./public/data/audio:/app/public/data/audio" in lyra
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "public/data/audio/" in ignored
    created, opened = _first("mkdir -p public/data/audio"), _first("chmod a+w public/data/audio")
    assert created < opened < _first("docker compose up")
