"""An observer restart or bad status must preserve the evidence already collected."""

import json
import runpy
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.merge_rewrites import MergeInputError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "monitor_theo_run.py"


@pytest.fixture
def monitor(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setenv("THEO_JWT", "fixture")
    module = runpy.run_path(str(SCRIPT))["main"].__globals__
    module["OUT_DIR"] = tmp_path
    for name in ("RESULT_PATH", "ISSUES_PATH", "PROGRESS_LOG"):
        module[name] = tmp_path / module[name].name
    module["RESULT_PATH"].write_text("previous", encoding="utf-8")
    module["real_fetch_status"] = module["fetch_status"]
    module["fetch_status"] = Mock(
        return_value={
            "id": module["REQUEST_ID"],
            "status": "completed",
            "result": {"report": "Text"},
        }
    )
    module["fetch_recent_logs"] = Mock(return_value="")
    module["ssh_run"] = Mock(side_effect=AssertionError("unexpected network call"))
    monkeypatch.setattr(
        module["time"], "sleep", Mock(side_effect=AssertionError("unexpected retry"))
    )
    return module


@pytest.mark.parametrize("old", ["{", "[]", '{"error":[{}]}', '{"error":"bad"}'])
def test_invalid_issue_history_is_never_discarded(monitor, old):
    history = monitor["ISSUES_PATH"]
    history.write_text(old, encoding="utf-8")
    with pytest.raises(ValueError, match="issues"):
        monitor["main"]()
    monitor["fetch_status"].assert_not_called()
    assert history.read_text(encoding="utf-8") == old
    assert monitor["RESULT_PATH"].read_text(encoding="utf-8") == "previous"


@pytest.mark.parametrize(
    "change",
    [
        {"id": "other"},
        {"status": "unknown"},
        {"status": None},
        {"result": None},
        {"result": {"report": " "}},
        {"status": "researched", "result": {}},
        {"status": "researched", "result": {"dossier": {}}},
    ],
)
def test_wrong_or_incomplete_status_cannot_replace_the_last_result(monitor, change):
    monitor["fetch_status"].return_value.update(change)
    assert monitor["main"]() == 1
    assert monitor["RESULT_PATH"].read_text(encoding="utf-8") == "previous"


def test_researched_with_a_dossier_is_a_finished_research_run(monitor):
    monitor["fetch_status"].return_value.update(
        status="researched", result={"dossier": {"sources": 2}}
    )
    assert monitor["main"]() == 0
    data = json.loads(monitor["RESULT_PATH"].read_text(encoding="utf-8"))
    assert data["status"] == "researched"
    assert data["result"] == {"dossier": {"sources": 2}}


@pytest.mark.parametrize("old_field", ["paper", "paper_text"])
def test_historical_completed_reports_are_still_readable(monitor, old_field):
    monitor["fetch_status"].return_value.update(result={old_field: "Archived report"})
    assert monitor["main"]() == 0


def test_status_fetch_errors_do_not_record_authenticated_commands(monitor):
    failed = monitor["subprocess"].CalledProcessError(1, ["private-command"])
    ready = monitor["fetch_status"].return_value
    monitor["time"].sleep.side_effect = None
    monitor["fetch_status"].side_effect = [failed, {**ready, "status": "deferred"}, ready]
    assert monitor["main"]() == 0
    progress = monitor["PROGRESS_LOG"].read_text(encoding="utf-8")
    assert "private-command" not in progress
    assert "status fetch error" in progress and "deferred" in progress


def test_resume_deduplicates_old_issues_and_keeps_final_entries(monitor):
    history = monitor["ISSUES_PATH"]
    old = {"time": "before", "line": "ERROR previous"}
    history.write_text(json.dumps({"error": [old]}), encoding="utf-8")
    monitor["fetch_recent_logs"].side_effect = ["ERROR previous", "ERROR another"]
    assert monitor["main"]() == 0
    previous, new = json.loads(history.read_text(encoding="utf-8"))["error"]
    assert previous == old
    assert new["line"] == "ERROR another"


@pytest.mark.parametrize("status", ["failed", "cancelled", "expired"])
def test_failed_or_cancelled_job_is_terminal_but_unsuccessful(monitor, status):
    monitor["fetch_status"].return_value.update(status=status, result=None)
    assert monitor["main"]() == 2
    assert json.loads(monitor["RESULT_PATH"].read_text(encoding="utf-8"))["status"] == status


def test_incomplete_final_log_harvest_is_visible(monitor):
    monitor["fetch_recent_logs"].side_effect = ["ERROR first", TimeoutError("timed out")]
    assert monitor["main"]() == 1
    assert "final log" in monitor["PROGRESS_LOG"].read_text(encoding="utf-8").lower()
    assert "ERROR first" in monitor["ISSUES_PATH"].read_text(encoding="utf-8")


def test_issue_write_error_is_not_swallowed_as_a_network_problem(monitor, monkeypatch):
    monitor["fetch_recent_logs"].return_value = "ERROR test"

    def fail(*args, **kwargs):
        raise OSError("disk full")

    history = monitor["ISSUES_PATH"]
    history.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(monitor["json"], "dump", fail)
    with pytest.raises(MergeInputError, match="disk full"):
        monitor["main"]()
    assert history.read_text(encoding="utf-8") == "{}"


def _answer(monitor, *replies):
    """Run the real status request. Like curl, print the HTTP code only when asked for it."""
    waiting = iter(replies)

    def curl(cmd):
        code, body = next(waiting)
        return f"{body}\n{code}" if r"-w '\n%{http_code}'" in cmd else body

    monitor["fetch_status"] = monitor["real_fetch_status"]
    monitor["ssh_run"] = curl
    monitor["time"].sleep.side_effect = None


@pytest.mark.parametrize(
    "fault",
    [
        (500, '{"detail":"Internal server error"}'),
        (503, "upstream connect error"),
        (429, '{"detail":"Too many requests"}'),
        (200, "not json"),
    ],
)
def test_a_short_api_fault_does_not_end_the_watch(monitor, fault):
    ready = monitor["fetch_status"].return_value
    running = json.dumps({**ready, "status": "running", "result": None})
    _answer(monitor, (200, running), fault, (200, running), (200, json.dumps(ready)))
    assert monitor["main"]() == 0
    assert json.loads(monitor["RESULT_PATH"].read_text(encoding="utf-8")) == ready
    assert "status fetch error" in monitor["PROGRESS_LOG"].read_text(encoding="utf-8")


@pytest.mark.parametrize("code", [401, 403, 404])
def test_a_refused_status_request_ends_the_watch_and_says_why(monitor, code):
    _answer(monitor, (code, '{"detail":"refused"}'))
    assert monitor["main"]() == 1
    assert f"HTTP {code}" in monitor["PROGRESS_LOG"].read_text(encoding="utf-8")
    assert monitor["RESULT_PATH"].read_text(encoding="utf-8") == "previous"
