"""One cheap headline call must not throw away a journal that took hours to write."""

import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from pipeline.lyra import article_generator as articles
from pipeline.lyra import citation_verifier, journal_assessor, research_stages

START = datetime(2026, 10, 5, tzinfo=UTC)
WEEK = (START, START + timedelta(days=7, seconds=-1))
BODY = "\n\n".join("Synthetic field notes. " * 10 + f"[{i}]" for i in range(1, 6))
GOOD = {"headline": "Week of October 5: Roman roads", "tldr": "Roads were excavated."}


@pytest.fixture
def journal(monkeypatch):
    """A run whose body is finished: only the headline call reaches the model."""
    session = MagicMock()
    session.query.return_value.filter.return_value.first.return_value = None
    for name in ("_write_article_heartbeat", "_write_final_heartbeat", "indexnow_submit"):
        monkeypatch.setattr(articles, name, Mock())
    monkeypatch.setattr(articles, "get_session", lambda: nullcontext(session))
    item = {
        "headline": "Synthetic story",
        "channel_name": "Test",
        "video_id": "abcdefghijk",
        "video_title": "Field notes",
        "timestamp_seconds": 0,
    }
    monkeypatch.setattr(articles, "_collect_article_items", Mock(return_value=[item]))
    sources = [
        {"citation": i, "label": f"Source {i}", "url": f"https://example.org/{i}"}
        for i in range(1, 6)
    ]
    cluster = research_stages.ClusterResult(BODY, sources, [], 10, True)
    monkeypatch.setattr(research_stages, "research_cluster", Mock(return_value=cluster))
    monkeypatch.setattr(citation_verifier, "verify_all_citations", AsyncMock(return_value=BODY))
    assessment = journal_assessor.AssessmentResult(10, True)
    monkeypatch.setattr(journal_assessor, "assess_and_fix", Mock(return_value=(BODY, assessment)))
    monkeypatch.setattr(articles, "_polish_article", Mock(return_value=BODY))
    pauses = Mock()
    monkeypatch.setattr(articles.time, "sleep", pauses)

    def run(*answers):
        call = Mock(
            side_effect=[
                answer if isinstance(answer, Exception) else SimpleNamespace(text=answer)
                for answer in answers
            ]
        )
        monkeypatch.setattr(articles, "call_api", call)
        settings = articles.LyraSettings(minimax_api_key="fixture")
        stored = articles.generate_weekly_article(settings, week_override=WEEK)
        assert research_stages.research_cluster.call_count == 1
        assert pauses.call_count == call.call_count - 1
        return stored

    return SimpleNamespace(run=run, session=session, pauses=pauses)


@pytest.mark.parametrize(
    "first", ["", json.dumps({**GOOD, "tldr": ""}), articles.LyraAPIError("server error 500")]
)
def test_a_failed_headline_call_is_repeated_on_the_finished_body(journal, first):
    assert journal.run(first, json.dumps(GOOD)) is True
    (article,) = journal.session.add.call_args.args
    assert (article.title, article.summary) == (GOOD["headline"], GOOD["tldr"])
    assert "Synthetic field notes." in article.content


def test_the_last_failure_surfaces_and_no_placeholder_is_published(journal):
    with pytest.raises(articles.LyraAPIError, match="headline"):
        journal.run(*[""] * 10)
    assert 1 < articles.call_api.call_count < 10
    assert journal.pauses.call_count == articles.call_api.call_count - 1
    journal.session.add.assert_not_called()
