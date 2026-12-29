"""A restart must never turn a known Theo request into a second submission."""

import json
import sys
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from scripts import theo_queue_runner as runner


@pytest.fixture
def queue(tmp_path, monkeypatch):
    (tmp_path / "T01_roman.txt").write_text("Who built this Roman road?", encoding="utf-8")
    monkeypatch.setattr(
        sys, "argv", ["theo_queue_runner.py", "--prompts", str(tmp_path), "--out", str(tmp_path)]
    )
    monkeypatch.setattr(runner, "_load_token", lambda: "fixture")
    monkeypatch.setattr(runner, "_submit", Mock(return_value="new"))
    monkeypatch.setattr(runner, "_http_with_retry", Mock())
    monkeypatch.setattr(runner.time, "sleep", lambda _: pytest.fail("unexpected retry"))
    return tmp_path / runner.PROGRESS_FILE


def test_corrupt_progress_is_not_treated_as_an_empty_queue(queue):
    queue.write_text('{"done":', encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        runner._load_progress(queue)


def test_resume_polls_the_same_request_and_saves_the_real_report(queue):
    queue.write_text('{"done":{},"failed":{},"in_flight":{"roman":"saved"}}', encoding="utf-8")
    runner._http_with_retry.return_value = {
        "status": "completed",
        "result": {"title": "Roads", "report": "The original report."},
    }
    assert runner.main() == 0
    runner._submit.assert_not_called()
    assert runner._http_with_retry.call_args.args[1].endswith("/saved")
    assert "The original report." in queue.with_name("roman.md").read_text(encoding="utf-8")
    assert runner._load_progress(queue)["done"]["roman"]["request_id"] == "saved"


def test_poll_failure_preserves_request_for_retry(queue):
    runner._http_with_retry.side_effect = TimeoutError("offline")
    assert runner.main() == 1
    assert runner._load_progress(queue)["in_flight"] == {"roman": "new"}
    runner._http_with_retry.side_effect = None
    runner._http_with_retry.return_value = {"status": "completed", "result": {"report": "Text"}}
    assert runner.main() == 0
    runner._submit.assert_called_once()


def test_researched_is_a_completed_dossier_without_a_paper(queue):
    runner._http_with_retry.return_value = {
        "status": "researched",
        "result": {"title": None, "dossier": {"sources": 2}},
    }
    assert runner.main() == 0
    assert not queue.with_name("roman.md").exists()
    assert (
        json.loads(queue.with_name("roman.json").read_text(encoding="utf-8"))["status"]
        == "researched"
    )
    assert runner.main() == 0
    runner._submit.assert_called_once()


@pytest.mark.parametrize("status", ["failed", "cancelled", "expired", "completed"])
def test_missing_paper_never_leaves_a_markdown_success_marker(queue, status):
    runner._http_with_retry.return_value = {"status": status, "result": None}
    assert runner.main() == 1
    assert not queue.with_name("roman.md").exists()
    assert "roman" not in runner._load_progress(queue)["done"]


def test_successful_retry_clears_an_earlier_failure(queue):
    queue.write_text(
        '{"done":{},"failed":{"roman":{"reason":"failed"}},"in_flight":{}}', encoding="utf-8"
    )
    runner._http_with_retry.return_value = {"status": "completed", "result": {"paper": "Text"}}
    assert runner.main() == 0
    assert not runner._load_progress(queue)["failed"]


def test_missing_status_is_reported_instead_of_polling_forever(queue):
    runner._http_with_retry.return_value = {}
    assert runner.main() == 1
    assert runner._load_progress(queue)["in_flight"] == {"roman": "new"}


def test_uncertain_submission_is_not_replayed(queue):
    runner._submit.side_effect = TimeoutError("response lost")
    assert runner.main() == 1
    assert runner.main() == 1
    runner._submit.assert_called_once()


def test_poll_failure_from_a_previous_version_can_resume(queue):
    old = {"reason": "poll_failed: connection closed", "request_id": "saved"}
    queue.write_text(json.dumps({"done": {}, "in_flight": {}, "failed": {"roman": old}}))
    runner._http_with_retry.return_value = {"status": "completed", "result": {"report": "Text"}}
    assert runner.main() == 0
    runner._submit.assert_not_called()


def test_missing_dossier_cannot_be_recorded_as_complete(queue):
    runner._http_with_retry.return_value = {"status": "researched", "result": None}
    assert runner.main() == 1
    assert runner._load_progress(queue)["in_flight"] == {"roman": "new"}


def test_duplicate_report_names_are_rejected_before_spending_credits(queue):
    queue.with_name("T02_roman.txt").write_text("Who else built this Roman road?")
    runner._http_with_retry.return_value = {"status": "completed", "result": {"report": "Text"}}
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2
    runner._submit.assert_not_called()


def test_zero_attempts_cannot_mark_a_request_as_pending(queue, monkeypatch):
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--max-retries", "0"])
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2
    assert not queue.exists()


def test_only_a_rate_limit_rejection_can_retry_a_post(queue, monkeypatch):
    limited = HTTPError("local", 429, "limited", {}, None)
    runner._submit.side_effect = [limited, "id2"]
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    runner._http_with_retry.return_value = {"status": "completed", "result": {"report": "Text"}}
    assert runner.main() == 0
    assert runner._load_progress(queue)["done"]["roman"]["request_id"] == "id2"


def _two_prompts(queue, monkeypatch, *submits):
    """A second prompt behind the first one, and the API's answer to each submission."""
    queue.with_name("T02_harbour.txt").write_text("Who built this harbour?", encoding="utf-8")
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    runner._submit.side_effect = submits
    runner._http_with_retry.return_value = {"status": "completed", "result": {"report": "Text"}}


def test_a_question_the_api_rejects_does_not_hold_up_the_ones_behind_it(queue, monkeypatch):
    rejected = HTTPError("local", 422, "too long", {}, None)
    _two_prompts(queue, monkeypatch, rejected, "id2", rejected)
    assert runner.main() == 1
    progress = runner._load_progress(queue)
    assert progress["failed"] == {"roman": {"reason": "HTTP 422"}}
    assert progress["done"]["harbour"]["request_id"] == "id2"
    assert not progress["in_flight"]
    # The next start asks only the rejected question again.
    assert runner.main() == 1
    assert runner._submit.call_count == 3


@pytest.mark.parametrize("code", [401, 402, 403, 429])
def test_a_refusal_of_every_question_stops_the_run(queue, monkeypatch, code):
    refused = HTTPError("local", code, "refused", {}, None)
    _two_prompts(queue, monkeypatch, *[refused] * 9)
    assert runner.main() == 1
    asked = {call.args[2] for call in runner._submit.call_args_list}
    assert asked == {"Who built this Roman road?"}
    assert runner._load_progress(queue)["failed"] == {"roman": {"reason": f"HTTP {code}"}}


def test_an_unknown_outcome_stops_the_run(queue, monkeypatch):
    _two_prompts(queue, monkeypatch, HTTPError("local", 500, "error", {}, None))
    assert runner.main() == 1
    assert runner._load_progress(queue)["in_flight"] == {"roman": None}
