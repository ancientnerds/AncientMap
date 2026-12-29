"""What one specialist round may record: each claim once, assessed novelty, active specialists."""

import asyncio
import json
from dataclasses import asdict
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra.handlers import angle_specialist
from pipeline.lyra.handlers.angle_search import SearchHandler
from pipeline.lyra.minimax_shared import MiniMaxTerminalError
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
        answer = self.answers.get(spec.id, [])
        if isinstance(answer, Exception):
            raise answer
        return {"findings": answer}

    def known(self, claim, *source_ids):
        """A finding of an earlier round, stored the way the handler stores it."""
        finding = _finding(claim, *source_ids)
        self.state.registry.add_claim(claim, finding["source_ids"], FIRST.id, "high")
        self.angle.findings.append({**finding, "specialist_id": FIRST.id})
        self.angle.analyzed_sources.update({sid: [] for sid in source_ids})
        self.angle.recent_claim_counts.append(1)
        self.angle.search_rounds = 2

    async def go(self):
        await self.bus.emit(ContentFetched("a"))

    async def next_round(self, *new_urls):
        """The next search found only `new_urls` besides what the angle has.

        Returns who was asked in the round, with the numbers of the sources each one got.
        """
        for url in new_urls:
            sid = self.state.registry.register_source(url, "title", "text")
            self.sources.append(sid)
            self.angle.source_ids.append(sid)
        self.angle.search_rounds += 1
        before = len(self.asked)
        await self.go()
        return self.read(before)

    def read(self, start=0):
        return {
            spec_id: [n for n, sid in enumerate(self.sources) if f"Source #{sid}:" in prompt]
            for spec_id, prompt in zip(self.asked[start:], self.prompts[start:], strict=True)
        }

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
    s0, s1, _ = run.sources
    run.known("Ur was walled", s0)
    run.answers = {FIRST.id: [_finding("Ur was walled", s1)]}

    await run.go()

    assert run.new_claims == [0]
    assert run.angle.recent_claim_counts == [1, 0]
    (finding,) = run.angle.findings
    assert finding["source_ids"] == [s0, s1]


# --- Every source is analysed once --------------------------------------------


NEW = "https://example.org/new"
FAILED = MiniMaxTerminalError("no findings list")


async def test_a_source_without_a_finding_is_not_analysed_again(monkeypatch):
    run = Run(monkeypatch, [FIRST])
    run.answers = {FIRST.id: [_finding("Ur was walled", run.sources[0])]}

    await run.go()
    assert run.read() == {FIRST.id: [0, 1, 2]}

    assert await run.next_round(NEW) == {FIRST.id: [3]}
    assert "- Ur was walled" in run.prompts[-1]


async def test_without_an_unread_source_no_specialist_is_called(monkeypatch):
    run = Run(monkeypatch, [FIRST])
    run.answers = {FIRST.id: [_finding("Ur was walled", run.sources[0])]}
    await run.go()

    assert await run.next_round() == {}

    assert not run.state.error
    assert run.new_claims == [1, 0]
    assert run.angle.recent_claim_counts == [1, 0]
    # A round nobody was asked in says nothing about the specialist.
    (specialist,) = run.state.panel
    assert (specialist.rounds_participated, specialist.consecutive_zero_rounds) == (1, 0)
    assert not run.angle.saturated

    assert await run.next_round() == {}
    assert run.angle.saturated


async def test_a_round_without_an_unread_source_still_starts_the_next_search(monkeypatch):
    run = Run(monkeypatch, [FIRST], cross_pollinated=True)
    run.answers = {FIRST.id: [_finding("Ur was walled", run.sources[0])]}
    await run.go()
    search = AsyncMock()
    monkeypatch.setattr(SearchHandler, "search_angle", search)
    run.bus.register_instance(SearchHandler(run.state, run.bus, asyncio.Semaphore(1)))

    assert await run.next_round() == {}

    search.assert_awaited_once_with("a")


async def test_only_the_specialist_whose_call_failed_gets_the_source_again(monkeypatch):
    run = Run(monkeypatch, [FIRST, SECOND])
    run.answers = {FIRST.id: FAILED}
    await run.go()
    assert run.read() == {FIRST.id: [0, 1, 2], SECOND.id: [0, 1, 2]}

    run.answers = {}
    assert await run.next_round(NEW) == {FIRST.id: [0, 1, 2, 3], SECOND.id: [3]}
    assert await run.next_round() == {}
    assert not run.state.error


async def test_a_specialist_who_fails_on_the_same_sources_again_does_not_end_the_run(monkeypatch):
    run = Run(monkeypatch, [FIRST, SECOND])
    run.answers = {FIRST.id: FAILED}
    await run.go()

    assert await run.next_round() == {FIRST.id: [0, 1, 2]}

    # The others analysed the sources. The missing answer is no round without claims.
    assert not run.state.error
    assert run.angle.recent_claim_counts == [None, None]
    assert not run.angle.saturated

    run.answers = {FIRST.id: [_finding("Ur was walled", run.sources[0])]}
    assert await run.next_round() == {FIRST.id: [0, 1, 2]}
    assert run.angle.recent_claim_counts == [None, None, 1]


async def test_the_angle_carries_what_was_analysed_through_the_saved_state(monkeypatch):
    run = Run(monkeypatch, [FIRST, SECOND])
    run.answers = {FIRST.id: FAILED}
    await run.go()

    # The way the persistence handlers write an angle: as a dict, in a JSON column.
    run.angle = ResearchAngle(**json.loads(json.dumps(asdict(run.angle))))
    run.state.angles = [run.angle]
    run.answers = {}

    assert await run.next_round(NEW) == {FIRST.id: [0, 1, 2, 3], SECOND.id: [3]}


async def test_replaced_specialists_get_only_the_sources_nobody_analysed(monkeypatch):
    run = Run(monkeypatch, [FIRST])
    await run.go()
    run.state.panel[0].active = False

    # Nothing to read: nobody is recruited for it either.
    assert await run.next_round() == {}
    assert run.angle.assigned_specialists == [FIRST.id]

    run.angle.recent_claim_counts, run.angle.saturated = [None, None], False
    asked = await run.next_round(NEW)
    assert len(asked) == 3
    assert FIRST.id not in asked
    assert all(numbers == [3] for numbers in asked.values())


# --- Bonus rounds -------------------------------------------------------------


@pytest.mark.parametrize(
    ("holes_per_round", "max_rounds"),
    [((3, 1), [7, 7]), ((1, 3), [5, 7]), ((2, 0), [6, 6]), ((9, 1), [8, 8])],
)
async def test_a_later_round_never_takes_granted_bonus_rounds_back(
    monkeypatch, holes_per_round, max_rounds
):
    run = Run(monkeypatch, [FIRST])
    run.known("Ur was walled", run.sources[0])
    run.angle.search_rounds = 1
    seen = []

    for number, holes in enumerate(holes_per_round):
        run.novelty.return_value = json.dumps(
            {
                "assessments": [{"classification": "rabbit_hole" if holes else "incremental"}],
                "rabbit_hole_topics": [f"hole {number}.{n}" for n in range(holes)],
            }
        )
        run.answers = {FIRST.id: [_finding(f"claim {number}", run.sources[1])]}
        await run.next_round(f"{NEW}/{number}")
        seen.append(run.angle.effective_max_rounds)

    assert not run.state.error
    assert seen == max_rounds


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
