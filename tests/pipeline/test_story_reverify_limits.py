# SPDX-License-Identifier: AGPL-3.0-only
"""A wave checks at most the stories it was allowed, and a rollback undoes a stored change."""

import json
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline.lyra import story_reverify as sr


def test_a_negative_limit_starts_no_wave(monkeypatch, tmp_path):
    """ids[:-1] is every public story but one, each with paid searches and a model call."""
    verifier = Mock(side_effect=AssertionError("the wave started"))
    monkeypatch.setattr(sr, "JOURNAL_DIR", tmp_path / "journal")
    monkeypatch.setattr(sr, "_get_settings", Mock())
    monkeypatch.setattr(sr, "open_web_verifier", verifier)
    monkeypatch.setattr(sys, "argv", ["story_reverify", "--limit", "-1"])
    with pytest.raises(ValueError, match="non-negative"):
        sr.main()
    verifier.assert_not_called()
    assert not (tmp_path / "journal").exists()


def test_a_story_no_wave_changed_has_nothing_to_roll_back(monkeypatch, tmp_path):
    """The before-values of an unchanged story may be older than a later edit."""
    monkeypatch.setattr(sr, "JOURNAL_DIR", tmp_path)
    monkeypatch.setattr(sr, "get_session", Mock(side_effect=AssertionError("session opened")))
    line = {"item_id": 6609, "outcome": "verified", "before": {"headline": "Old"}, "after": {}}
    (tmp_path / "journal.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="no change of story 6609"):
        sr.rollback(6609)


@pytest.mark.parametrize("failure", ["failed", "no_results", "rescore_failed", "commit_failed"])
def test_a_failed_attempt_leaves_a_withdrawn_story_open_for_the_next(
    monkeypatch, tmp_path, failure
):
    """--include-withdrawn asked for the last entry, so one failed check behind the owner's
    withdrawal locked the story for good, although a failed check settles nothing."""
    entries = [
        {"item_id": 7858, "outcome": "withdrawn", "before": {}, "after": {"significance": 1}},
        {"item_id": 7858, "outcome": failure, "before": {}, "after": {}},
    ]
    (tmp_path / "journal.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8"
    )
    story = SimpleNamespace(
        **{**dict.fromkeys(sr.REINSTATE_FIELDS), "id": 7858, "post_text": "Post", "significance": 1}
    )
    session = Mock(get=Mock(return_value=story))
    monkeypatch.setattr(sr, "JOURNAL_DIR", tmp_path)
    monkeypatch.setattr(sr, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(sr, "_get_settings", Mock())
    monkeypatch.setattr(sr, "open_web_verifier", Mock())
    check = Mock(return_value=("failed", None, "model unavailable"))
    monkeypatch.setattr(sr, "web_verify_item", check)
    assert sr.reinstate([7858], dry_run=False) == {"skipped": 1}
    check.assert_not_called()
    assert sr.reinstate([7858], dry_run=False, include_withdrawn=True) == {"failed": 1}
    check.assert_called_once()
