"""An empty round is a result. A failed call is not a completed round."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra import config, minimax_limiter, minimax_shared
from pipeline.lyra import convergence_orchestrator as orchestrator
from pipeline.lyra.handlers import angle_image_research, angle_specialist, dossier
from pipeline.lyra.handlers.angle_search import SearchHandler
from pipeline.lyra.handlers.convergence_checker import ConvergenceChecker
from pipeline.lyra.image_fetcher import ImageCandidate
from pipeline.lyra.minimax_limiter import InsufficientQuotaError, QuotaExhaustedError
from pipeline.lyra.minimax_shared import MiniMaxAuthError, MiniMaxTerminalError
from pipeline.lyra.research_events import (
    AllAnglesRound1Complete,
    AngleCreated,
    ContentFetched,
    EventBus,
    FindingsProduced,
    ModeratorComplete,
)
from pipeline.lyra.research_state import ActiveSpecialist, ResearchAngle, ResearchState


@pytest.mark.parametrize(
    ("five_hour", "weekly", "defer"),
    [(50, 0, True), (5, 50, True), (None, 50, False), (50, None, False), (40, 80, False)],
)
async def test_preflight_never_lifts_the_watchdogs_global_freeze(
    monkeypatch, five_hour, weekly, defer
):
    class PreflightFinished(Exception):
        pass

    reading = {
        "ok": True,
        "five_hour_remaining_percent": five_hour,
        "weekly_remaining_percent": weekly,
    }
    limiter = Mock()
    limiter.is_frozen.return_value = True
    monkeypatch.setattr(minimax_shared, "probe_minimax_quota", lambda: reading)
    monkeypatch.setattr(minimax_limiter, "limiter", limiter)
    monkeypatch.setattr(minimax_limiter, "bind_low_priority", Mock(side_effect=PreflightFinished))
    run = orchestrator.ConvergenceOrchestrator(SimpleNamespace(theo_low_priority=True))
    with pytest.raises(InsufficientQuotaError if defer else PreflightFinished):
        await run.run("q", Mock())
    limiter.unfreeze.assert_not_called()


async def test_first_round_can_complete_when_one_angle_found_no_claims():
    a = ResearchAngle("a", "Ur", "", recent_claim_counts=[1], findings=[{"claim": "one"}])
    b = ResearchAngle("b", "Uruk", "")
    state = ResearchState(question="q", angles=[a, b])
    bus = EventBus(state)
    ConvergenceChecker(state, bus, asyncio.Semaphore(1)).register()

    await bus.emit(FindingsProduced("a", 1, 1))
    assert not any(isinstance(e, AllAnglesRound1Complete) for e in bus.history)
    b.recent_claim_counts.append(0)
    await bus.emit(FindingsProduced("b", 0, 0))

    assert sum(isinstance(e, AllAnglesRound1Complete) for e in bus.history) == 1


@pytest.mark.parametrize(
    "failure", [QuotaExhaustedError, InsufficientQuotaError, MiniMaxAuthError, MiniMaxTerminalError]
)
async def test_image_queries_only_degrade_on_optional_errors(monkeypatch, failure):
    state = ResearchState(question="q", angles=[ResearchAngle("a", "Ur", "")])
    bus = EventBus(state)
    monkeypatch.setattr(
        angle_image_research,
        "_get_settings",
        lambda: SimpleNamespace(probative_images_enabled=True),
    )
    monkeypatch.setattr(
        minimax_shared, "minimax_chat_anthropic", Mock(side_effect=failure("service unavailable"))
    )
    search = AsyncMock()
    monkeypatch.setattr(SearchHandler, "search_angle", search)
    orchestrator._build_handlers(state, bus, asyncio.Semaphore(1))
    await bus.emit(AngleCreated("a"))
    if failure is MiniMaxTerminalError:
        assert not state.error
        assert state.image_candidate_pool == {"a": []}
        search.assert_awaited_once()
    else:
        assert failure.__name__ in state.error
        assert state.quota_exhausted is (failure in (QuotaExhaustedError, InsufficientQuotaError))
        assert not state.image_candidate_pool
        search.assert_not_awaited()


@pytest.mark.parametrize(
    "failure", [QuotaExhaustedError, InsufficientQuotaError, MiniMaxAuthError, MiniMaxTerminalError]
)
async def test_a_failed_specialist_call_never_counts_as_zero_claims(monkeypatch, failure):
    angle = ResearchAngle("a", "Ur", "", search_rounds=1)
    angle.assigned_specialists = [angle_specialist.SPECIALIST_POOL[0].id]
    state = ResearchState(question="q", angles=[angle])
    angle.source_ids.append(state.registry.register_source("https://example.org", "title", "text"))
    bus = EventBus(state)
    angle_specialist.SpecialistHandler(state, bus, asyncio.Semaphore(1)).register()
    call = Mock(side_effect=failure("service unavailable"))
    monkeypatch.setattr(angle_specialist, "structured_llm_call", call)

    await bus.emit(ContentFetched("a"))

    call.assert_called_once()
    assert failure.__name__ in state.error
    assert state.quota_exhausted is (failure in (QuotaExhaustedError, InsufficientQuotaError))
    assert not angle.recent_claim_counts
    assert not any(isinstance(e, FindingsProduced) for e in bus.history)


@pytest.mark.parametrize("reply", ["{}", '{"findings": null}', '{"findings": []}'])
async def test_only_an_explicit_findings_list_can_complete_a_round(monkeypatch, reply):
    angle = ResearchAngle("a", "Ur", "", search_rounds=1)
    angle.assigned_specialists = [angle_specialist.SPECIALIST_POOL[0].id]
    state = ResearchState(question="q", angles=[angle])
    angle.source_ids.append(state.registry.register_source("https://example.org", "title", "text"))
    bus = EventBus(state)
    angle_specialist.SpecialistHandler(state, bus, asyncio.Semaphore(1)).register()
    result = SimpleNamespace(content=[SimpleNamespace(text=reply)], stop_reason="end_turn")
    monkeypatch.setattr(config, "call_api", Mock(return_value=result))
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", lambda *a, **k: pytest.fail())
    await bus.emit(ContentFetched("a"))
    if reply == '{"findings": []}':
        assert not state.error
        assert angle.recent_claim_counts == [0]
    else:
        assert "findings" in state.error
        assert not angle.recent_claim_counts


MALFORMED = ["{}", "[]", '{"findings": "none"}', '{"uncertainties": ["no dates"]}']


def _specialist_round(monkeypatch, replies, *, earlier_rounds=()):
    """One round of three specialists. `replies` holds the raw answers of the first one."""
    specs = angle_specialist.SPECIALIST_POOL[:3]
    angle = ResearchAngle("a", "Ur", "", search_rounds=len(earlier_rounds) + 1)
    angle.assigned_specialists = [s.id for s in specs]
    angle.recent_claim_counts = list(earlier_rounds)
    panel = [ActiveSpecialist(s.id, s.name, s.domain) for s in specs]
    state = ResearchState(question="q", angles=[angle], panel=panel)
    angle.source_ids.append(state.registry.register_source("https://example.org", "title", "text"))
    bus = EventBus(state)
    angle_specialist.SpecialistHandler(state, bus, asyncio.Semaphore(1)).register()
    first = iter(replies)

    def answer(system):
        if system.startswith(f"You are {specs[0].name}, "):
            return next(first)
        return others(system)

    def others(system):
        spec = next(s for s in specs if system.startswith(f"You are {s.name}, "))
        return json.dumps({"findings": [{"claim": f"Seen by {spec.id}", "source_ids": []}]})

    def call_api(*, system, **kwargs):
        reply = SimpleNamespace(text=answer(system))
        return SimpleNamespace(content=[reply], stop_reason="end_turn", usage={})

    monkeypatch.setattr(config, "call_api", call_api)
    monkeypatch.setattr(
        minimax_shared, "minimax_chat_anthropic", lambda system, *a, **k: answer(system)
    )
    return SimpleNamespace(specs=specs, angle=angle, panel=panel, state=state, bus=bus)


@pytest.mark.parametrize("reply", MALFORMED)
async def test_a_malformed_answer_costs_the_round_only_that_specialist(monkeypatch, reply):
    run = _specialist_round(monkeypatch, [reply] * 4)
    await run.bus.emit(ContentFetched("a"))
    assert not run.state.error
    assert [f["claim"] for f in run.angle.findings] == [f"Seen by {s.id}" for s in run.specs[1:]]
    assert [e.new_claims for e in run.bus.history if isinstance(e, FindingsProduced)] == [2]
    assert run.angle.recent_claim_counts == [2]
    # No answer is neither participation nor a round without a contribution.
    silent = run.panel[0]
    assert (silent.rounds_participated, silent.consecutive_zero_rounds) == (0, 0)
    assert any(run.specs[0].id in entry["msg"] for entry in run.state.debug_log)


@pytest.mark.parametrize("reply", MALFORMED)
async def test_a_specialist_is_asked_again_after_a_malformed_answer(monkeypatch, reply):
    good = '{"findings": [{"claim": "Ur was walled", "source_ids": []}]}'
    run = _specialist_round(monkeypatch, [reply, good])
    await run.bus.emit(ContentFetched("a"))
    assert not run.state.error
    assert run.angle.findings[0]["claim"] == "Ur was walled"
    assert run.angle.recent_claim_counts == [3]


@pytest.mark.parametrize(
    ("replies", "saturated"), [(["{}"] * 2, False), (['{"findings": []}'], True)]
)
async def test_a_round_with_a_missing_answer_cannot_saturate_the_angle(
    monkeypatch, replies, saturated
):
    run = _specialist_round(monkeypatch, replies, earlier_rounds=[0])
    # The other two repeat what the angle already knows.
    run.angle.findings = [{"claim": f"Seen by {s.id}"} for s in run.specs[1:]]
    await run.bus.emit(ContentFetched("a"))
    assert not run.state.error
    assert [e.new_claims for e in run.bus.history if isinstance(e, FindingsProduced)] == [0]
    assert run.angle.saturated is saturated
    # The round is over either way, so the convergence checker does not wait for it.
    assert len(run.angle.recent_claim_counts) == 2


async def test_a_quota_failure_ends_the_round_despite_valid_answers(monkeypatch):
    def out_of_quota():
        raise QuotaExhaustedError("plan is spent")
        yield

    run = _specialist_round(monkeypatch, out_of_quota())
    await run.bus.emit(ContentFetched("a"))
    assert run.state.quota_exhausted
    assert not run.angle.findings
    assert not run.angle.recent_claim_counts


async def test_image_pool_is_complete_when_nested_search_persists_the_dossier(monkeypatch):
    state = ResearchState(question="q", angles=[ResearchAngle("a", "Ur", "")])
    bus = EventBus(state)
    image = ImageCandidate("https://example.org/image", "wikimedia", "Ur")
    queries = AsyncMock(return_value=["Ur"])
    monkeypatch.setattr(
        angle_image_research,
        "_get_settings",
        lambda: SimpleNamespace(probative_images_enabled=True),
    )
    monkeypatch.setattr(angle_image_research, "generate_queries_for_angle", queries)
    monkeypatch.setattr(angle_image_research, "fetch_candidates", AsyncMock(return_value=[image]))
    saved = []
    rounds = 0

    async def search(self, angle_id):
        # The bus dispatches inline. Cross-pollination emits AngleCreated again
        # and the last search can reach ModeratorComplete before either returns.
        nonlocal rounds
        rounds += 1
        await self.bus.emit(AngleCreated(angle_id) if rounds == 1 else ModeratorComplete())

    async def save(self):
        saved.append(dict(self.state.image_candidate_pool))

    monkeypatch.setattr(SearchHandler, "search_angle", search)
    monkeypatch.setattr(dossier.DossierHandler, "_persist_dossier", save)
    orchestrator._build_handlers(state, bus, asyncio.Semaphore(1))

    await bus.emit(AngleCreated("a"))

    assert not state.error
    assert saved == [{"a": [image.to_dict()]}]
    queries.assert_awaited_once()
