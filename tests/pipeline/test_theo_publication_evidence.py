"""A change to a paper must preserve the evidence links and image credits."""

from __future__ import annotations

import pytest

from pipeline.lyra import theo_publishing as publish
from tests.pipeline.test_theo_publishing_corrections import _correct, _correction, _live_row
from tests.pipeline.test_theo_publishing_patch_images import (
    ENTRY,
    NEW_BLOCK,
    NEW_NAME,
    NEW_PATH,
    _patch,
    _patch_images,
)
from tests.pipeline.test_theo_publishing_publish import _publish
from tests.pipeline.theo_publish_fixtures import (
    EVIDENCE,
    IMG,
    IMG_NAME,
    REPORT,
    REQ,
    PublishSession,
    capture_notices,
    images_tree,
    make_result,
    research_row,
)


@pytest.fixture
def images(tmp_path):
    root, _ = images_tree(tmp_path, IMG_NAME, NEW_NAME)
    return root


@pytest.mark.parametrize(
    ("ev_id", "problem"),
    [("ev-03", "retired earlier"), ("ev-04", "never had")],
)
def test_a_picture_patch_cannot_move_or_invent_an_evidence_anchor(images, ev_id, problem):
    retired = {**ENTRY, "text": "Removed a claim.", "evidence_id": "ev-03"}
    session = PublishSession(_live_row(corrections=[retired]))
    patch = _patch(corrections_append=[{**ENTRY, "evidence_id": ev_id}])
    outcome = _patch_images(session, images, patch, dry_run=True)
    assert not outcome.ok
    assert problem in outcome.gates["retention"]["issues"][0]


def test_a_picture_patch_can_name_a_current_evidence_id(images):
    patch = _patch(corrections_append=[{**ENTRY, "evidence_id": "ev-01"}])
    outcome = _patch_images(PublishSession(_live_row()), images, patch, dry_run=True)
    assert outcome.ok


def test_a_picture_patch_cannot_change_the_prose(images):
    patch = _patch(
        replacements=[
            {
                "old_web_path": IMG,
                "markdown": NEW_BLOCK + "\nThe survey was repeated in 2024 [1].\n",
            }
        ]
    )
    outcome = _patch_images(PublishSession(_live_row()), images, patch, dry_run=True)
    assert not outcome.ok
    assert "image block" in outcome.gates["shape"]["issues"][0]


def test_matching_totals_do_not_hide_an_orphan_credit_and_an_uncredited_picture(images):
    report = REPORT.replace(
        f"![Quarry block with a person for scale]({IMG})",
        f"![One view]({NEW_PATH})\n\n![Another view]({IMG})",
    ).replace("## Connecting", "[Source](https://example.org/extra)\n\n## Connecting")
    gate = publish.check_pictures(REQ, report, [], served_root=images.parent)
    assert not gate["passed"]
    assert "credit_picture_mismatch" in gate["rules"]


def test_identical_image_records_are_a_duplicate_credit(images):
    records = make_result()["probative_images"]
    gate = publish.check_pictures(REQ, REPORT, records * 2, served_root=images.parent)
    assert not gate["passed"]
    assert "duplicate_credit" in gate["rules"]


def test_a_malformed_evidence_id_is_a_gate_failure_not_a_crash(images):
    bad_entry = {**EVIDENCE[0], "id": ["ev-03"]}
    correction = _correction(evidence_changes={"add": [bad_entry]})
    outcome = _correct(PublishSession(_live_row()), images, correction, dry_run=True)
    assert not outcome.ok
    assert any("id must look like" in issue for issue in outcome.gates["evidence"]["issues"])


def test_same_bundle_dry_run_reports_the_current_public_status(images, monkeypatch):
    capture_notices(monkeypatch)
    monkeypatch.setattr(publish, "run_publish_side_effects", lambda **kwargs: {})
    session = PublishSession(research_row())
    first = _publish(session, images)
    assert first.ok
    repeat = _publish(session, images, dry_run=True)
    assert repeat.ok
    assert repeat.gates["status"]["is_public"] is True
    assert repeat.gates["status"]["apply_allowed"] is False
    assert first.gates["status"]["is_public"] is False
    assert len(session.journal) == 1
