"""Use local answers and quota readings to exercise each Studio judgement path."""

import json

import pytest

from pipeline.studio import handoff, markers, mcode, mcode_checks
from pipeline.studio.errors import StudioError
from pipeline.studio.paper import claims, images
from pipeline.studio.paper.workspace import write_json
from tests.pipeline.studio import episode_fixtures as ef
from tests.pipeline.studio import fixtures as fx
from tests.pipeline.studio import test_mcode_checks as runs


@pytest.fixture(autouse=True)
def local(monkeypatch):
    monkeypatch.setattr(mcode, "tree_state", lambda _: [])
    monkeypatch.setattr(mcode, "guard_tree", lambda *_: None)
    monkeypatch.setattr(mcode_checks, "_default_live_read", lambda *_: pytest.fail("live read"))
    monkeypatch.setattr(mcode_checks, "default_casefile_probe", lambda *_: pytest.fail("probe"))
    monkeypatch.setattr(mcode, "exec", lambda *_a, **_kw: pytest.fail("model call"))


@pytest.mark.parametrize("check", mcode_checks.CHECKS)
@pytest.mark.parametrize("limit", [0, -1])
def test_an_explicit_task_limit_is_never_an_unbounded_run(tmp_path, monkeypatch, check, limit):
    ws = fx.make_workspace(tmp_path)
    episode = tmp_path / "episodes" / "baalbek"
    ef.write_casefile(episode)
    target, run = {
        "claims": (ws, mcode_checks.answer_claims),
        "images": (ws, mcode_checks.answer_images),
        "markers": (episode, mcode_checks.answer_markers),
        "casefile": (episode, mcode_checks.verify_casefile),
    }[check]
    for folder in (ws.images_dir, episode / markers.CHECK_DIR):
        handoff.export_tasks(folder, [handoff.Task(check, "Test", {})])
    claims.export_claims(ws)
    probes = []

    def quota():
        probes.append(1)
        return "quota reached"

    monkeypatch.setattr(mcode, "weekly_stop", quota)
    if limit < 0:
        with pytest.raises(StudioError, match="limit"):
            run(target, repo=tmp_path, limit=limit)
    else:
        result = run(target, repo=tmp_path, limit=limit)
        assert result.answered == 0 and not result.stopped
    assert not probes


def test_a_skeptic_cannot_start_after_quota_was_exhausted(tmp_path, monkeypatch):
    ws, row = runs._tdm_workspace(tmp_path)
    runs._save_live(ws)
    handoff.write_jsonl(ws.claims_dir / handoff.PENDING_FILE, [row])
    fake = runs._install(
        monkeypatch,
        {
            ("verifier", "*"): runs._supported(row),
            ("skeptic", "*"): {"verdict": "supported", "explanation": "ok", "fix_suggestion": ""},
        },
    )
    readings = iter(["", "", runs.STOP])
    monkeypatch.setattr(mcode, "weekly_stop", lambda: next(readings))
    result = mcode_checks.answer_claims(ws, repo=tmp_path)
    assert len(fake.prompts) == 1
    assert result.stopped == runs.STOP and result.answered == 0
    assert result.not_answered[0]["task_id"] == row["task_id"]
    assert not (ws.claims_dir / handoff.VERDICTS_FILE).exists()


def test_an_empty_run_cannot_stamp_the_previous_answer(tmp_path, monkeypatch):
    ws = fx.make_workspace(tmp_path)
    write_json(ws.images_dir / "opportunities.json", fx.OPS)
    images.export_images(ws, search=fx.fake_search, download=fx.fake_download)
    row = handoff.read_jsonl(ws.images_dir / handoff.PENDING_FILE)[0]
    answer = mcode_checks._answer_path(ws.images_dir, row["task_id"])
    write_json(
        answer,
        {"verdict": "meaningful", "caption": "A wall", "depicts": "stones", "subject_box": None},
    )
    write_json(mcode_checks._trace_path(answer), {"runId": "earlier"})
    fake = runs._install(monkeypatch, {})
    result = mcode_checks.answer_images(ws, repo=tmp_path, limit=1)
    assert len(fake.prompts) == 1
    assert result.answered == 0 and result.not_answered[0]["task_id"] == row["task_id"]
    assert not (ws.images_dir / handoff.VERDICTS_FILE).exists()
    files = [json.loads(p.read_text(encoding="utf-8")) for p in answer.parent.rglob("*.json")]
    assert any(obj.get("caption") == "A wall" for obj in files)
    assert any(obj.get("runId") == "earlier" for obj in files)


def test_positive_limit_still_records_a_fresh_verifier_and_skeptic(tmp_path, monkeypatch):
    ws, row = runs._tdm_workspace(tmp_path)
    runs._save_live(ws)
    rows = handoff.read_jsonl(ws.claims_dir / handoff.PENDING_FILE)
    handoff.write_jsonl(ws.claims_dir / handoff.PENDING_FILE, [row, *[r for r in rows if r != row]])
    fake = runs._install(
        monkeypatch,
        {
            ("verifier", "*"): runs._supported(row),
            ("skeptic", "*"): {"verdict": "supported", "explanation": "ok", "fix_suggestion": ""},
        },
    )
    result = mcode_checks.answer_claims(ws, repo=tmp_path, limit=1)
    assert result.answered == 1 and len(fake.prompts) == 2
    (verdict,) = handoff.read_jsonl(ws.claims_dir / handoff.VERDICTS_FILE)
    assert verdict["task_id"] == row["task_id"]
    assert "run_skeptic" in verdict["skeptic_by"] and "run_verifier" in verdict["answered_by"]


def test_successful_casefile_and_marker_runs_keep_their_traces(tmp_path, monkeypatch):
    from pipeline.studio.casefile import from_dict

    episode = tmp_path / "episodes" / "baalbek"
    ef.write_casefile(episode)
    ef.write_media(episode)
    markers.export_markers(episode, from_dict(ef.casefile()))
    runs._install(monkeypatch, {("verifier", "*"): {"verdict": "hits", "explanation": "clear"}})
    assert mcode_checks.answer_markers(episode, repo=tmp_path, limit=1).answered == 1
    verification = {"status": "verified", "method": "web page", "explanation": "verbatim"}
    runs._install(monkeypatch, {("verifier", "*"): verification})
    result = mcode_checks.verify_casefile(
        episode, repo=tmp_path, limit=1, probe=lambda *_: {"route": "web page", "found": True}
    )
    assert result.answered == 1
    assert len(list(episode.rglob("*.exec.json"))) == 2
