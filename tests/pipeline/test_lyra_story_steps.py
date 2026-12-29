"""A story keeps the post, the score and the page it already earned (posts, rescore, dedup)."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from pipeline.database import NewsItem
from pipeline.lyra import config, significance_scorer, tweet_deduplicator, tweet_generator


@pytest.fixture
def settings():
    return config.LyraSettings(
        llm_backend="anthropic", anthropic_api_key="test", minimax_api_key=""
    )


def _response(payload):
    return config.NormalizedResponse(content=[config.TextBlock(text=json.dumps(payload))])


def _story(headline, post_text=None):
    return SimpleNamespace(
        id=headline,
        headline=headline,
        post_text=post_text,
        timestamp_range=None,
        news_category=None,
        significance=None,
    )


def _generate(monkeypatch, settings, stories, posts):
    """One pass over a summarized video whose topics carry the stories' headlines."""
    video = SimpleNamespace(
        id="video",
        published_at=None,
        status="summarized",
        summary_json={"key_topics": [{"headline": story.headline} for story in stories]},
    )
    session = MagicMock()
    session.get.return_value = video
    query = session.query.return_value.filter.return_value
    query.all.side_effect = lambda: [s for s in stories if s.post_text is None]
    query.count.side_effect = lambda: sum(s.post_text is None for s in stories)
    monkeypatch.setattr(tweet_generator, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(tweet_generator, "call_api", Mock(return_value=_response({"posts": posts})))
    tweet_generator.generate_posts_for_video(video, settings)
    return video.status


def _post(headline, tweet):
    return {"headline": headline, "tweet": tweet, "timestamp_range": None}


@pytest.mark.parametrize(
    ("stored", "echoed"),
    [
        ("Göbekli Tepe pillars dated to 9500 BC", "Gobekli Tepe pillars dated to 9500 BC"),
        ("Beer & bread at Giza", "Beer and bread at Giza"),
        ("Beer & bread at Giza", None),
    ],
)
def test_an_altered_headline_does_not_orphan_the_story(monkeypatch, settings, stored, echoed):
    story = _story(stored)
    status = _generate(monkeypatch, settings, [story], [_post(echoed, "A post.")])
    assert story.post_text == "A post."
    assert status == "posted"


def test_a_folded_accent_matches_without_the_full_set_of_posts(monkeypatch, settings):
    stories = [_story("Göbekli Tepe pillars"), _story("Roman road")]
    status = _generate(monkeypatch, settings, stories, [_post("Gobekli Tepe pillars", "Pillars.")])
    assert [story.post_text for story in stories] == ["Pillars.", None]
    assert status == "summarized"


def test_the_place_of_a_post_names_the_topic_and_never_a_pending_story(monkeypatch, settings):
    # A retry sends all topics again. The finished story keeps its text, and the
    # altered headline in the second place belongs to the second topic.
    done, pending = _story("Coins & seals", "Done."), _story("Beer & bread")
    posts = [_post("Coins and seals", "Coins again."), _post("Beer and bread", "Bread.")]
    status = _generate(monkeypatch, settings, [done, pending], posts)
    assert (done.post_text, pending.post_text) == ("Done.", "Bread.")
    assert status == "posted"


def test_a_post_that_names_a_finished_story_is_not_moved_to_another(monkeypatch, settings):
    done, pending = _story("Coins", "Done."), _story("Beer & bread")
    posts = [_post("Beer and bread", "Bread."), _post("Coins!", "Coins again.")]
    _generate(monkeypatch, settings, [done, pending], posts)
    assert (done.post_text, pending.post_text) == ("Done.", None)


def test_a_headline_match_wins_over_the_place(monkeypatch, settings):
    stories = [_story("Coins"), _story("Beer & bread")]
    posts = [_post("Beer and bread", "Bread."), _post("Coins", "Coins found.")]
    _generate(monkeypatch, settings, stories, posts)
    # The altered headline stands in the place of a story that has its own post.
    assert [story.post_text for story in stories] == ["Coins found.", None]


def test_a_short_answer_leaves_no_place_to_match_by(monkeypatch, settings):
    stories = [_story("Coins"), _story("Beer & bread")]
    _generate(monkeypatch, settings, stories, [_post("Beer and bread", "Bread.")])
    assert [story.post_text for story in stories] == [None, None]


def _score(monkeypatch, settings, category, tag):
    item = SimpleNamespace(id=1, facts=[], post_text="A dig.")
    video = SimpleNamespace(title="A dig", published_at=None)
    answer = {
        "significance": 6,
        "news_category": category,
        "speculative_tag": tag,
        "reason": "A dig.",
    }
    monkeypatch.setattr(significance_scorer, "call_api", Mock(return_value=_response(answer)))
    result = significance_scorer._rescore_item(item, video, "A channel", "prompt", settings)
    assert result is not None
    significance_scorer.apply_rescore(item, result)
    return item


@pytest.mark.parametrize("tag", ["", "none", "N/A", ["giants"], None, "giants"])
def test_the_tag_of_another_category_does_not_hold_the_score(monkeypatch, settings, caplog, tag):
    item = _score(monkeypatch, settings, "excavation", tag)
    assert (item.significance, item.speculative_tag) == (6, None)
    assert not caplog.records


@pytest.mark.parametrize("tag", ["", "aliens", ["giants"]])
def test_an_unlisted_tag_stays_missing_and_is_named(monkeypatch, settings, caplog, tag):
    item = _score(monkeypatch, settings, "speculative", tag)
    assert (item.significance, item.speculative_tag) == (6, None)
    assert "speculative_tag" in caplog.text


def test_a_listed_tag_is_stored(monkeypatch, settings):
    assert _score(monkeypatch, settings, "speculative", "giants").speculative_tag == "giants"


def _deduplicate(monkeypatch, *posts, threshold=0.4):
    """Run the step over the public stories `(id, text)`, newest first as the query sorts them."""
    items = [
        NewsItem(id=number, headline="Coins", post_text=text, significance=4)
        for number, text in sorted(posts, reverse=True)
    ]
    session = MagicMock()
    ordered = session.query.return_value.filter.return_value.order_by.return_value
    ordered.limit.return_value.all.return_value = items
    monkeypatch.setattr(tweet_deduplicator, "get_session", lambda: nullcontext(session))
    cleared = tweet_deduplicator.deduplicate_posts(
        config.LyraSettings(dedup_similarity_threshold=threshold)
    )
    kept = {item.id for item in items if item.post_text is not None}
    assert {item.id for item in items if item.news_category == "duplicate"} == (
        {number for number, _text in posts} - kept
    )
    assert cleared == len(posts) - len(kept)
    return kept


def test_the_published_page_outlives_a_later_story_of_the_same_find(monkeypatch):
    text = "Found 312 coins in Egypt."
    assert _deduplicate(monkeypatch, (100, text), (900, text), (901, text)) == {100}


def test_a_cleared_duplicate_does_not_take_another_story_with_it(monkeypatch):
    # 20 resembles both others, which do not resemble each other.
    posts = (10, "Granite quarry"), (20, "Granite quarry, coin hoard"), (30, "Coin hoard")
    assert _deduplicate(monkeypatch, *posts, threshold=0.15) == {10, 30}
