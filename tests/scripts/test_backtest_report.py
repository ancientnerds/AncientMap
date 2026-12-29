"""A failed week must stay visible in the backtest report and in the exit code."""

import os
import runpy
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backtest_journals.py"


@pytest.fixture
def backtest(tmp_path, monkeypatch):
    from pipeline.lyra import config

    monkeypatch.setattr(config, "_cached_settings", None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    (tmp_path / ".env").write_text("", encoding="utf-8")
    with patch.dict(os.environ):
        yield runpy.run_path(str(SCRIPT))


def _failed(backtest) -> dict:
    """What run_backtest_week returns when the generator produced nothing."""
    run = backtest["run_backtest_week"]
    start = backtest["datetime"](2026, 4, 6, tzinfo=backtest["UTC"])
    with patch.dict(run.__globals__, generate_weekly_article=Mock(return_value=False)):
        return run(start, start, settings=None)


def _passed(**changes) -> dict:
    return {
        "week": "2026-03-30",
        "success": True,
        "elapsed_seconds": 3.0,
        "assessment_score": 10,
        "checklist": {"passed": True, "summary": "12/12 passed"},
        "source_counts": {"total": 7, "youtube": 4, "other": 3},
        "content_length": 9000,
        "error": None,
        **changes,
    }


def _row(output: str, week: str) -> str:
    (line,) = [line for line in output.splitlines() if line.startswith(week)]
    return line


def test_a_failed_generation_is_reported_next_to_the_other_weeks(backtest, capsys):
    backtest["print_report"]([_failed(backtest), _passed()])
    out = capsys.readouterr().out
    assert "Checklist: 1/2 weeks passed" in out
    assert "Assessment 10/10: 1/2 weeks" in out
    assert "generate_weekly_article returned False" in _row(out, "2026-04-06")


def test_missing_measurements_are_not_printed_as_zero(backtest, capsys):
    backtest["print_report"]([{**_failed(backtest), "checklist": {}}, _passed(assessment_score=0)])
    out = capsys.readouterr().out
    failed = _row(out, "2026-04-06").split()
    assert failed[1:6] == ["?", "N/A", "?", "?", "?"]  # score, checklist, sources, YouTube, chars
    assert _row(out, "2026-03-30").split()[1] == "0"  # a measured zero is a score


@pytest.mark.parametrize("failed", [True, False])
def test_the_exit_code_tells_whether_every_week_ran(backtest, monkeypatch, capsys, failed):
    main = backtest["main"]
    result = _failed(backtest) if failed else _passed()
    monkeypatch.setattr(sys, "argv", [SCRIPT.name, "--week", "2026-04-06", "--checklist-only"])
    monkeypatch.setitem(main.__globals__, "run_backtest_week", Mock(return_value=result))
    if failed:
        with pytest.raises(SystemExit) as stopped:
            main()
        assert stopped.value.code == 1
    else:
        main()
    assert f"{result['week']}" in capsys.readouterr().out
