"""The status shown by local probes must describe the process that actually ran."""

import subprocess

import pytest

from pipeline.studio import cli_mcode, doctor, mcode
from pipeline.studio.errors import StudioError


@pytest.fixture
def probe(tmp_path, monkeypatch):
    results = []
    monkeypatch.setattr(mcode, "exe", lambda: tmp_path / "mcode.cmd")
    monkeypatch.setattr(mcode, "weekly_remaining_percent", lambda: 10.0)
    monkeypatch.setattr(mcode, "tree_state", lambda _: [])
    monkeypatch.setattr(cli_mcode.config, "studio_assets", lambda: tmp_path)
    monkeypatch.setattr(cli_mcode, "_print", results.append)
    return results


@pytest.mark.parametrize("exit_code,stdout", [(1, "1.2.3"), (0, " ")])
def test_missing_or_failed_version_is_not_a_healthy_probe(monkeypatch, probe, exit_code, stdout):
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, exit_code, stdout, "error")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(StudioError, match="version"):
        cli_mcode.cmd_probe(None)
    assert not probe


def test_hung_version_probe_is_a_bounded_studio_error(monkeypatch, probe):
    def run(args, **kwargs):
        assert kwargs["timeout"] > 0
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(StudioError, match="version"):
        cli_mcode.cmd_probe(None)


def test_probe_uses_one_quota_read_for_the_display_and_decision(monkeypatch, probe):
    values = iter([8.0, 90.0])
    monkeypatch.setattr(mcode, "weekly_remaining_percent", lambda: next(values))
    monkeypatch.setattr(
        subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 0, "1.2.3", "")
    )
    assert cli_mcode.cmd_probe(None) == 0
    assert probe[0]["weekly_remaining_percent"] == 8.0
    assert probe[0]["quota_stopped"] and next(values) == 90.0


def test_failed_ssh_never_reports_reachable(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 255, "", "")
    )
    result = doctor._ssh()
    assert not result.ok
    assert "255" in result.detail and "reachable" not in result.detail


def test_missing_ssh_executable_is_a_failed_probe(monkeypatch):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("ssh is unavailable")

    monkeypatch.setattr(subprocess, "run", missing)
    result = doctor._ssh()
    assert not result.ok and "ssh is unavailable" in result.detail


def test_a_failed_gpu_probe_cannot_pass_on_partial_stdout(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda _: "fake")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **_: subprocess.CompletedProcess(args, 2, doctor.GPU_NAME, ""),
    )
    result = doctor._nvidia_smi()
    assert not result.ok and "exit 2" in result.detail
