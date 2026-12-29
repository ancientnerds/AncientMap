"""What one specialist round may record: each claim once, assessed novelty, active specialists."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra.handlers import angle_specialist
from pipeline.lyra.handlers.angle_search import SearchHandler
from pipeline.lyra.research_events import ContentFetched, EventBus, FindingsProduced
from pipeline.lyra.research_state import ActiveSpecialist, ResearchAngle, ResearchState

POOL = angle_specialist.SPECIALIST_POOL
FIRST, SECOND, THIRD = POOL[:3]


def _finding(claim, *source_ids):
    return {
        "claim": claim,
        "evidence": "a dated layer",
        "source_ids": list(source_ids),
        "confidence": "high",
    }


def _pruned(*specs):
    return [ActiveSpecialist(s.id, s.name, s.domain, active=False) for s in specs]


class Run:
    """One angle, the real handler and bus, and scripted model answers."""

    def __init__(self, monkeypatch, specialists, answers=None, novelty=None, **state):
        self.angle = ResearchAngle("a", "Ur", "", search_rounds=1)
        self.angle.assigned_specialists = [s.id for s in specialists]
        self.state = ResearchState(question="q", angles=[self.angle], **state)
        self.sources = [
            self.state.registry.register_source(f"https://example.org/{n}", f"title {n}", "text")
            for n in range(3)
        ]
        self.angle.source_ids.extend(self.sources)
        self.answers = answers or {}
        self.asked: list[str] = []
        self.prompts: list[str] = []
        self.novelty = Mock(return_value=novelty)
        monkeypatch.setattr(angle_specialist, "structured_llm_call", self._answer)
        monkeypatch.setattr(angle_specialist, "minimax_chat_anthropic", self.novelty)
        self.bus = EventBus(self.state)
        angle_specialist.SpecialistHandler(self.state, self.bus, asyncio.Semaphore(1)).register()

    def _answer(self, system_prompt, user_prompt, *args, **kwargs):
        spec = next(s for s in POOL if system_prompt.startswith(f"You are {s.name}, {s.title},"))
        self.asked.append(spec.id)
        self.prompts.append(user_prompt)
        return {"findings": self.answers.get(spec.id, [])}

    def known(self, claim, *source_ids):
        """A finding of an earlier round, stored the way the handler stores it."""
        finding = _finding(claim, *source_ids)
        self.state.registry.add_claim(claim, finding["source_ids"], FIRST.id, "high")
        self.angle.findings.append(
            {**finding, "specialist_id": FIRST.id, "_source_ids": list(source_ids)}
        )
        self.angle.recent_claim_counts.append(1)
        self.angle.search_rounds = 2

    async def go(self):
        await self.bus.emit(ContentFetched("a"))

    @property
    def new_claims(self):
        return [e.new_claims for e in self.bus.history if isinstance(e, FindingsProduced)]


# --- Deduplication -----------------------------------------------------------


async def test_a_claim_repeated_in_one_answer_is_one_claim_with_all_its_sources(monkeypatch):
    run = Run(monkeypatch, [FIRST])
    s0, s1, _ = run.sources
    run.answers = {FIRST.id: [_finding("Ur was walled", s0), _finding(" ur was WALLED ", s0, s1)]}

    await run.go()

    assert not run.state.error
    assert run.new_claims == [1]
    assert [f["claim"] for f in run.angle.findings] == ["Ur was walled"]
    assert run.angle.findings[0]["source_ids"] == [s0, s1]
    assert [c.source_ids for c in run.state.registry.claims] == [[s0, s1]]


async def test_a_second_specialist_keeps_the_claim_single_and_adds_its_source(monkeypatch):
    run = Run(monkeypatch, [FIRST, SECOND])
    s0, s1, _ = run.sources
    run.answers = {
        FIRST.id: [_finding("Ur was walled", s0)],
        SECOND.id: [_finding("Ur was walled", s1)],
    }

    await run.go()

    assert run.new_claims == [1]
    (finding,) = run.angle.findings
    assert finding["specialist_id"] == FIRST.id
    assert finding["source_ids"] == [s0, s1]
    assert [c.source_ids for c in run.state.registry.claims] == [[s0, s1]]


async def test_a_known_claim_confirmed_by_a_new_source_gains_the_source_not_novelty(monkeypatch):
    run = Run(monkeypatch, [FIRST])
    s0, s1, s2 = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Ur was walled", s1)]}

    await run.go()

    assert run.new_claims == [0]
    assert run.angle.recent_claim_counts == [1, 0]
    (finding,) = run.angle.findings
    assert finding["source_ids"] == [s0, s1]
    # The cited source counts as analyzed, so the next round sends only the rest.
    run.angle.search_rounds = 3
    await run.go()
    assert f"Source #{s1}:" in run.prompts[0]
    assert f"Source #{s1}:" not in run.prompts[1]
    assert f"Source #{s2}:" in run.prompts[1]


# --- A run that failed further down the cascade -------------------------------


@pytest.mark.parametrize("error", ["", "Handler failed on ContentFetched: quota"])
async def test_a_failed_run_starts_no_further_search(monkeypatch, error):
    run = Run(monkeypatch, [FIRST])
    s0, _, _ = run.sources
    run.answers = {FIRST.id: [_finding("Ur was walled", s0)]}
    search = AsyncMock()
    monkeypatch.setattr(SearchHandler, "search_angle", search)
    run.bus.register_instance(SearchHandler(run.state, run.bus, asyncio.Semaphore(1)))

    async def later_rounds(event):
        # The bus dispatches inline: cross-pollination and the next rounds of
        # this angle run, and may fail, before round one's handler goes on.
        run.state.cross_pollinated = True
        run.angle.search_rounds = 3
        run.state.error = error

    run.bus.on(FindingsProduced, later_rounds)
    await run.go()

    assert search.await_count == (0 if error else 1)


# --- Novelty answer ----------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        "",
        "null",
        "[]",
        '"restatement"',
        "{}",
        '{"assessments": null}',
        '{"assessments": []}',
        '{"assessments": {"classification": "restatement"}}',
        '{"assessments": ["restatement", "restatement"]}',
        '{"assessments": [{"classification": "maybe"}, {"classification": null}]}',
        '{"summary": {"restatements": 2, "incremental": 0, "rabbit_holes": 0}}',
    ],
)
async def test_a_broken_novelty_answer_is_no_zero_claim_round(monkeypatch, caplog, answer):
    run = Run(monkeypatch, [FIRST], novelty=answer)
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Ur had a port", s1), _finding("Ur had a canal", s1)]}

    await run.go()

    assert not run.state.error
    assert run.angle.recent_claim_counts == [1, 2]
    assert run.angle.rabbit_holes == []
    assert "2 of 2 new claims" in caplog.text


async def test_only_the_assessed_claims_of_a_partial_answer_can_be_restatements(
    monkeypatch, caplog
):
    run = Run(
        monkeypatch, [FIRST], novelty='{"assessments": [{"classification": "restatement"}, 7]}'
    )
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Walls ringed Ur", s1), _finding("Ur had a canal", s1)]}

    await run.go()

    assert not run.state.error
    assert run.angle.recent_claim_counts == [1, 1]
    assert "1 of 2 new claims" in caplog.text


async def test_a_complete_assessment_is_counted_as_given(monkeypatch, caplog):
    answer = {
        "assessments": [
            {"classification": "restatement"},
            {"classification": "incremental"},
            {"classification": "rabbit_hole"},
        ],
        "rabbit_hole_topics": ["Dilmun trade"],
    }
    run = Run(monkeypatch, [FIRST], novelty=json.dumps(answer))
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding(f"claim {n}", s1) for n in range(3)]}

    await run.go()

    assert run.angle.recent_claim_counts == [1, 2]
    assert run.angle.rabbit_holes == ["Dilmun trade"]
    assert run.angle.effective_max_rounds == 5
    assert "new claims" not in caplog.text


async def test_explicit_restatements_complete_a_zero_claim_round(monkeypatch):
    run = Run(monkeypatch, [FIRST], novelty='{"assessments": [{"classification": "restatement"}]}')
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Walls ringed Ur", s1)]}

    await run.go()

    assert not run.state.error
    assert run.angle.recent_claim_counts == [1, 0]


@pytest.mark.parametrize(
    ("topics", "kept"),
    [
        ("Dilmun", []),
        (None, []),
        ([], []),
        ({"topic": "Dilmun"}, []),
        (["Dilmun", {"a": 1}, " "], ["Dilmun"]),
    ],
)
async def test_only_named_rabbit_holes_earn_rounds_and_frontier_nodes(
    monkeypatch, caplog, topics, kept
):
    answer = {"assessments": [{"classification": "rabbit_hole"}], "rabbit_hole_topics": topics}
    run = Run(monkeypatch, [FIRST], novelty=json.dumps(answer))
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Ur traded with Dilmun", s1)]}

    await run.go()

    assert not run.state.error
    assert run.angle.recent_claim_counts == [1, 1]
    assert run.angle.rabbit_holes == kept
    assert run.angle.effective_max_rounds == (5 if kept else 0)
    assert "rabbit_hole_topics" in caplog.text


async def test_a_missing_novelty_prompt_fails_the_run_instead_of_rating_every_claim_new(
    monkeypatch, tmp_path
):
    run = Run(monkeypatch, [FIRST], novelty="{}")
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Ur had a port", s1)]}
    monkeypatch.setattr(angle_specialist, "PROMPTS_DIR", tmp_path)

    await run.go()

    assert "FileNotFoundError" in run.state.error
    assert run.angle.recent_claim_counts == [1]


# --- Panel -------------------------------------------------------------------


async def test_a_pruned_specialist_is_not_asked_again(monkeypatch):
    run = Run(monkeypatch, [FIRST, SECOND], panel=_pruned(FIRST))

    await run.go()

    assert run.asked == [SECOND.id]
    assert run.angle.recent_claim_counts == [0]
    pruned = run.state.panel[0]
    assert (pruned.active, pruned.rounds_participated) == (False, 0)


async def test_a_new_angle_gets_no_pruned_specialist(monkeypatch):
    free = Run(monkeypatch, [])
    await free.go()
    assert len(free.asked) == 3

    pruned = [s for s in POOL if s.id in free.asked]
    run = Run(monkeypatch, [], panel=_pruned(*pruned))
    await run.go()

    assert len(run.asked) == 3
    assert not set(run.asked) & set(free.asked)
    assert set(run.angle.assigned_specialists) == set(run.asked)


async def test_an_angle_whose_specialists_were_all_pruned_gets_active_ones(monkeypatch):
    run = Run(monkeypatch, [FIRST, SECOND, THIRD], panel=_pruned(FIRST, SECOND, THIRD))

    await run.go()

    assert not run.state.error
    assert len(run.asked) == 3
    assert not set(run.asked) & {FIRST.id, SECOND.id, THIRD.id}
    assert run.angle.recent_claim_counts == [0]
    # The dossier keeps who worked on the angle before.
    assert run.angle.assigned_specialists[:3] == [FIRST.id, SECOND.id, THIRD.id]
    assert set(run.angle.assigned_specialists[3:]) == set(run.asked)


async def test_an_angle_without_any_specialist_names_itself_in_the_error(monkeypatch):
    run = Run(monkeypatch, [], force_exclude=[s.id for s in POOL])

    await run.go()

    assert "no active specialist" in run.state.error.lower()
    assert "'Ur'" in run.state.error
    assert run.asked == []
    assert run.angle.recent_claim_counts == []
    assert run.new_claims == []
