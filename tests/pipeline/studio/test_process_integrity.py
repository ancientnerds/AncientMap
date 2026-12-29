"""Malformed local and remote process outcomes must not count as a successful run."""

import json

import pytest

from pipeline.studio import (
    captures,
    cli_episode,
    episode,
    ledger,
    ledger_client,
    mcode,
    package,
    remote,
    review,
    script,
)
from pipeline.studio.capture.manifest import CaptureError, build_manifest
from pipeline.studio.episode import EpisodeWorkspace
from pipeline.studio.errors import StudioError
from pipeline.studio.paper import images, publish
from pipeline.studio.paper.workspace import write_json
from tests.pipeline.studio import script_fixtures
from tests.pipeline.studio import test_cli_episode as episode_fx
from tests.pipeline.studio import test_ledger as ledger_fx
from tests.pipeline.studio import test_mcode as mcode_fx
from tests.pipeline.studio import test_script as script_fx
from tests.pipeline.studio.capture import test_capture_manifest as manifest_fx


@pytest.mark.parametrize("body", [b'{"ok":"false"}', b'{"ok":1}', b"{}", b"[]", b""])
def test_unconfirmed_ledger_write_is_unknown(monkeypatch, body):
    seen = []

    def fake(module, args, **kwargs):
        seen.append(args)
        return remote.RemoteResult(0, body, "")

    monkeypatch.setattr(remote, "run_module", fake)
    with pytest.raises(remote.RemoteOutcomeUnknown, match="studio_episodes"):
        ledger_client.record_remote(ledger_fx.ROW)
    assert seen == [["--record"]]


@pytest.mark.parametrize("write", [True, False])
def test_paper_outcome_needs_a_boolean(write):
    result = remote.RemoteResult(0, b'{"ok":"false"}', "")
    with pytest.raises(remote.RemoteOutcomeUnknown if write else remote.RemoteError):
        publish.outcome_of(result, write=write)


@pytest.mark.parametrize("bad", [float("inf"), float("nan")])
def test_an_unmeasured_duration_cannot_be_recorded(bad):
    with pytest.raises(ledger.LedgerError, match="duration_s"):
        ledger.row_from_json({**ledger_fx.ROW, "duration_s": bad})


def test_nonfinite_beat_length_is_a_validation_error():
    errors = script_fx._errors(lambda data: data["beats"][2].update(min_s=float("nan")))
    assert any("min_s must be a number" in reason for reason in errors)


def test_nonfinite_gain_is_a_validation_error():
    music = episode.music_config("track.mp3", "Track")
    music["gainDb"] = float("-inf")
    assert any("gainDb" in reason for reason in episode.music_problems(music))


@pytest.mark.parametrize(
    "change",
    [
        {"fps": float("nan")},
        {"duration_s": float("inf")},
        {"events": [{"name": "a", "t": float("nan")}]},
    ],
)
def test_nonfinite_capture_time_is_a_validation_error(tmp_path, change):
    spec = script_fixtures.script()["captures"][0]
    take = script_fixtures.manifests()[spec["id"]]
    path = tmp_path / take["path"]
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mp4")
    assert captures.manifest_problems(take, spec, tmp_path) == []
    assert captures.manifest_problems({**take, **change}, spec, tmp_path)


def test_boolean_is_not_a_fraction_of_an_image():
    answer = {"subject_box": [False, 0, 0.1, 0.1], "verdict": "meaningful", "caption": "A wall"}
    assert any("subject_box" in reason for reason in images.answer_check(answer, {}))


@pytest.mark.parametrize(
    "change", [{"fps": float("nan")}, {"duration_s": float("inf")}, {"duration_s": True}]
)
def test_nonfinite_times_cannot_leave_the_capture(tmp_path, change):
    (tmp_path / "captures").mkdir()
    with pytest.raises(CaptureError, match="fps|duration"):
        build_manifest(**manifest_fx._args(tmp_path, **change))


@pytest.mark.parametrize("key", ["model", "runId"])
@pytest.mark.parametrize("value", [None, " ", 42])
def test_a_successful_judgement_cannot_invent_the_identity_on_its_stamp(
    tmp_path, monkeypatch, key, value
):
    mcode_fx._exe(tmp_path, monkeypatch)
    result = {**mcode_fx.OK, key: {"modelId": value} if key == "model" else value}
    mcode_fx._calls(monkeypatch, stdout=json.dumps(result))
    with pytest.raises(StudioError, match="stamp"):
        mcode.exec("Check the paper.", cwd=tmp_path)


@pytest.mark.parametrize(("ok", "check"), [(False, True), ("false", True), (True, "false")])
def test_a_failed_audit_blocks_packaging(tmp_path, ok, check):
    ws = EpisodeWorkspace(tmp_path, "test")
    write_json(
        ws.render_dir / "audit.json",
        {"ok": ok, "checks": [{"name": "loudness", "ok": check, "value": "-14 LUFS"}]},
    )
    with pytest.raises(StudioError, match="package failed"):
        package._require_audit(ws)
    assert json.loads((ws.package_dir / "FAILED.json").read_text(encoding="utf-8"))["reasons"]


@pytest.mark.parametrize("paper", [None, "11111111-2222-3333-4444-555555555555"])
def test_registration_cannot_switch_papers_after_the_render(tmp_path, monkeypatch, paper):
    ws = episode_fx._published_package(tmp_path, monkeypatch)
    path = ws.render_dir / "ledger.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["row"]["paper_request_id"] = paper
    write_json(path, record)
    ok = remote.RemoteResult(0, b'{"ok":true}', "")
    events = episode_fx._recording_remote(monkeypatch, lambda *_: ok)
    with pytest.raises(StudioError, match="paper"):
        cli_episode.register_youtube(ws.slug, "dQw4w9WgXcQ", "Baalbek", "2026-10-01T18:00:00Z", 2)
    assert not events


def test_review_does_not_present_stale_narration_as_measured(tmp_path, monkeypatch):
    ws = episode_fx._published_package(tmp_path, monkeypatch)
    words = script_fixtures.words_for(script_fixtures.script())
    manifest = script_fixtures.voice_manifest()
    words["b01"]["duration_s"] = manifest["b01"]["duration_s"] = 20.0
    write_json(ws.words, words)
    write_json(ws.voice_manifest, manifest)
    episode_fx._shorten_b01(ws)
    loaded = episode.load_all(ws, script_fixtures.REGISTRY)
    page = review.render_review(loaded.script, loaded.casefile, loaded.words, loaded.report)
    beat = loaded.script["beats"][0]
    estimate = script.scene_seconds(beat, script.speech_seconds(beat, None))
    assert "0:00.0–" + review._clock(estimate) in page
    assert "(estimated)" in page
