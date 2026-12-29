"""A model answer that is no query list is reported and never ends the run."""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra import minimax_shared, story_web_queries, tweet_verifier
from pipeline.lyra.angle_image_queries import parse_queries
from pipeline.lyra.handlers import angle_image_research
from pipeline.lyra.minimax_limiter import QuotaExhaustedError
from pipeline.lyra.research_events import AngleCreated, EventBus
from pipeline.lyra.research_state import ResearchAngle, ResearchState

BROKEN = [
    '["Nebra sky disc", "Dresden Codex"]',
    '[{"queries": ["Nebra sky disc"]}]',
    '"Nebra sky disc"',
    "null",
    "7",
    "{}",
    '{"queries": null}',
    '{"queries": "Nebra sky disc"}',
    "not json",
    "",
]


@pytest.mark.parametrize("answer", BROKEN)
def test_an_answer_without_a_query_list_is_named_as_broken(caplog, answer):
    with caplog.at_level(logging.WARNING):
        assert parse_queries(answer) == []
    assert "no query list" in caplog.text


def test_an_explicitly_empty_query_list_is_not_broken(caplog):
    with caplog.at_level(logging.WARNING):
        assert parse_queries('{"queries": []}') == []
        assert parse_queries('Here you are: {"queries": ["Nebra sky disc"]}') == ["Nebra sky disc"]
    assert not caplog.records


@pytest.mark.parametrize("answer", ['["Nebra sky disc"]', '"Nebra sky disc"', "null"])
async def test_a_wrong_root_skips_the_angles_images_and_keeps_the_run(monkeypatch, caplog, answer):
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", Mock(return_value=answer))
    monkeypatch.setattr(
        angle_image_research,
        "_get_settings",
        lambda: SimpleNamespace(probative_images_enabled=True),
    )
    fetch = AsyncMock(return_value=[])
    monkeypatch.setattr(angle_image_research, "fetch_candidates", fetch)
    state = ResearchState(question="q", angles=[ResearchAngle("a", "Ur", "")])
    bus = EventBus(state)
    angle_image_research.AngleImageResearchHandler(state, bus, asyncio.Semaphore(1)).register()

    await bus.emit(AngleCreated("a"))

    assert not state.error
    assert state.image_candidate_pool == {"a": []}
    fetch.assert_not_awaited()
    assert "no query list" in caplog.text


@pytest.mark.parametrize("answer", ['["Nebra sky disc"]', '"Nebra sky disc"', "null"])
def test_a_wrong_root_gives_the_story_check_no_queries_and_says_why(monkeypatch, caplog, answer):
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", Mock(return_value=answer))
    assert story_web_queries.generate_queries_for_item("A dig at Ur", ["a fact"], None) == []
    assert "no query list" in caplog.text


@pytest.mark.parametrize(
    "failure",
    [
        QuotaExhaustedError("weekly limit reached"),
        minimax_shared.MiniMaxAuthError("login failed"),
        minimax_shared.MiniMaxTerminalError("400 bad request"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_a_failed_query_call_is_named_before_the_post_text_is_searched(
    monkeypatch, caplog, failure
):
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", Mock(side_effect=failure))
    search = Mock(return_value=[])
    verifier = tweet_verifier.WebVerifier(None, "prompt", "model", Mock(), search)
    story = SimpleNamespace(
        id=6609, headline="A dig", facts=[], post_text="A dig at Ur", web_sources=[]
    )
    status, _, _ = tweet_verifier.web_verify_item(story, verifier, None)
    assert status == "no_results"
    search.assert_called_once_with(None, "A dig at Ur")
    [warning] = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert "6609" in warning and str(failure) in warning and type(failure).__name__ in warning
