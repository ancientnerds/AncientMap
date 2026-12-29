"""Recorder failures must never send a previous or unfinished take to the renderer."""

import json
import subprocess
import threading
from pathlib import Path

import pytest

from pipeline.video import __main__ as cli
from pipeline.video import orchestrator


def _clips(directory, content):
    directory.mkdir(parents=True, exist_ok=True)
    for scene in cli.RECORD_SCENES.split(","):
        (directory / f"{scene}.mp4").write_bytes(content)


def _pipeline(tmp_path, monkeypatch, record, *, fail_stage=None):
    rendered = []

    def step(name, steps, log):
        if name == "one" and steps == fail_stage:
            raise OSError("worker failed")
        if steps == orchestrator.RENDER_STEPS:
            rendered.append(name)
        return True

    monkeypatch.setattr(orchestrator, "_step", step)
    monkeypatch.setattr(orchestrator, "_run_module", lambda args, log: True)
    monkeypatch.setattr(orchestrator, "record_session", record)
    monkeypatch.setattr(orchestrator, "RECORD_GATHER_S", 5)
    jobs = orchestrator.run_pipeline(
        ["one", "two"],
        tmp_path / "run.log",
        tmp_path,
        "https://example.invalid",
        lambda name: tmp_path / name,
        prep_workers=1,
        render_workers=1,
    )
    return jobs, rendered


@pytest.mark.parametrize("exit_ok", [False, True])
def test_missing_new_take_cannot_reuse_old_clips(tmp_path, monkeypatch, exit_ok):
    old = tmp_path / "one" / "clips"
    _clips(old, b"old")

    def record(targets, *args):
        for src, out in targets:
            if src.parent.name == "two":
                _clips(out, b"current")
                (out / "completed").write_text(src.as_posix(), encoding="utf-8")
        return exit_ok

    jobs, rendered = _pipeline(tmp_path, monkeypatch, record)
    assert jobs["one"].failed_stage == "record"
    assert jobs["two"].ok and rendered == ["two"]
    assert (old / "short-return.mp4").read_bytes() == b"old"
    assert (tmp_path / "two" / "clips" / "short-return.mp4").read_bytes() == b"current"


def test_partial_batch_needs_proof_for_the_exact_input(tmp_path, monkeypatch):
    def record(targets, *args):
        for src, out in targets:
            _clips(out, b"partial")
            if src.parent.name == "one":
                (out / "completed").write_text("another/site.json", encoding="utf-8")
        return False

    jobs, rendered = _pipeline(tmp_path, monkeypatch, record)
    assert all(job.failed_stage == "record" for job in jobs.values())
    assert not rendered


def test_batch_manifest_requests_a_completion_marker_per_site(tmp_path, monkeypatch):
    out = tmp_path / "new"
    src = tmp_path / "site.json"
    monkeypatch.setattr(orchestrator.shutil, "which", lambda name: "npm")
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0)
    )
    orchestrator.record_session([(src, out)], tmp_path / "run.log", tmp_path, "")
    (target,) = json.loads((tmp_path / "record-batch.json").read_text(encoding="utf-8"))
    assert target["completed"] == (out / "completed").as_posix()


@pytest.mark.parametrize(
    ("steps", "stage"),
    [(orchestrator.PREP_STEPS, "prepare"), (orchestrator.RENDER_STEPS, "render")],
)
def test_worker_exception_is_visible_and_the_next_site_runs(tmp_path, monkeypatch, steps, stage):
    def record(targets, *args):
        for _, out in targets:
            _clips(out, b"current")
        return True

    jobs, rendered = _pipeline(tmp_path, monkeypatch, record, fail_stage=steps)
    assert jobs["one"].failed_stage == stage
    assert jobs["two"].ok and rendered == ["two"]


def test_recorder_exception_finishes_render_workers(tmp_path, monkeypatch):
    def record(*args):
        raise OSError("recorder never started")

    result = []
    runner = threading.Thread(
        target=lambda: result.append(_pipeline(tmp_path, monkeypatch, record)), daemon=True
    )
    runner.start()
    runner.join(timeout=5)
    assert not runner.is_alive(), "render workers still waiting on a failed recorder"
    jobs, rendered = result[0]
    assert all(job.failed_stage == "record" for job in jobs.values())
    assert not rendered


def test_single_take_with_failed_exit_is_never_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: "npm")

    class Failed:
        returncode = 1

        def __init__(self, cmd, **kwargs):
            _clips(Path(cmd[cmd.index("--out") + 1]), b"partial")

        def communicate(self, timeout):
            return "encoder stopped", None

    monkeypatch.setattr(subprocess, "Popen", Failed)
    with pytest.raises(RuntimeError, match="recording failed"):
        cli.record_clips(tmp_path)


@pytest.mark.parametrize("worker", ["prep_workers", "render_workers"])
def test_zero_workers_do_not_report_success_for_unprocessed_sites(tmp_path, monkeypatch, worker):
    monkeypatch.setattr(orchestrator, "_step", lambda *_: True)
    monkeypatch.setattr(orchestrator, "record_session", lambda *_: True)
    with pytest.raises(ValueError, match="workers"):
        orchestrator.run_pipeline(
            ["site"], tmp_path / "log", tmp_path, "", lambda _: tmp_path, **{worker: 0}
        )


def test_repeated_names_do_not_start_competing_jobs_in_the_same_directory(tmp_path, monkeypatch):
    calls = []

    def step(name, steps, _log):
        calls.append((name, steps))
        return True

    def record(targets, *_args):
        for _, out in targets:
            _clips(out, b"fresh")
        return True

    monkeypatch.setattr(orchestrator, "_step", step)
    monkeypatch.setattr(orchestrator, "record_session", record)
    monkeypatch.setattr(orchestrator, "_run_module", lambda *_: True)
    jobs = orchestrator.run_pipeline(
        ["site", "site"], tmp_path / "log", tmp_path, "", lambda _: tmp_path
    )
    assert jobs["site"].ok
    assert calls == [("site", orchestrator.PREP_STEPS), ("site", orchestrator.RENDER_STEPS)]


@pytest.mark.parametrize("limit", [0, -1])
def test_nonpositive_limit_never_plans_one_paid_production(tmp_path, monkeypatch, limit):
    from contextlib import nullcontext
    from unittest.mock import Mock

    session = Mock()
    session.execute.return_value.mappings.return_value.all.return_value = [{"name": "one"}]
    monkeypatch.setattr(cli, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(cli.shorts_export, "ASSETS_ROOT", tmp_path)
    if limit == 0:
        assert not cli.batch_candidates(3, limit)
    else:
        with pytest.raises(ValueError, match="limit"):
            cli.batch_candidates(3, limit)
    session.execute.assert_not_called()


def test_return_only_retry_keeps_the_opening_and_drops_timed_out_output(tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    _clips(clips, b"old")
    attempts = []
    stopped = []

    class Process:
        pid = 123
        returncode = 0

        def __init__(self, cmd, **kwargs):
            output = Path(cmd[cmd.index("--out") + 1])
            attempts.append(output)
            (output / "short-return.mp4").write_bytes(b"partial" if len(attempts) == 1 else b"new")

        def communicate(self, timeout):
            if len(attempts) == 1 and not stopped:
                raise subprocess.TimeoutExpired(["npm"], timeout)
            assert timeout > 0
            return "", None

    def kill(cmd, *, timeout, check, **kwargs):
        assert check and timeout > 0
        stopped.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(cli.shutil, "which", lambda _: "npm")
    monkeypatch.setattr(subprocess, "Popen", Process)
    monkeypatch.setattr(subprocess, "run", kill)
    cli.record_clips(tmp_path, "short-return")
    assert len(set(attempts)) == 2 and len(stopped) == 1
    assert (clips / "short-opening.mp4").read_bytes() == b"old"
    assert (clips / "short-return.mp4").read_bytes() == b"new"
