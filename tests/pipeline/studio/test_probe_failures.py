"""The status shown by local probes must describe the process that actually ran."""

import os
import subprocess
import sys
import time

import pytest

from pipeline.studio import cli_mcode, doctor, mcode
from pipeline.studio.errors import StudioError

#: What the installed CLI's batch wrapper starts: a process of its own that holds the output it
#: inherited and beats into the file it is given, for longer than any bound a test sets.
HUNG_CHILD = """
import pathlib, sys, time
for _ in range(400):
    with pathlib.Path(sys.argv[1]).open("a") as beats:
        beats.write(".")
    time.sleep(0.1)
"""


def _answers(monkeypatch, *, code=0, stdout="", stderr=""):
    """Every probe starts a process that wrote this and ended with `code`."""

    class Ended:
        returncode = code

        def __init__(self, _command, **streams):
            streams["stdout"].write(stdout)
            streams["stderr"].write(stderr)

        def wait(self, timeout):
            assert timeout == doctor.PROBE_TIMEOUT_S
            return code

        def poll(self):
            return code

    monkeypatch.setattr(subprocess, "Popen", Ended)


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
    _answers(monkeypatch, code=exit_code, stdout=stdout, stderr="error")
    with pytest.raises(StudioError, match="version"):
        cli_mcode.cmd_probe(None)
    assert not probe


def test_a_hung_cli_behind_its_wrapper_is_given_up_at_the_bound(tmp_path, monkeypatch, probe):
    """Killing the wrapper alone leaves its child running, with the output still open."""
    child, beats = tmp_path / "child.py", tmp_path / "beats.txt"
    child.write_text(HUNG_CHILD, encoding="utf-8")
    call = f'"{sys.executable}" "{child}" "{beats}"'
    if os.name == "nt":
        wrapper = tmp_path / "mcode.cmd"
        wrapper.write_text(f"@echo off\nCALL {call}\n", encoding="utf-8")
    else:
        wrapper = tmp_path / "mcode"
        wrapper.write_text(f"#!/bin/sh\n{call}\nexit $?\n", encoding="utf-8")
        wrapper.chmod(0o755)
    monkeypatch.setattr(mcode, "exe", lambda: wrapper)
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT_S", 5)
    began = time.monotonic()
    with pytest.raises(StudioError, match="version gave no answer within 5 s"):
        cli_mcode.cmd_probe(None)
    assert time.monotonic() - began < 25  # the child beats for 40 s
    assert not probe
    seen = beats.stat().st_size
    time.sleep(1)
    assert beats.stat().st_size == seen > 0


def test_probe_uses_one_quota_read_for_the_display_and_decision(monkeypatch, probe):
    values = iter([8.0, 90.0])
    monkeypatch.setattr(mcode, "weekly_remaining_percent", lambda: next(values))
    _answers(monkeypatch, stdout="1.2.3")
    assert cli_mcode.cmd_probe(None) == 0
    assert probe[0]["version"] == "1.2.3"
    assert probe[0]["weekly_remaining_percent"] == 8.0
    assert probe[0]["quota_stopped"] and next(values) == 90.0


def test_failed_ssh_never_reports_reachable(monkeypatch):
    _answers(monkeypatch, code=255)
    result = doctor._ssh()
    assert not result.ok
    assert "255" in result.detail and "reachable" not in result.detail


def test_missing_ssh_executable_is_a_failed_probe(monkeypatch):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("ssh is unavailable")

    monkeypatch.setattr(subprocess, "Popen", missing)
    result = doctor._ssh()
    assert not result.ok and "ssh is unavailable" in result.detail


def test_a_failed_gpu_probe_cannot_pass_on_partial_stdout(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda _: "fake")
    _answers(monkeypatch, code=2, stdout=doctor.GPU_NAME)
    result = doctor._nvidia_smi()
    assert not result.ok and "exit 2" in result.detail
