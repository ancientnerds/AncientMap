"""Incomplete model answers must stay distinct from editorial decisions."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from pydantic import ValidationError

from pipeline.lyra import (
    config,
    minimax_shared,
    relevance_gate,
    significance_scorer,
    story_reverify,
    story_web_queries,
    summarizer,
    tweet_generator,
    tweet_verifier,
)


@pytest.fixture
def video():
    return SimpleNamespace(
        id="video",
        title="A dig",
        description=None,
        tags=[],
        transcript_text="0:00 An excavation.",
        duration_minutes=12,
        published_at=None,
        status="transcribed",
        summary_json={"key_topics": []},
    )


@pytest.fixture
def settings():
    return config.LyraSettings(
        llm_backend="anthropic", anthropic_api_key="test", minimax_api_key=""
    )


def _response(payload):
    return config.NormalizedResponse(content=[config.TextBlock(text=json.dumps(payload))])


def test_unknown_backend_cannot_silently_route_to_anthropic():
    with pytest.raises(ValidationError, match="llm_backend"):
        config.LyraSettings(llm_backend="minmax")


@pytest.mark.parametrize("backend", ["minimax", "anthropic"])
def test_key_for_another_backend_does_not_authorize_requests(settings, backend):
    settings.llm_backend = backend
    settings.anthropic_api_key = "test" if backend == "minimax" else ""
    settings.minimax_api_key = "test" if backend == "anthropic" else ""
    assert not config.has_llm_key(settings)


@pytest.mark.parametrize("retry", [False, True])
@pytest.mark.parametrize("payload", [{}, {"mentions": "broken"}, {"mentions": ["bad"]}])
def test_grounding_must_see_the_actual_mentions(monkeypatch, payload, retry, settings):
    schema = {
        "type": "object",
        "properties": {"mentions": {"type": "array", "items": {"type": "object"}}},
        "required": ["mentions"],
    }
    first = Mock(return_value=_response(payload))
    if retry:
        first.side_effect = config.LyraAPIError("transient error")
    monkeypatch.setattr(config, "call_api", first)
    monkeypatch.setattr(
        minimax_shared, "minimax_chat_anthropic", Mock(return_value=json.dumps(payload))
    )
    assert (
        minimax_shared.structured_llm_call(
            "system", "window", schema, 1000, settings, temperature=0.2, coerce=False
        )
        == payload
    )


@pytest.mark.parametrize("answer", [{}, [], {"is_archaeology": "false"}, {"is_archaeology": 0}])
def test_incomplete_video_relevance_defers(monkeypatch, video, settings, answer):
    monkeypatch.setattr(summarizer, "call_api", Mock(return_value=_response(answer)))
    assert summarizer._check_relevance(video, settings) is None


@pytest.mark.parametrize("payload", [{}, [], {"key_topics": None}])
def test_missing_topics_are_retryable(monkeypatch, video, settings, payload):
    monkeypatch.setattr(summarizer, "_check_relevance", lambda *args: True)
    monkeypatch.setattr(summarizer, "call_api", Mock(return_value=_response(payload)))
    session = MagicMock()
    session.get.return_value = video
    monkeypatch.setattr(summarizer, "get_session", lambda: nullcontext(session))
    assert summarizer.summarize_video(video, settings) is False
    assert video.status == "transcribed"
    session.add.assert_not_called()


def test_deliberately_empty_topics_still_skip(monkeypatch, video, settings):
    monkeypatch.setattr(summarizer, "_check_relevance", lambda *args: True)
    monkeypatch.setattr(summarizer, "call_api", Mock(return_value=_response({"key_topics": []})))
    session = MagicMock()
    session.get.return_value = video
    monkeypatch.setattr(summarizer, "get_session", lambda: nullcontext(session))
    assert summarizer.summarize_video(video, settings) is False
    assert video.status == "skipped"


@pytest.mark.parametrize("missing", ["summary", "posts", "verify", "score"])
def test_minimax_stages_do_not_require_an_anthropic_key(monkeypatch, video, settings, missing):
    settings.llm_backend = "minimax"
    settings.minimax_api_key = "test"
    settings.anthropic_api_key = ""
    if missing == "summary":
        call = Mock(return_value=None)
        monkeypatch.setattr(summarizer, "_check_relevance", call)
        summarizer.summarize_video(video, settings)
    else:
        module = {"posts": tweet_generator, "verify": tweet_verifier, "score": significance_scorer}[
            missing
        ]
        session = MagicMock()
        query = session.query.return_value.filter.return_value
        query.all.return_value = []
        query.count.return_value = 0
        call = Mock(return_value=nullcontext(session))
        monkeypatch.setattr(module, "get_session", call)
        if missing == "posts":
            tweet_generator.generate_posts_for_video(video, settings)
        elif missing == "verify":
            tweet_verifier.verify_video_posts(video, settings)
        else:
            significance_scorer.rescore_pending_items(settings)
    assert call.called


@pytest.mark.parametrize("result", [{}, {"verdict": "MAYBE"}, {"verdict": None}])
def test_missing_web_verdict_cannot_reinstate_a_story(monkeypatch, settings, result):
    item = SimpleNamespace(
        id=1, significance=1, headline="A dig", facts=[], post_text="An excavation.", web_sources=[]
    )
    hit = SimpleNamespace(url="https://example.org/a", title="A dig", snippet="An excavation.")
    monkeypatch.setattr(story_web_queries, "generate_queries_for_item", lambda *args: ["query"])
    verifier = tweet_verifier.WebVerifier(
        None, "prompt", "model", Mock(return_value=json.dumps(result)), Mock(return_value=[hit])
    )
    score = Mock(return_value={"significance": 5, "news_category": "excavation", "reason": "dig"})
    monkeypatch.setattr(story_reverify, "score_item", score)
    outcome, reason = story_reverify._reinstate_one(None, item, verifier, settings)
    assert outcome == "failed"
    assert "verdict" in reason
    score.assert_not_called()
    assert item.significance == 1


def test_failed_checks_do_not_count_as_web_verified(monkeypatch, settings):
    items = [SimpleNamespace(id=n, significance=5, post_text="A dig") for n in range(2)]
    monkeypatch.setattr(tweet_verifier, "open_web_verifier", lambda settings: object())
    monkeypatch.setattr(
        tweet_verifier,
        "web_verify_item",
        Mock(side_effect=[("failed", None, "no answer"), ("ok", {"verdict": "VERIFIED"}, None)]),
    )
    assert tweet_verifier._web_verify_items(items, settings) == 1


@pytest.mark.parametrize("answer", [{"message": "?"}, {"relevant": "false"}, {"relevant": 0}])
async def test_malformed_theo_relevance_is_fail_open_but_visible(monkeypatch, caplog, answer):
    monkeypatch.setattr(
        relevance_gate, "minimax_chat_anthropic", Mock(return_value=json.dumps(answer))
    )
    assert await relevance_gate.check_relevance("A dig?") is None
    assert "failing OPEN" in caplog.text


@pytest.fixture
def pending_story(monkeypatch, video):
    video.status = "summarized"
    video.summary_json = {"key_topics": [{"headline": "Coins"}, {"headline": "A dig"}]}
    item = SimpleNamespace(
        id=1,
        headline="A dig",
        facts=[],
        post_text=None,
        timestamp_range=None,
        verified_at=None,
        timestamp_seconds=None,
        news_category=None,
        significance=None,
    )
    session = MagicMock()
    session.get.return_value = video
    query = session.query.return_value.filter.return_value
    query.all.return_value = [item]
    query.count.side_effect = lambda: int(
        item.verified_at is None if video.status == "posted" else item.post_text is None
    )
    for module in (tweet_generator, tweet_verifier):
        monkeypatch.setattr(module, "get_session", lambda: nullcontext(session))
    return item, session


@pytest.mark.parametrize("payload", [{}, [], {"posts": "bad"}, {"posts": None}])
def test_missing_post_list_is_not_a_completed_video(
    monkeypatch, video, settings, pending_story, payload
):
    monkeypatch.setattr(tweet_generator, "call_api", Mock(return_value=_response(payload)))
    assert tweet_generator.generate_posts_for_video(video, settings) == 0
    assert video.status == "summarized"


def test_retry_cannot_assign_completed_topic_to_pending_story(
    monkeypatch, video, settings, pending_story
):
    item, _ = pending_story
    posts = [{"headline": "Coins", "tweet": "The mint struck coins."}]
    monkeypatch.setattr(tweet_generator, "call_api", Mock(return_value=_response({"posts": posts})))
    assert tweet_generator.generate_posts_for_video(video, settings) == 0
    assert item.post_text is None
    assert video.status == "posted"  # existing zero-match stop


def test_all_pending_story_queries_exclude_duplicates(monkeypatch, video, settings, pending_story):
    item, session = pending_story
    posts = [{"headline": "A dig!", "tweet": "Pottery."}]
    monkeypatch.setattr(tweet_generator, "call_api", Mock(return_value=_response({"posts": posts})))
    assert tweet_generator.generate_posts_for_video(video, settings) == 1
    assert item.post_text == "Pottery."
    for query in session.query.return_value.filter.call_args_list:
        assert any("news_category IS DISTINCT FROM" in str(predicate) for predicate in query.args)


@pytest.mark.parametrize("tweet", ["  ", "#excavation", "(08:58-11:48)"])
def test_empty_post_after_cleanup_is_never_assigned(
    monkeypatch, video, settings, pending_story, tweet
):
    item, _ = pending_story
    posts = [{"headline": item.headline, "tweet": tweet}]
    monkeypatch.setattr(tweet_generator, "call_api", Mock(return_value=_response({"posts": posts})))
    assert tweet_generator.generate_posts_for_video(video, settings) == 0
    assert item.post_text is None


@pytest.mark.parametrize(
    "answer",
    [
        {"verification_level": "SKIP"},
        {"verification_level": "MODIFY", "suggested_modification": None},
        {"verification_level": "MODIFY", "suggested_modification": {"modified_text": "  "}},
        {"verification_level": "MODIFY", "suggested_modification": {"modified_text": 1}},
        ["VERIFY_AS_IS"],
    ],
)
def test_malformed_verification_does_not_consume_checkpoint(
    monkeypatch, video, settings, pending_story, answer
):
    video.status = "posted"
    item, _ = pending_story
    item.post_text = "A dig."
    monkeypatch.setattr(tweet_verifier, "call_api", Mock(return_value=_response(answer)))
    assert tweet_verifier.verify_video_posts(video, settings) == 0
    assert item.post_text == "A dig."
    assert item.verified_at is None
    assert video.status == "posted"


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"significance": True},
        {"significance": 5.2},
        {"significance": 11},
        {"significance": 0},
        {"news_category": "typo"},
        {"reason": None},
    ],
)
def test_invalid_score_does_not_decide_story_visibility(monkeypatch, video, settings, bad_fields):
    item = SimpleNamespace(id=1, facts=[], post_text="A dig.")
    answer = {"significance": 4, "news_category": "excavation", "reason": "A dig.", **bad_fields}
    monkeypatch.setattr(significance_scorer, "call_api", Mock(return_value=_response(answer)))
    assert significance_scorer._rescore_item(item, video, "A channel", "prompt", settings) is None


@pytest.mark.parametrize("headline", [None, " ", 13])
def test_missing_headline_cannot_create_an_unmatchable_topic(
    monkeypatch, video, settings, headline
):
    topic = {"headline": headline, "facts": ["Coins were found."]}
    monkeypatch.setattr(summarizer, "_check_relevance", lambda *args: True)
    monkeypatch.setattr(
        summarizer, "call_api", Mock(return_value=_response({"key_topics": [topic]}))
    )
    session = MagicMock()
    session.get.return_value = video
    session.query.return_value.filter.return_value.all.return_value = []
    monkeypatch.setattr(summarizer, "get_session", lambda: nullcontext(session))
    assert summarizer.summarize_video(video, settings) is False
    assert video.status == "transcribed"
    session.add.assert_not_called()


def test_summary_and_story_rows_keep_the_same_topic_limit(monkeypatch, video, settings):
    topics = [{"headline": name, "facts": ["A fact."]} for name in ("Coins", "A dig")]
    monkeypatch.setattr(summarizer, "_check_relevance", lambda *args: True)
    monkeypatch.setattr(summarizer, "_calculate_topic_limit", lambda *args: 1)
    monkeypatch.setattr(
        summarizer, "call_api", Mock(return_value=_response({"key_topics": topics}))
    )
    session = MagicMock()
    session.get.return_value = video
    session.query.return_value.filter.return_value.all.return_value = []
    monkeypatch.setattr(summarizer, "get_session", lambda: nullcontext(session))
    assert summarizer.summarize_video(video, settings)
    session.add.assert_called_once()
    assert video.summary_json["key_topics"] == [topics[0]]
