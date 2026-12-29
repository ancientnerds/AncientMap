# SPDX-License-Identifier: AGPL-3.0-only
"""A prompt is part of the image. Without it the run fails instead of skipping the step,
and a broken query refinement keeps the queries the angle has."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra.handlers import angle_search, moderator, synthesis
from pipeline.lyra.minimax_shared import MiniMaxTerminalError
from pipeline.lyra.research_events import (
    AllAnglesSaturated,
    DebateComplete,
    EventBus,
    ModeratorComplete,
    SynthesisReady,
)
from pipeline.lyra.research_state import ResearchAngle, ResearchPhase, ResearchState


@pytest.mark.parametrize(
    ("module", "handler", "missing", "trigger", "finished"),
    [
        (moderator, "ModeratorHandler", "theo_moderator.txt", DebateComplete, ModeratorComplete),
        (synthesis, "SynthesisHandler", "v2_cross_angle.txt", AllAnglesSaturated, SynthesisReady),
    ],
)
async def test_a_missing_prompt_fails_the_run(
    monkeypatch, tmp_path, caplog, module, handler, missing, trigger, finished
):
    (tmp_path / "theo_synthesis.txt").write_text("Combine the findings.", encoding="utf-8")
    monkeypatch.setattr(module, "PROMPTS_DIR", tmp_path)
    call = Mock(return_value={})
    monkeypatch.setattr(module, "structured_llm_call", call)
    state = ResearchState(
        question="q", angles=[ResearchAngle("a", "Ur", "")], phase=ResearchPhase.EXPLORING
    )
    bus = EventBus(state)
    getattr(module, handler)(state, bus, asyncio.Semaphore(1)).register()

    await bus.emit(trigger())

    assert "FileNotFoundError" in state.error
    assert missing in caplog.text
    assert not any(isinstance(e, finished) for e in bus.history)
    call.assert_not_called()


@pytest.fixture
def refining(monkeypatch):
    """An angle after its first round, a stand-in for its next search and one model answer."""
    angle = ResearchAngle("a", "Ur", "", search_queries=["Ur dates"], search_rounds=1)
    state = ResearchState(question="q", angles=[angle])
    handler = angle_search.SearchHandler(state, EventBus(state), asyncio.Semaphore(1))
    handler.search_angle = AsyncMock()

    def answer(reply):
        given = (
            Mock(side_effect=reply) if isinstance(reply, Exception) else Mock(return_value=reply)
        )
        monkeypatch.setattr(angle_search, "minimax_chat_anthropic", given)
        return angle, handler

    return answer


async def test_a_missing_refinement_prompt_stops_the_search(monkeypatch, tmp_path, refining):
    _, handler = refining("{}")
    monkeypatch.setattr(angle_search, "PROMPTS_DIR", tmp_path)
    with pytest.raises(FileNotFoundError, match="v2_query_refinement"):
        await handler.refine_and_search("a", ["no dates"])
    handler.search_angle.assert_not_awaited()


@pytest.mark.parametrize(
    "reply",
    [
        '["Ur kiln"]',
        '"Ur kiln"',
        "null",
        "7",
        "{}",
        '{"refined_queries": null}',
        '{"refined_queries": "Ur kiln"}',
        '{"refined_queries": [{"targets_gap": "dates"}, 7, null, {"query": 3}, {"query": " "}]}',
        "not json",
        "",
    ],
)
async def test_an_unusable_refinement_keeps_the_queries_and_says_so(refining, caplog, reply):
    angle, handler = refining(reply)
    await handler.refine_and_search("a", ["no dates"])
    assert angle.search_queries == ["Ur dates"]
    handler.search_angle.assert_awaited_once_with("a")
    assert "query refinement" in caplog.text


@pytest.mark.parametrize("fenced", [False, True])
async def test_a_refinement_keeps_its_usable_queries(refining, caplog, fenced):
    reply = '{"refined_queries": [{"query": "Ur kiln dates"}, {"targets_gap": "x"}, " Ur bricks "]}'
    angle, handler = refining(f"```json\n{reply}\n```" if fenced else reply)
    await handler.refine_and_search("a", ["no dates"])
    assert angle.search_queries == ["Ur kiln dates", "Ur bricks"]
    assert "targets_gap" in caplog.text


async def test_a_refinement_call_that_failed_keeps_the_queries(refining, caplog):
    """Passed before too: the terminal error is logged once, not also as a broken answer."""
    angle, handler = refining(MiniMaxTerminalError("400 refused"))
    await handler.refine_and_search("a", ["no dates"])
    assert angle.search_queries == ["Ur dates"]
    assert "400 refused" in caplog.text
    assert len(caplog.records) == 1
