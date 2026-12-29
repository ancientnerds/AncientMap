"""Only visible stories can replace one another in feed deduplication."""

from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest

from pipeline.database import NewsItem
from pipeline.lyra import config, tweet_deduplicator
from pipeline.news_visibility import public_story_criteria


@pytest.fixture
def recent(monkeypatch):
    session = MagicMock()
    query = session.query.return_value
    posts = [
        NewsItem(id=n, headline="Coins", post_text="Found 312 coins in Egypt.", significance=4)
        for n in (30, 20, 10)
    ]
    query.filter.return_value.order_by.return_value.limit.return_value.all.return_value = posts
    monkeypatch.setattr(tweet_deduplicator, "get_session", lambda: nullcontext(session))
    return query, posts


def test_newest_matching_story_retains_its_text(recent):
    query, posts = recent
    assert tweet_deduplicator.deduplicate_posts(config.LyraSettings()) == 2
    assert "DESC" in str(query.filter.return_value.order_by.call_args.args[0])
    assert posts[0].post_text == "Found 312 coins in Egypt."
    for duplicate in posts[1:]:
        assert duplicate.post_text is None
        assert duplicate.news_category == "duplicate"


def test_withdrawn_or_unscored_posts_cannot_displace_public_stories(recent):
    query, _ = recent
    tweet_deduplicator.deduplicate_posts(config.LyraSettings())
    filters = query.filter.call_args.args
    for criterion in public_story_criteria():
        assert any(criterion.compare(predicate) for predicate in filters)


def test_direct_and_scheduled_calls_use_the_same_configured_threshold(monkeypatch, recent):
    _, posts = recent
    settings = config.LyraSettings(dedup_similarity_threshold=0.5)
    monkeypatch.setattr(config, "_cached_settings", settings)
    for item in posts:
        item.post_text = "Coins found in Egypt."
    assert tweet_deduplicator.deduplicate_posts() == 0
    assert tweet_deduplicator.deduplicate_posts(settings) == 0
