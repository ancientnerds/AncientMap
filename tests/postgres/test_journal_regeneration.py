# SPDX-License-Identifier: AGPL-3.0-only
"""Regeneration must never take down the published journal while a model runs."""

import os
import runpy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from sqlalchemy.exc import IntegrityError, MultipleResultsFound
from sqlalchemy.orm import sessionmaker

from pipeline import database
from pipeline.lyra import article_generator as generator
from pipeline.lyra import citation_verifier, config, journal_assessor, research_stages

pytestmark = pytest.mark.integration
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
START = datetime(2026, 3, 23, tzinfo=UTC)
END = START + timedelta(days=7, seconds=-1)
TITLE = "Week of March 23"
BODY = "\n\n".join("Synthetic field notes. " * 10 + f"[{i}]" for i in range(1, 6))


def _snapshot(engine):
    # A separate transaction sees exactly what a reader would see.
    with engine.connect() as conn:
        return conn.exec_driver_sql("SELECT * FROM news_articles ORDER BY id").all()


@pytest.fixture
def journal(pg_engine, tmp_path, monkeypatch):
    database.NewsArticle.__table__.create(pg_engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    monkeypatch.setattr(generator, "db_engine", pg_engine)
    monkeypatch.setattr(generator, "_write_article_heartbeat", Mock())
    monkeypatch.setattr(generator, "_write_final_heartbeat", Mock())
    monkeypatch.setattr(generator, "indexnow_submit", Mock())
    monkeypatch.setattr(generator, "call_api", Mock(side_effect=AssertionError("unexpected API")))
    monkeypatch.setattr(config, "_cached_settings", None)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.chdir(tmp_path)
    (tmp_path / "scripts").mkdir()
    with database.get_session() as session:
        session.add(
            database.NewsArticle(week_start=START, title="Original", content="Original body")
        )
    item = {
        "headline": "Synthetic story",
        "channel_name": "Test",
        "video_id": "abcdefghijk",
        "video_title": "Field notes",
        "timestamp_seconds": 0,
    }
    monkeypatch.setattr(generator, "_collect_article_items", Mock(return_value=[item]))
    sources = [
        {"citation": i, "label": f"Source {i}", "url": f"https://example.org/{i}"}
        for i in range(1, 6)
    ]
    cluster = research_stages.ClusterResult(BODY, sources, [], 10, True)
    monkeypatch.setattr(research_stages, "research_cluster", Mock(return_value=cluster))
    monkeypatch.setattr(citation_verifier, "verify_all_citations", AsyncMock(return_value=BODY))
    assessment = journal_assessor.AssessmentResult(10, True)
    monkeypatch.setattr(journal_assessor, "assess_and_fix", Mock(return_value=(BODY, assessment)))
    monkeypatch.setattr(generator, "_polish_article", Mock(return_value=BODY))
    monkeypatch.setattr(
        generator,
        "_generate_headline_tldr",
        Mock(return_value=(TITLE, "Synthetic summary for tests.")),
    )
    with patch.dict(os.environ, LYRA_MINIMAX_API_KEY="fixture"):
        yield pg_engine


@pytest.fixture(params=["regenerate_article_minimax", "backtest_journals"])
def regenerate(journal, request, monkeypatch):
    script = request.param
    module = runpy.run_path(str(SCRIPTS / f"{script}.py"))

    def run():
        if script == "backtest_journals":
            result = module["run_backtest_week"](START, END, config.LyraSettings())
            if result["success"]:
                assert result["checklist"]["passed"]
                assert result["assessment_score"] == 10
            return result["error"]
        monkeypatch.setattr(sys, "argv", [script, "--week-start", str(START.date())])
        try:
            module["main"]()
        except SystemExit as exc:
            assert exc.code == 1
            return "generation failed"
        except (RuntimeError, IntegrityError, MultipleResultsFound) as exc:
            return str(exc)
        assert (
            Path("scripts/article_minimax_generated.md").read_text("utf-8").startswith(f"# {TITLE}")
        )
        return None

    return run


@pytest.mark.parametrize("failure", ["no_items", "model_error", "write_rejected"])
def test_failed_regeneration_preserves_entire_record(journal, regenerate, failure):
    before = _snapshot(journal)
    if failure == "no_items":
        generator._collect_article_items.return_value = []
    elif failure == "model_error":
        research_stages.research_cluster.side_effect = RuntimeError("model unavailable")
    else:
        with journal.begin() as conn:
            conn.exec_driver_sql(
                "ALTER TABLE news_articles ADD CONSTRAINT reject_new CHECK (title = 'Original')"
            )
    error = regenerate()
    assert error
    if failure == "model_error":
        assert "model unavailable" in error
    elif failure == "write_rejected":
        assert "reject_new" in error
    assert _snapshot(journal) == before
    generator.indexnow_submit.assert_not_called()


def test_reader_sees_original_during_generation_and_replacement_after_commit(journal, regenerate):
    with database.get_session() as session:
        session.add(
            database.NewsArticle(
                week_start=START,
                title="Archive",
                content="Old",
                active=False,
                quality_report={"assessment_score": 1, "checklist": {"passed": False}},
            )
        )
    before = _snapshot(journal)
    observations = []

    def research(*args, **kwargs):
        observations.append(_snapshot(journal))
        return research_stages.research_cluster.return_value

    research_stages.research_cluster.side_effect = research
    assert regenerate() is None
    assert observations == [before]
    rows = _snapshot(journal)
    assert [(row.id, row.title) for row in rows if row.active] == [(before[0].id, TITLE)]
    assert [row for row in rows if not row.active] == [before[1]]
    generator.indexnow_submit.assert_called_once()


def test_concurrent_edit_wins_over_stale_regeneration(journal, regenerate):
    def edit(*args, **kwargs):
        with journal.begin() as conn:
            conn.exec_driver_sql("UPDATE news_articles SET title='Newer edit' WHERE active")
        return research_stages.research_cluster.return_value

    research_stages.research_cluster.side_effect = edit
    assert regenerate()
    assert [row.title for row in _snapshot(journal)] == ["Newer edit"]
    generator.indexnow_submit.assert_not_called()


def test_normal_generation_still_skips_existing_article(journal):
    before = _snapshot(journal)
    assert not generator.generate_weekly_article(config.LyraSettings(), week_override=(START, END))
    generator._collect_article_items.assert_not_called()
    assert _snapshot(journal) == before


def test_archived_only_week_is_generated_without_removing_archive(journal, regenerate):
    with journal.begin() as conn:
        conn.exec_driver_sql("UPDATE news_articles SET active=false")
    before = _snapshot(journal)
    assert regenerate() is None
    rows = _snapshot(journal)
    assert [row for row in rows if not row.active] == before
    assert [row.title for row in rows if row.active] == [TITLE]


def test_ambiguous_active_week_never_replaces_an_arbitrary_row(journal, regenerate):
    with database.get_session() as session:
        session.add(database.NewsArticle(week_start=START, title="Another", content="Body"))
    before = _snapshot(journal)
    assert regenerate()
    assert _snapshot(journal) == before
    generator._collect_article_items.assert_not_called()


def test_parallel_publication_is_preserved_if_only_an_archive_existed(journal, regenerate):
    with journal.begin() as conn:
        conn.exec_driver_sql("UPDATE news_articles SET active=false")

    def publish(*args, **kwargs):
        with database.get_session() as session:
            session.add(database.NewsArticle(week_start=START, title="Newer", content="Body"))
        return research_stages.research_cluster.return_value

    research_stages.research_cluster.side_effect = publish
    assert regenerate()
    assert [row.title for row in _snapshot(journal)] == ["Original", "Newer"]
    generator.indexnow_submit.assert_not_called()
