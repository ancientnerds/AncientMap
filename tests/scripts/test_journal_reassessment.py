# SPDX-License-Identifier: AGPL-3.0-only
"""A run reports only measurements the assessor actually returned."""

import logging
import runpy
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline import database
from pipeline.lyra import config, journal_assessor
from scripts import _db_tunnel


@pytest.fixture
def report(monkeypatch, caplog):
    monkeypatch.setattr(_db_tunnel, "use_pipeline_tunnel", lambda: None)
    settings = SimpleNamespace(
        llm_backend="minimax", minimax_api_key="fixture", anthropic_api_key=""
    )
    monkeypatch.setattr(config, "_get_settings", lambda: settings)
    monkeypatch.setattr(sys, "argv", ["reassess_journals.py"])
    session = Mock()
    monkeypatch.setattr(database, "get_session", lambda: nullcontext(session))
    script = Path(__file__).resolve().parents[2] / "scripts/reassess_journals.py"
    main = runpy.run_path(str(script))["main"]
    caplog.set_level(logging.INFO)

    def run(articles, result, *, backend="minimax"):
        settings.llm_backend = backend
        session.query.return_value.order_by.return_value.all.return_value = articles
        assess = Mock(
            side_effect=lambda content, *args, **kwargs: (
                "revised body" if result.iteration else content,
                result,
            )
        )
        monkeypatch.setattr(journal_assessor, "assess_and_fix", assess)
        main()
        assert assess.call_count == len(articles)
        return caplog.messages

    return run


def test_a_fix_count_is_not_the_previous_score(report):
    article = SimpleNamespace(
        id=37,
        title="Example",
        content="Original body\n### Sources\n1. Book",
        week_start=None,
        week_end=None,
    )
    result = journal_assessor.AssessmentResult(
        score=8,
        passed=False,
        dimensions={"spelling": True},
        fixes_applied=[{"dimension": "D6"}] * 5,
        iteration=2,
    )
    messages = report([article], result)
    assert article.content == "revised body"
    summary = next(line for line in messages if "Article #37" in line and "/10" in line)
    assert "8/10" in summary and "3/10" not in summary
    assert "1 journal(s) below 10/10" in messages


def test_a_run_without_articles_cannot_report_perfect_results(report):
    messages = report([], None)
    assert not any("All journals at 10/10" in line for line in messages)
    assert any("no journals" in line.lower() for line in messages)


def test_missing_sources_leave_the_score_unmeasured(report):
    article = SimpleNamespace(
        id=42, title="No sources", content="No evidence", week_start=None, week_end=None
    )
    result = journal_assessor.AssessmentResult(score=0, passed=False, iteration=0)
    messages = report([article], result)
    assert article.content == "No evidence"
    assert any("skipped" in line.lower() for line in messages)
    assert not any("/10" in line for line in messages)


def test_an_unrelated_backend_setting_cannot_enable_the_job(report):
    with pytest.raises(SystemExit) as exc:
        report([], None, backend="anthropic")
    assert exc.value.code == 1


def test_a_check_without_a_verdict_is_not_reported_as_failed(report):
    article = SimpleNamespace(
        id=38, title="Example", content="Original body", week_start=None, week_end=None
    )
    result = journal_assessor.AssessmentResult(
        score=9, passed=False, dimensions={"D6_spelling": None, "D8_date": True}, iteration=1
    )
    messages = report([article], result)
    assert "  D6_spelling: NOT CHECKED" in messages
    assert "  D8_date: PASS" in messages
