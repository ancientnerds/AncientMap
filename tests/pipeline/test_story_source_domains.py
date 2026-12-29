"""A blocked domain is blocked on every subdomain, in both source steps of the story verifier."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import httpx
import pytest

from pipeline.lyra import blocked_domains, config, story_web_queries, tweet_verifier

BLOCKED = [
    "https://old.reddit.com/r/Archaeology",
    "https://m.facebook.com/dig",
    "https://WWW.Reddit.com/r/Archaeology",
    "https://reddit.com:443/r/Archaeology",
]
ALLOWED = "https://news.example.org/dig"


@pytest.fixture
def settings():
    return config.LyraSettings(
        llm_backend="anthropic", anthropic_api_key="test", minimax_api_key=""
    )


@pytest.mark.parametrize("blocked", BLOCKED)
def test_the_web_check_reads_no_blocked_subdomain(monkeypatch, settings, blocked):
    monkeypatch.setattr(story_web_queries, "generate_queries_for_item", lambda *args: ["query"])
    hits = [SimpleNamespace(url=url, title="A dig", snippet="A dig.") for url in (blocked, ALLOWED)]
    chat = Mock(return_value='{"verdict": "VERIFIED"}')
    verifier = tweet_verifier.WebVerifier(None, "prompt", "model", chat, Mock(return_value=hits))
    item = SimpleNamespace(id=1, headline="A dig", facts=[], post_text="A dig.", web_sources=[])
    assert tweet_verifier.web_verify_item(item, verifier, settings)[0] == "ok"
    assert [source["url"] for source in item.web_sources] == [ALLOWED]
    assert blocked not in chat.call_args.args[3]


@pytest.mark.parametrize("blocked", BLOCKED)
def test_a_description_link_to_a_blocked_subdomain_is_not_a_source(monkeypatch, settings, blocked):
    video = SimpleNamespace(
        id="video",
        title="A dig",
        tags=[],
        transcript_text="0:00 A dig.",
        description="Sources",
        status="posted",
    )
    item = SimpleNamespace(
        id=1,
        post_text="A dig.",
        headline="A dig",
        verified_at=None,
        timestamp_seconds=None,
        web_sources=[],
    )
    session = MagicMock()
    session.get.return_value = video
    query = session.query.return_value.filter.return_value
    query.all.return_value = [item]
    query.count.return_value = 0
    monkeypatch.setattr(tweet_verifier, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(
        tweet_verifier, "_extract_from_description", lambda *args: ([], [blocked, ALLOWED])
    )
    monkeypatch.setattr(
        tweet_verifier,
        "verify_single_post",
        lambda *args, **kwargs: {"verification_level": "VERIFY_AS_IS", "timestamp": ""},
    )
    monkeypatch.setattr(blocked_domains, "is_public_http_url", lambda url: True)
    head = Mock(return_value=SimpleNamespace(status_code=200))
    monkeypatch.setattr(httpx, "head", head)
    assert tweet_verifier.verify_video_posts(video, settings) == 1
    assert item.web_sources == [
        {
            "title": "news.example.org",
            "url": ALLOWED,
            "snippet": "Linked in video description",
        }
    ]
    assert [call.args[0] for call in head.call_args_list] == [ALLOWED]
