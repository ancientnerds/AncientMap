"""A local edit must not acquire an earlier paper's proof by keeping its filename."""

import json

import pytest

from pipeline.studio import handoff, remote
from pipeline.studio.errors import StudioError
from pipeline.studio.paper import bundle, claims, gates, images, publish
from pipeline.studio.paper.workspace import write_json
from tests.pipeline.studio import fixtures as fx


@pytest.fixture
def checked(tmp_path):
    ws = fx.complete_workspace(tmp_path)
    assert gates.run_check(ws)["passed"]
    bundle.write_bundle(ws)
    return ws


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def offline(monkeypatch):
    calls = []

    def fake(module, args, **kwargs):
        calls.append(args)
        return remote.RemoteResult(0, b'{"ok":true,"gates":{"status":{"is_public":false}}}', "")

    monkeypatch.setattr(remote, "run_module", fake)
    monkeypatch.setattr(remote, "upload_research_images", lambda *_: calls.append("upload"))
    return calls


@pytest.mark.parametrize("change", ["target", "quote", "card", "failed_check", "selected_file"])
def test_stale_bundle_stops_before_upload(checked, offline, change):
    sent = _read(checked.bundle)
    if change == "target":
        sent["request_id"] = "11111111-2222-3333-4444-555555555555"
        write_json(checked.bundle, sent)
    elif change == "quote":
        sent["result"]["evidence"][0]["quote"] = "A sentence no source contains."
        write_json(checked.bundle, sent)
    elif change == "card":
        write_json(checked.meta, {**fx.META, "card_description": "A new card."})
        assert gates.run_check(checked)["passed"]
    elif change == "failed_check":
        write_json(checked.evidence, [])
        assert not gates.run_check(checked)["passed"]
    else:
        image = next((checked.images_dir / "selected").glob("*.jpg"))
        image.write_bytes(b"changed after the check")
    with pytest.raises(StudioError, match="stale|changed|failing gates"):
        if change == "card":
            publish.correct(
                checked, publish.correction_entries([{"text": "New card."}]), republish=True
            )
        else:
            publish.publish(checked, dry_run=True)
    assert not offline


@pytest.mark.parametrize("republish", [False, True])
def test_a_bundle_keeps_the_model_that_wrote_it(checked, offline, monkeypatch, republish):
    """The studio's model changes between the bundle and its publish (it did on 2026-10-20): the
    paper did not, and a new bundle would name a model that never wrote it."""
    written = _read(checked.bundle)["writer"]
    monkeypatch.setattr(bundle, "WRITER", {**bundle.WRITER, "model": "MiniMax-M9"})
    if republish:
        entries = publish.correction_entries([{"text": "Rewritten."}])
        record = publish.correct(checked, entries, republish=True)
        assert record["payload"]["writer"] == record["payload"]["result"]["writer"] == written
    else:
        publish.publish(checked, dry_run=True)
    assert "upload" in offline
    assert _read(checked.bundle)["writer"] == written


@pytest.mark.parametrize("change", ["researcher", "envelope", "missing"])
def test_a_writer_the_paper_contradicts_stops_before_upload(tmp_path, offline, change):
    data = fx.dossier_dict()
    data["manifest"]["research"]["researcher"] = "MiniMax-M3"
    ws = fx.complete_workspace(tmp_path, dossier=data)
    assert gates.run_check(ws)["passed"]
    sent = bundle.write_bundle(ws)
    if change == "researcher":
        sent["writer"]["research_model"] = sent["result"]["writer"]["research_model"] = "Claude"
    elif change == "envelope":
        sent["writer"] = {**sent["writer"], "model": "Claude"}
    else:
        del sent["writer"]
    write_json(ws.bundle, sent)
    with pytest.raises(StudioError, match="stale"):
        publish.publish(ws, dry_run=True)
    assert not offline


def test_selected_image_no_longer_matches_the_import(tmp_path):
    ws = fx.complete_workspace(tmp_path)
    image = next((ws.images_dir / "selected").glob("*.jpg"))
    image.write_bytes(b"not the checked image")
    result = gates.run_check(ws)
    gate = next(g for g in result["gates"] if g["name"] == "images")
    assert not result["passed"] and not gate["passed"]
    assert image.name in str(gate["details"]["problems"])


@pytest.mark.parametrize(("overall", "gate"), [("false", True), (True, False), (True, "false")])
def test_check_report_requires_explicit_success(checked, overall, gate):
    report = _read(checked.check_report)
    report["passed"] = overall
    report["gates"][0]["passed"] = gate
    write_json(checked.check_report, report)
    with pytest.raises(StudioError, match="check_report"):
        bundle.build_bundle(checked)


@pytest.mark.parametrize(
    "change", [{"request_id": "11111111-2222-3333-4444-555555555555"}, {"gates": []}]
)
def test_only_this_papers_own_check_counts(checked, change):
    write_json(checked.check_report, {**_read(checked.check_report), **change})
    with pytest.raises(StudioError, match="check_report"):
        bundle.build_bundle(checked)


def test_image_import_rechecks_the_candidate_the_answer_was_about(tmp_path):
    ws = fx.make_workspace(tmp_path)
    write_json(ws.images_dir / "opportunities.json", fx.OPS)
    images.export_images(ws, search=fx.fake_search, download=fx.fake_download)
    rows = handoff.read_jsonl(ws.images_dir / handoff.TASKS_FILE)
    answers = fx.image_answers(rows, ["meaningful"] * len(rows))
    handoff.write_jsonl(ws.images_dir / handoff.VERDICTS_FILE, answers)
    (ws.root / rows[0]["image_path"]).write_bytes(fx.png(11))
    with pytest.raises(StudioError, match="changed"):
        images.import_images(ws)
    assert not (ws.images_dir / "selected.json").exists()


def test_patch_dry_run_records_only_real_uploads(tmp_path, offline):
    ws = fx.make_workspace(tmp_path)
    name = "new.jpg"
    (tmp_path / name).write_bytes(b"test")
    patch = {"probative_images": [{"web_path": f"/data/research-images/{fx.REQ}/{name}"}]}
    record = publish.patch_images(ws, patch, tmp_path, dry_run=True)
    assert offline == [["--patch-images", "--dry-run"]]
    assert record["uploaded"] == []
    assert _read(next((ws.root / "image_patches").glob("*.json")))["uploaded"] == []


@pytest.mark.parametrize("field", ["task_id", "prompt_sha256"])
def test_cached_claim_must_match_the_whole_task(tmp_path, field):
    ws = fx.complete_workspace(tmp_path)
    answers = handoff.load_accepted(ws.claims_dir)
    answer = next(iter(answers.values()))
    answer[field] = "stale"
    write_json(ws.claims_dir / handoff.ACCEPTED_FILE, answers)
    result = gates.run_check(ws)
    gate = next(g for g in result["gates"] if g["name"] == "claims")
    assert not gate["passed"] and len(gate["details"]["status"]["missing"]) == 1
    assert claims.export_claims(ws)["pending"] == 1
    with pytest.raises(handoff.HandoffError, match="1 task is pending"):
        claims.import_claims(ws)


@pytest.mark.parametrize(("count", "expected"), [(2, 15), (5, 20)])
def test_partial_score_uses_the_same_section_limit_as_the_gate(tmp_path, count, expected):
    draft = fx.build_draft(filler=1)
    if count == 2:
        draft = draft.replace("## How Heavy Is Heavy\n\n", "")
    else:
        draft = draft.replace(
            "## Connecting the Dots", "## Fourth\n\n## Fifth\n\n## Connecting the Dots"
        )
    result = gates.run_check(fx.make_workspace(tmp_path, draft=draft))
    structure = next(g for g in result["gates"] if g["name"] == "structure")
    assert structure["details"]["investigations"] == count
    assert not structure["passed"]  # below the word floor either way
    assert result["quality_score"]["metrics"]["section_completeness"] == expected
