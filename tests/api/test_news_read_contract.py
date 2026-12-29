# SPDX-License-Identifier: AGPL-3.0-only
"""Use the same publication, verification and timestamp rules for every story reader."""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.routes import news
from api.services.story_related import StoryRow, related_stories
from pipeline.database import NewsArticle, NewsChannel, NewsItem, NewsVideo
from tests.fake_sql import OrmSession, RecordingSession


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(news, "cache_get", lambda key: None)
    monkeypatch.setattr(news, "cache_set", Mock())


def _story(seconds, approved=False, item_id=1):
    video = NewsVideo(
        id="abc", title="A dig", channel=NewsChannel(id="channel", name="Dig"), channel_id="channel"
    )
    return NewsItem(
        id=item_id,
        headline="The excavation",
        summary="A trench",
        post_text="Excavation report",
        significance=2,
        video=video,
        video_id=video.id,
        timestamp_seconds=seconds,
        verified_at=datetime(2026, 12, 20),
        created_at=datetime(2026, 12, 19),
        radar_verified=approved,
    )


def _feed(session):
    app = FastAPI()
    app.include_router(news.router)
    app.dependency_overrides[news.get_db] = lambda: session
    response = TestClient(app).get("/feed")
    assert response.status_code == 200
    return response.json()["items"]


def test_story_detail_and_filters_only_reference_stories_past_the_scorer():
    db = OrmSession()
    with pytest.raises(HTTPException) as exc:
        news.get_news_item(1, db=db)
    assert exc.value.status_code == 404
    news.get_news_filters(db=db)
    for sql in db.sql:
        if "news_items" in sql:
            assert "news_items.post_text IS NOT NULL" in sql
            assert "news_items.significance >= 2" in sql


def test_an_uncategorized_scored_story_is_not_speculative():
    db = OrmSession()
    _feed(db)
    for sql in db.sql:
        assert "news_items.news_category IS DISTINCT FROM 'speculative'" in sql


def test_feed_cache_distinguishes_an_explicit_country_from_no_filter():
    db = OrmSession()
    app = FastAPI()
    app.include_router(news.router)
    app.dependency_overrides[news.get_db] = lambda: db
    client = TestClient(app)
    for path in ["/feed", "/feed?country=all"]:
        assert client.get(path).status_code == 200
    unfiltered, filtered = news.cache_set.call_args_list
    assert unfiltered.args[0] != filtered.args[0]


@pytest.mark.parametrize("seconds", [None, 0, 12])
def test_timestamp_matches_across_detail_feed_and_journal(seconds):
    item = _story(seconds)
    detail = news.get_news_item(item.id, db=OrmSession([[item]]))
    (feed_item,) = _feed(OrmSession([[item], [item]]))
    citation = _citations(seconds, [item])["V1"]
    expected = None if seconds is None else f"https://www.youtube.com/watch?v=abc&t={seconds}s"
    for obj in [detail.model_dump(), feed_item, citation.model_dump()]:
        assert obj["timestamp_seconds"] == seconds
        assert obj["youtube_deep_url"] == expected


@pytest.mark.parametrize("approved", [True, False])
def test_a_verification_attempt_alone_is_not_approval(approved):
    item = _story(30, approved=approved)
    detail = news.get_news_item(item.id, db=OrmSession([[item]]))
    (feed_item,) = _feed(OrmSession([[item], [item]]))
    for obj in [detail.model_dump(), feed_item]:
        assert obj["verified_at"] == item.verified_at.isoformat()
        assert obj["verified"] is approved


def test_a_story_checked_before_outcomes_were_recorded_keeps_its_label():
    item = _story(30)
    item.verified_at = datetime(2026, 11, 3)
    detail = news.get_news_item(item.id, db=OrmSession([[item]]))
    (feed_item,) = _feed(OrmSession([[item], [item]]))
    assert detail.verified is feed_item["verified"] is True
    item.verified_at = None
    assert news.get_news_item(item.id, db=OrmSession([[item]])).verified is False


def _citations(seconds, items):
    query = "" if seconds is None else f"?t={seconds}"
    article = NewsArticle(id=1, content=f"### Videos\nV1. [Video](https://youtu.be/abc{query})")
    return news.article_citations(1, db=OrmSession([[article], items]))


def test_an_untimed_item_cannot_match_a_timed_journal_reference():
    assert _citations(5, [_story(None)]) == {}
    items = [_story(None), _story(15, item_id=2)]
    assert _citations(5, items)["V1"].id == 2
    assert _citations(75, items)["V1"].id == 2
    assert _citations(76, items) == {}


@pytest.mark.parametrize("pipeline", [None, "news", "radar", "article"])
def test_heartbeat_query_failure_is_not_cached_as_offline(pipeline):
    def read(db):
        if pipeline is None:
            return news.get_lyra_status(db=db)
        return news.get_pipeline_status(pipeline=pipeline, db=db)

    failed = Mock()
    failed.execute.side_effect = RuntimeError("heartbeat query failed")
    with pytest.raises(RuntimeError, match="heartbeat query failed"):
        read(failed)
    news.cache_set.assert_not_called()
    assert read(RecordingSession()).status == "offline"


@pytest.mark.parametrize("steps", [{"fetch": {"count": 1, "elapsed": 0.1}}, {"fetch": None}, []])
def test_an_invalid_step_is_not_reported_as_a_success(steps):
    row = (datetime.now(UTC), "ok", None, steps)
    db = RecordingSession({"FROM pipeline_heartbeats": [row]})
    with pytest.raises(ValueError):
        news.get_pipeline_status(pipeline="news", db=db)
    news.cache_set.assert_not_called()


def test_failed_cycles_can_have_no_step_data():
    row = (datetime.now(UTC), "error", "fetch failed", None)
    db = RecordingSession({"FROM pipeline_heartbeats": [row]})
    result = news.get_pipeline_status(pipeline="news", db=db)
    assert not result.last_cycle_ok
    assert result.steps == {}
    assert result.last_error == "fetch failed"


@pytest.mark.parametrize("limit", [0, 1, 2])
def test_related_story_category_fill_respects_an_explicit_lower_limit(limit):
    rows = [
        StoryRow(i, str(i), (), "", "", "", 3, datetime(2026, 12, 1), "conservation")
        for i in range(5)
    ]
    assert len(related_stories(rows[0], rows, limit=limit)) == limit
