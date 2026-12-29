"""Use recorded probe output only. No FFmpeg process or video is needed."""

import subprocess
from pathlib import Path

import pytest

from pipeline.video import shorts_audit as audit
from pipeline.video import shorts_render

VIDEO = Path("example.mp4")
LUFS = "Integrated loudness:\n    I: -14.0 LUFS\n    Peak: -1.5 dBFS\n"
LEVEL = "max_volume: -91.0 dB"
LUMA = "frame:0 pts_time:0\nlavfi.signalstats.YAVG=45\n"


def _ffmpeg(monkeypatch, *, stdout="", stderr="", code=0):
    def run(cmd, *, check=False, **kwargs):
        result = subprocess.CompletedProcess(cmd, code, stdout, stderr)
        if check:
            result.check_returncode()
        return result

    monkeypatch.setattr(subprocess, "run", run)


@pytest.mark.parametrize(
    ("probe", "args"),
    [
        (audit._luma_samples, ()),
        (audit._frame_diffs, ()),
        (audit._max_volume, (0.0, 0.3)),
        (audit._loudness, ()),
        (shorts_render.measure_lufs, ()),
    ],
)
def test_nonzero_exit_invalidates_even_plausible_partial_measurements(monkeypatch, probe, args):
    stdout = bytes(54 * 96 * 2) if probe is audit._frame_diffs else LUMA
    _ffmpeg(monkeypatch, stdout=stdout, stderr=LUFS + LEVEL, code=1)
    with pytest.raises(subprocess.CalledProcessError):
        probe(VIDEO, *args)


@pytest.mark.parametrize("stdout", ["", LUMA + "frame:1 pts_time:0.25\n"])
def test_missing_luma_is_not_proof_of_no_black_frames(monkeypatch, stdout):
    _ffmpeg(monkeypatch, stdout=stdout)
    with pytest.raises(RuntimeError, match="luma"):
        audit._luma_samples(VIDEO)


def test_missing_frames_are_not_proof_of_motion(monkeypatch):
    _ffmpeg(monkeypatch, stdout=b"")
    with pytest.raises(RuntimeError, match="frames"):
        audit._frame_diffs(VIDEO)


def test_missing_volume_is_not_proof_of_silence(monkeypatch):
    _ffmpeg(monkeypatch, stderr="no audio samples")
    with pytest.raises(RuntimeError, match="max_volume"):
        audit._max_volume(VIDEO, 0, 0.3)
    _ffmpeg(monkeypatch, stderr=LEVEL)
    assert audit._max_volume(VIDEO, 0, 0.3) == -91.0


@pytest.mark.parametrize("old", [True, False])
def test_empty_frame_extraction_cannot_reuse_an_old_loop_image(tmp_path, monkeypatch, old):
    path = tmp_path / "audit_last.png"
    if old:
        path.write_bytes(b"old")
    _ffmpeg(monkeypatch)
    with pytest.raises(RuntimeError, match="frame"):
        audit._frame(VIDEO, "-", path)
    if old:
        assert path.read_bytes() == b"old"


@pytest.mark.parametrize("bad", ["I: -14 LUFS Peak: -1 dBFS", "Integrated loudness:\n I: -14 LUFS"])
def test_loudness_requires_the_final_summary_and_peak(monkeypatch, bad):
    _ffmpeg(monkeypatch, stderr=bad)
    with pytest.raises(RuntimeError, match="loudness|peak"):
        audit._loudness(VIDEO)
    _ffmpeg(monkeypatch, stderr=LUFS)
    assert audit._loudness(VIDEO) == (-14, -1.5)
