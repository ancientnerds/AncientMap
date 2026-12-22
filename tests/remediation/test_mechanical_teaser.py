"""Lane WB, the write side: the two lanes of a step, their plan, the acceptance and the closing.

`mechanical/teaser.py` plans a run's outcomes as two cell lanes per step of at most 100 sites -
`teaser-prov-sNNN` (`unified_sites.raw_data`) and `teaser-card-sNNN` (`card_stats.card_description`,
the first lane that may clear its column). `mechanical/apply.py` writes them like every other lane.
DB-less: production is a fixture export, the SQL is asserted as rendered text. Each rule is asserted
by the refusal it produces (`mechanical/mutation_sweep.py "teaser:"`).
"""

from __future__ import annotations

import dataclasses
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

from mechanical import apply as A  # noqa: E402
from mechanical import lane as L  # noqa: E402
from mechanical import plan as MP  # noqa: E402
from mechanical import teaser as W  # noqa: E402
from phase4 import model4 as M  # noqa: E402

from pipeline.utils import card_provenance as CP  # noqa: E402
from tests.remediation import teaser_cases as T  # noqa: E402

PROV = W.teaser_lane(W.PROV, 1)
CARD = W.teaser_lane(W.CARD, 1)
P5_KEY = {"lane": "W", "desc_sha256": "0" * 64, "card": {"items": [], "text_sha256": "1" * 64}}


#: The verification an accepted outcome carries (`teaser/run.py outcomes`): its one claim proven.
VERIFICATION = {
    "stage": "verify",
    "batch_id": "verify-001",
    "answered_by": "teaser-verify-001",
    "answered_at": "2026-09-26T13:00:00+00:00",
    "card": "c",
    "verdict": "VERIFIED",
    "unproven": 0,
    "claims": [
        {
            "claim": "lived in from roughly 3180 BC",
            "verdict": "SUPPORTED",
            "url": "https://example.org/skara-brae",
            "quote": "occupied from roughly 3180 BC to around 2500 BC",
            "quote_outcome": "found",
            "proven": True,
        }
    ],
}


def outcome(site_id: str = T.SKARA, status: str = W.ACCEPTED, **over: Any) -> dict[str, Any]:
    accepted = status == W.ACCEPTED
    base: dict[str, Any] = {
        "site_id": site_id,
        "name": T.NAMES[site_id],
        "desc_sha256": T.sha(T.DESCRIPTIONS.get(site_id) or ""),
        "status": status,
        "reason": None if accepted else "failed-after-two-rewrites",
        "card": T.GOOD.get(site_id) if accepted else None,
        "writer": {"stage": "write", "answered_by": "teaser-write-001", "answered_at": "t"}
        if accepted
        else None,
        "provenance": T.teaser(site_id) if accepted else None,
        "findings": [] if accepted else [{"card": "x", "reasons": ["Unsupported."]}],
        "attempts": 1 if accepted else 3,
        "verification": "VERIFIED" if accepted else None,
        "verifications": [VERIFICATION] if accepted else [],
    }
    base.update(over)
    return base


def live(site_id: str = T.SKARA, **over: Any) -> W.Live:
    raw = {"description_citations": [], "_description_provenance": P5_KEY}
    base = W.Live(
        site_id=site_id,
        name=T.NAMES[site_id],
        description=T.DESCRIPTIONS.get(site_id),
        scope_status=None,
        raw_data=json.dumps(raw, ensure_ascii=False),
        has_card_row=True,
        card=T.OLD_CARD,
    )
    return replace(base, **over)


# ------------------------------------------------------------------------------ the lanes
class TestTheLanes:
    def test_each_step_has_its_own_two_lanes(self) -> None:
        assert (PROV.name, PROV.run_stamp) == ("teaser-prov-s001", "wb-teaser-prov-s001")
        assert (CARD.name, CARD.run_stamp) == ("teaser-card-s001", "wb-teaser-card-s001")
        assert PROV.target is L.UNIFIED_SITES and CARD.target is L.CARD_STATS
        assert CARD.out_dir_name == "mechanical_teaser/s001/card"
        assert W.teaser_lane(W.CARD, 12).rollback_run_stamp == "wb-teaser-card-s012-rollback"
        with pytest.raises(ValueError, match="1-999"):
            W.teaser_lane(W.CARD, 1000)

    def test_only_the_card_column_is_cleared(self) -> None:
        (card,) = CARD.cells
        assert card.clears and card.fills_null and card.max_chars == 200
        (raw,) = PROV.cells
        assert not raw.clears and raw.fills_null

    def test_the_lanes_resolve_by_name_for_apply(self) -> None:
        assert L.resolve_lane("teaser-card-s007") == W.teaser_lane(W.CARD, 7)
        assert L.resolve_lane("teaser-prov-s007") == W.teaser_lane(W.PROV, 7)
        with pytest.raises(KeyError):
            L.resolve_lane("teaser-card-7")
        assert A.readback_for(CARD) == W.teaser_readback(CARD)
        assert "curated sites carrying a teaser provenance" in A.readback_for(CARD)

    def test_the_planner_reads_the_outcomes_in_the_run_cli_s_spelling(self) -> None:
        from teaser import run as R

        assert (W.RUNS, W.ACCEPTED, W.CLEARED) == (R.RUNS, R.ACCEPTED, R.CLEARED)
        assert W.lane_of("teaser-prov-s003") == W.teaser_lane(W.PROV, 3)

    def test_the_premises_are_the_description_and_the_provenance(self) -> None:
        assert PROV.premise_sql == L.ORPHAN_CITATIONS.premise_sql
        assert CARD.premise_sql.startswith(
            "coalesce(u.raw_data -> '_card_provenance' ->> 'text_sha256', '') || '|' || "
        )


# ------------------------------------------------------------------------------ the clear
def card_record(old: str | None, new: str | None, **over: Any) -> A.ChangeRecord:
    base = A.ChangeRecord(
        site_id=T.SKARA,
        site_name="Skara Brae",
        old_value=old,
        new_value=new,
        rule="teaser-card",
        condition="c",
        reason="r",
        evidence=({"source": "s", "quote": "q"},),
        premise="a|b|c",
        column="card_description",
    )
    return replace(base, **over)


class TestTheClear:
    def test_a_clear_and_its_reversal_are_valid_on_the_card_lane(self) -> None:
        A.validate_records([card_record(T.OLD_CARD, None)], lane=CARD)
        A.validate_records([card_record(None, T.OLD_CARD)], lane=CARD, rollback=True)

    def test_a_lane_that_does_not_clear_refuses_a_null(self) -> None:
        record = card_record("x", None, column="raw_data")
        with pytest.raises(MP.PlanError, match="never clears a column"):
            A.validate_records([record], lane=PROV)

    def test_null_to_null_is_never_a_change(self) -> None:
        with pytest.raises(MP.PlanError, match="NULL to NULL"):
            A.validate_records([card_record(None, None)], lane=CARD)

    def test_guard_2_lets_the_card_lane_write_null_and_nothing_else(self) -> None:
        sql = A.render_transaction([card_record(T.OLD_CARD, None)], site_ids=[T.SKARA], lane=CARD)
        guard2 = sql.split("scope guard 2")[1].split("scope guard 3")[0]
        assert "p.new_value IS NULL" not in guard2
        assert "p.new_value::character varying IS NOT DISTINCT FROM" in guard2
        assert "length(p.new_value) > 200" in guard2
        prov = A.render_transaction(
            [card_record("{}", '{"a": 1}', column="raw_data")], site_ids=[T.SKARA], lane=PROV
        )
        assert "p.new_value IS NULL" in prov.split("scope guard 2")[1].split("scope guard 3")[0]


# ------------------------------------------------------------------------------ the decision
class TestTheDecision:
    def test_an_accepted_card_writes_its_provenance_and_the_card(self) -> None:
        prov, card = W.classify(outcome(), live(), {}, "wb-test")
        written = json.loads(prov.new_value)
        assert CP.validate(written["_card_provenance"]) == T.teaser(T.SKARA)
        assert written["_description_provenance"]["card"] is None
        assert written["description_citations"] == []
        assert prov.premise == T.sha(T.DESCRIPTIONS[T.SKARA])
        assert (card.old_value, card.new_value) == (T.OLD_CARD, T.GOOD[T.SKARA])
        text_sha = T.sha(T.GOOD[T.SKARA])
        desc_sha = T.sha(T.DESCRIPTIONS[T.SKARA])
        assert card.premise == f"{text_sha}|{desc_sha}|{desc_sha}"
        assert card.evidence[1]["quote"].startswith("the site's main facts [S1]")

    def test_the_verifier_and_its_verdict_are_the_write_s_evidence(self) -> None:
        _prov, card = W.classify(outcome(), live(), {}, "wb-test")
        verifier = card.evidence[2]
        assert (
            verifier["source"]
            == "lane WB run wb-test: verifier teaser-verify-001 (verify), VERIFIED"
        )
        assert (
            verifier["quote"]
            == "lived in from roughly 3180 BC [SUPPORTED: https://example.org/skara-brae]"
        )
        assert "web-verified VERIFIED" in card.note and len(card.evidence) == 3

    def test_a_web_fact_the_card_rests_on_is_evidence_of_its_write(self) -> None:
        fact = {"id": "W1", "url": "https://en.wikipedia.org/wiki/X", "quote": "In 1850 a storm."}
        provenance = CP.build(
            run="wb-test",
            ai_system=M.AI_SYSTEM,
            card=T.GOOD[T.SKARA],
            description=T.DESCRIPTIONS[T.SKARA],
            stage="check-v",
            checker="teaser-check-v-001",
            checked_at="2026-09-26T14:00:00+00:00",
            claims=[{"claim": "a storm in 1850", "support": ["W1"]}],
            verify={
                **T.VERIFIED,
                "stage": "verify2",
                "by": "teaser-verify2-001",
                "text_sha256": T.sha(T.GOOD[T.SKARA]),
            },
            web_facts=[fact],
        )
        _prov, card = W.classify(outcome(provenance=provenance), live(), {}, "wb-test")
        assert card.evidence[-1] == {
            "source": "web fact W1",
            **{k: fact[k] for k in ("url", "quote")},
        }

    @pytest.mark.parametrize("verification", [None, "CONTRADICTED", "UNPROVEN"])
    def test_an_accepted_card_that_is_not_verified_is_never_written(self, verification) -> None:
        decided = W.classify(outcome(verification=verification), live(), {}, "wb-test")
        assert decided.reason == W.NOT_VERIFIED

    def test_an_outcome_from_before_the_verification_is_never_written(self) -> None:
        old = {k: v for k, v in outcome().items() if k not in ("verification", "verifications")}
        assert W.classify(old, live(), {}, "wb-test").reason == W.NOT_VERIFIED

    def test_a_card_contradicted_after_its_rewrite_is_cleared(self) -> None:
        cleared = outcome(status=W.CLEARED, reason="contradicted-after-verify")
        prov, card = W.classify(cleared, live(), {}, "wb-test")
        assert (card.old_value, card.new_value) == (T.OLD_CARD, None)
        assert card.rule == "card-clear-contradicted-after-verify"
        assert json.loads(prov.new_value)["_description_provenance"]["card"] is None

    def test_a_site_no_card_can_be_written_for_is_cleared_like_any_other(self) -> None:
        """Lane WB's `name-undrawable` clear (every name form holds a glyph the shorts font cannot
        draw, `teaser/run.py`): the site's card is cleared and the journal says why."""
        proof = (
            "no card can be written: every name form contains a glyph the shorts font cannot "
            "draw - 'Jabal al-ʿHayn' ('ʿ')"
        )
        cleared = outcome(
            T.JABAL,
            status=W.CLEARED,
            reason="name-undrawable",
            findings=[{"card": None, "reasons": [proof]}],
            attempts=0,
        )
        prov, card = W.classify(cleared, live(T.JABAL), {}, "wb-test")
        assert (card.old_value, card.new_value) == (T.OLD_CARD, None)
        assert card.rule == "card-clear-name-undrawable"
        assert card.note == "card cleared (name-undrawable)"
        assert card.evidence == (
            {
                "source": "lane WB run wb-test: name-undrawable",
                "url": "output/remediation/teaser/runs/wb-test/OUTCOMES.jsonl",
                "quote": proof,
            },
        )
        assert card.premise == f"||{T.sha(T.DESCRIPTIONS[T.JABAL])}"
        assert json.loads(prov.new_value)["_description_provenance"]["card"] is None

    def test_a_cleared_card_removes_the_teaser_provenance_and_writes_null(self) -> None:
        raw = json.dumps({"_card_provenance": T.teaser(T.SKARA)}, ensure_ascii=False)
        prov, card = W.classify(outcome(status=W.CLEARED), live(raw_data=raw), {}, "wb-test")
        assert json.loads(prov.new_value) == {}
        assert card.new_value is None
        assert card.premise == f"||{T.sha(T.DESCRIPTIONS[T.SKARA])}"

    def test_a_clear_without_anything_to_remove_writes_only_the_card(self) -> None:
        prov, card = W.classify(outcome(status=W.CLEARED), live(raw_data=None), {}, "wb-test")
        assert prov is None and card.new_value is None

    def test_nothing_to_change_is_listed(self) -> None:
        decided = W.classify(
            outcome(status=W.CLEARED), live(raw_data=None, card=None), {}, "wb-test"
        )
        assert decided.reason == W.NOTHING_TO_CHANGE

    def test_a_null_raw_data_gets_an_object(self) -> None:
        prov, _card = W.classify(outcome(), live(raw_data=None), {}, "wb-test")
        assert prov.old_value is None
        assert set(json.loads(prov.new_value)) == {"_card_provenance"}

    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            ({"description": "A description edited after the check."}, W.STALE_DESCRIPTION),
            ({"scope_status": "retired"}, W.SITE_RETIRED),
            ({"has_card_row": False}, W.NO_CARD_ROW),
            ({"raw_data": "[1, 2]"}, W.RAW_DATA_NOT_OBJECT),
            ({"raw_data": '{"a":1}'}, W.NOT_REPRINTED),
        ],
    )
    def test_a_site_that_changed_is_listed_not_written(self, change: dict, reason: str) -> None:
        assert W.classify(outcome(), live(**change), {}, "wb-test").reason == reason

    def test_a_site_the_export_did_not_return_is_listed(self) -> None:
        assert W.classify(outcome(), None, {}, "wb-test").reason == W.NOT_CURATED

    def test_a_cell_whose_journal_does_not_end_at_the_live_value_is_listed(self) -> None:
        link = MP.JournalLink(1, "phase5:p5-0001:chunk-0001", "P5/card", None, "Another card.")
        decided = W.classify(outcome(), live(), {(T.SKARA, "card_description"): [link]}, "r")
        assert decided.reason == "journal-disagrees"

    def test_the_raw_data_journal_is_compared_as_json(self) -> None:
        raw = live().raw_data
        reordered = json.dumps(dict(reversed(list(json.loads(raw).items()))))
        link = MP.JournalLink(1, "phase4l:p4l-0001:chunk-0001", "P4/l", None, reordered)
        decided = W.classify(outcome(), live(), {(T.SKARA, "raw_data"): [link]}, "r")
        assert not isinstance(decided, MP.Verdict)

    def test_a_step_writes_at_most_100_sites(self) -> None:
        many = [outcome(site_id=T.SKARA)] * 101
        with pytest.raises(MP.PlanError, match="at most 100"):
            W.build_step(1, "r", many, {}, {}, built_at="t")


def test_a_provenance_names_one_of_the_two_disclosure_strings_and_no_third() -> None:
    for system in sorted(M.AI_SYSTEMS):
        provenance = {**T.teaser(T.SKARA), "ai_system": system}
        prov, _card = W.classify(outcome(provenance=provenance), live(), {}, "wb-test")
        assert json.loads(prov.new_value)["_card_provenance"]["ai_system"] == system
    third = {**T.teaser(T.SKARA), "ai_system": "Claude Opus (Anthropic): test"}
    with pytest.raises(ValueError, match="is not one of"):
        W.classify(outcome(provenance=third), live(), {}, "wb-test")


# ------------------------------------------------------------------------------ plan and accept
def export_for(lives: list[W.Live], journal: list[dict] | None = None) -> str:
    return T.tagged(
        {
            "site": [
                {
                    "site_id": s.site_id,
                    "name": s.name,
                    "country": s.country,
                    "description": s.description,
                    "scope_status": s.scope_status,
                    "raw_data": s.raw_data,
                    "has_card_row": s.has_card_row,
                    "card": s.card,
                    "alt_names": list(s.alt_names),
                }
                for s in lives
            ],
            "journal": journal or [],
        }
    )


OUTCOMES = [outcome(T.SKARA), outcome(T.NEWGRANGE, status=W.CLEARED)]
LIVES = [live(T.SKARA), live(T.NEWGRANGE)]


def planned(tmp_path: Path) -> Path:
    root = tmp_path / "mechanical_teaser"
    W.plan_step("wb-test", 1, read=lambda _sql: export_for(LIVES), root=root, outcomes=OUTCOMES)
    return root


def closed(root: Path, step: int = 1, *, reverted: bool = False) -> None:
    """The closing record `accept` (written: `ACCEPTED/`) or `close-reverted` (undone: `REVERTED/`)
    leaves."""
    W._record_closing(W.REVERTED_DIR if reverted else W.ACCEPTED_DIR, step, root, {})


class TestThePlan:
    def test_a_step_writes_both_lanes_and_their_undo(self, tmp_path: Path) -> None:
        root = planned(tmp_path)
        for kind, cells in ((W.PROV, 2), (W.CARD, 2)):
            rows = A.load_records(root / "s001" / kind / "PLAN.jsonl")
            assert len(rows) == cells
            A.validate_records(rows, lane=W.teaser_lane(kind, 1))
            undo = (root / "s001" / kind / "ROLLBACK.sql").read_text(encoding="utf-8")
            assert undo.startswith("-- plan sha256 ")
            assert f"wb-teaser-{kind}-s001-rollback" in undo
        steps = W.read_steps(root)
        assert steps[0]["outcomes"] == sorted([T.SKARA, T.NEWGRANGE])

    def test_the_next_step_waits_for_the_acceptance_of_the_last(self, tmp_path: Path) -> None:
        root = planned(tmp_path)
        more = [outcome(T.STONEHENGE)]
        with pytest.raises(MP.PlanError, match="step 1 has no acceptance"):
            W.plan_step("wb-test", 2, read=lambda _: "", root=root, outcomes=[*OUTCOMES, *more])
        with pytest.raises(MP.PlanError, match="the next step is 2"):
            W.plan_step("wb-test", 3, read=lambda _: "", root=root, outcomes=more)

    def test_a_planned_site_is_not_planned_again(self) -> None:
        steps = [{"step": 1, "run": "wb-test", "outcomes": [T.SKARA]}]
        assert [o["site_id"] for o in W.next_outcomes("wb-test", OUTCOMES, steps)] == [T.NEWGRANGE]
        again = W.next_outcomes("wb-test", OUTCOMES, steps, frozenset({1}))
        assert [o["site_id"] for o in again] == sorted([T.SKARA, T.NEWGRANGE])

    def test_a_run_is_named_by_its_name_or_by_its_directory(self, tmp_path: Path) -> None:
        """`plan --run` takes the run as `teaser/run.py --run` does - its directory - or its bare
        name; a directory outside the runs directory is no run of lane WB."""
        assert W.run_name("wb-pilot-2026-09-27") == "wb-pilot-2026-09-27"
        assert W.run_name("output/remediation/teaser/runs/wb-pilot-2026-09-27") == (
            "wb-pilot-2026-09-27"
        )
        assert W.run_name(str(W.RUNS / "wb-mass-1")) == "wb-mass-1"
        with pytest.raises(MP.PlanError, match="not a run directory"):
            W.run_name(str(tmp_path / "wb-pilot-2026-09-27"))


def written_state() -> tuple[list[W.Live], list[dict[str, Any]]]:
    """Production after both lanes of step 1 were applied as planned."""
    prov, card = W.classify(outcome(), live(), {}, "wb-test")
    skara = live(raw_data=prov.new_value, card=card.new_value)
    newgrange_prov, newgrange_card = W.classify(
        outcome(T.NEWGRANGE, status=W.CLEARED), live(T.NEWGRANGE), {}, "wb-test"
    )
    newgrange = live(T.NEWGRANGE, raw_data=newgrange_prov.new_value, card=None)
    journal = [
        {"row_pk": v.site_id, "column_name": v.column, "run_stamp": stamp,
         "old_value": v.old_value, "new_value": v.new_value}
        for v, stamp in (
            (prov, PROV.run_stamp), (card, CARD.run_stamp),
            (newgrange_prov, PROV.run_stamp), (newgrange_card, CARD.run_stamp),
        )
    ]  # fmt: skip
    return [skara, newgrange], journal


class TestTheAcceptance:
    def _accept(self, tmp_path: Path, lives: list[W.Live], journal: list[dict]) -> tuple:
        root = planned(tmp_path)
        run_dir = tmp_path / "runs" / "wb-test"
        run_dir.mkdir(parents=True)
        (run_dir / "OUTCOMES.jsonl").write_text(
            "".join(json.dumps(o) + "\n" for o in OUTCOMES), encoding="utf-8"
        )
        original = W.RUNS
        W.RUNS = tmp_path / "runs"
        try:
            code, found = W.accept_step(1, read=lambda _sql: export_for(lives, journal), root=root)
        finally:
            W.RUNS = original
        return code, found, root

    def test_the_written_step_is_accepted(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        code, found, root = self._accept(tmp_path, lives, journal)
        assert (code, found) == (0, [])
        assert W.accepted(1, root)

    def test_an_acceptance_is_recorded_once(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        _code, _found, root = self._accept(tmp_path, lives, journal)
        path = root / "ACCEPTED" / "step-001.json"
        path.write_text('{"step": 1, "reverted": false, "first": true}', encoding="utf-8")
        run_dir = tmp_path / "runs"
        original = W.RUNS
        W.RUNS = run_dir
        try:
            code, found = W.accept_step(1, read=lambda _sql: export_for(lives, journal), root=root)
        finally:
            W.RUNS = original
        assert (code, found) == (0, [])
        assert json.loads(path.read_text(encoding="utf-8"))["first"] is True

    def test_a_card_that_does_not_hold_is_a_deviation(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        lives[0] = replace(lives[0], card="Another card.")
        code, found, root = self._accept(tmp_path, lives, journal)
        assert code == 1 and not W.accepted(1, root)
        assert any("does not hold the planned value" in line for line in found)
        assert any("not the accepted one" in line for line in found)

    def test_a_missing_journal_row_is_a_deviation(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        _code, found, _root = self._accept(tmp_path, lives, journal[1:])
        assert any("journal row(s) for" in line for line in found)

    def test_a_rollback_row_is_a_deviation(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        undo = {**journal[1], "run_stamp": CARD.rollback_run_stamp}
        _code, found, _root = self._accept(tmp_path, lives, [*journal, undo])
        assert any("rollback journal row" in line for line in found)

    def test_a_phase5_card_key_left_behind_is_a_deviation(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        raw = json.loads(lives[0].raw_data)
        raw["_description_provenance"] = P5_KEY
        lives[0] = replace(lives[0], raw_data=json.dumps(raw, ensure_ascii=False))
        _code, found, _root = self._accept(tmp_path, lives, journal)
        assert any("still names a card" in line for line in found)

    def test_a_stale_provenance_is_a_deviation(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        lives[0] = replace(lives[0], description="Edited since.")
        _code, found, _root = self._accept(tmp_path, lives, journal)
        assert any("stale" in line for line in found)


# ------------------------------------------------------------------------------ the undo
def undone_state() -> tuple[list[W.Live], list[dict[str, Any]]]:
    """Production after step 1 was written and both `ROLLBACK.sql` files ran: every cell holds its
    value from before the step again, each write followed by its inverse."""
    _lives, journal = written_state()
    undos = [
        {
            **row,
            "run_stamp": (PROV if row["column_name"] == "raw_data" else CARD).rollback_run_stamp,
            "old_value": row["new_value"],
            "new_value": row["old_value"],
        }
        for row in journal
    ]
    return list(LIVES), [*journal, *undos]


def accept_on(
    tmp_path: Path, root: Path, lives: list[W.Live], journal: list[dict]
) -> tuple[int, list[str]]:
    """`accept --step 1` against a fixture production, the run's OUTCOMES.jsonl under `W.RUNS`."""
    run_dir = tmp_path / "runs" / "wb-test"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "OUTCOMES.jsonl").write_text(
        "".join(json.dumps(o) + "\n" for o in OUTCOMES), encoding="utf-8"
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(W, "RUNS", tmp_path / "runs")
        return W.accept_step(1, read=lambda _sql: export_for(lives, journal), root=root)


class TestTheUndo:
    def _close(self, tmp_path: Path, lives: list[W.Live], journal: list[dict]) -> tuple:
        root = planned(tmp_path)
        code, found = W.close_reverted(1, read=lambda _sql: export_for(lives, journal), root=root)
        return code, found, root

    def test_an_undone_step_is_closed_and_its_sites_are_planned_again(self, tmp_path: Path) -> None:
        lives, journal = undone_state()
        code, found, root = self._close(tmp_path, lives, journal)
        assert (code, found) == (0, [])
        assert W.closed(1, root) and W.reverted(1, root) and not W.accepted(1, root)
        record = json.loads((root / "REVERTED" / "step-001.json").read_text(encoding="utf-8"))
        assert (record["reversed_cells"], record["unwritten_cells"]) == (4, 0)
        assert record["superseded_acceptance"] is None
        again = W.plan_step(
            "wb-test", 2, read=lambda _sql: export_for(LIVES), root=root, outcomes=OUTCOMES
        )
        assert again["outcomes"] == sorted([T.SKARA, T.NEWGRANGE])

    def test_an_accepted_step_is_undone_closed_and_planned_again(self, tmp_path: Path) -> None:
        """The undo of 5.6: a step accepted as written is
        rolled back; `close-reverted` records the undo beside the acceptance, the acceptance stays
        as history, and the next step plans the undone sites again - none is dropped."""
        root = planned(tmp_path)
        written, journal = written_state()
        assert accept_on(tmp_path, root, written, journal) == (0, [])
        lives, undone_journal = undone_state()
        code, found = W.close_reverted(
            1, read=lambda _sql: export_for(lives, undone_journal), root=root
        )
        assert (code, found) == (0, [])
        assert W.accepted(1, root) and W.reverted(1, root)
        acceptance = json.loads((root / "ACCEPTED" / "step-001.json").read_text(encoding="utf-8"))
        record = json.loads((root / "REVERTED" / "step-001.json").read_text(encoding="utf-8"))
        assert record["superseded_acceptance"] == acceptance
        assert (record["reversed_cells"], record["unwritten_cells"]) == (4, 0)
        again = W.plan_step(
            "wb-test", 2, read=lambda _sql: export_for(LIVES), root=root, outcomes=OUTCOMES
        )
        assert again["outcomes"] == sorted([T.SKARA, T.NEWGRANGE])

    def test_an_undone_step_is_never_accepted_afterwards(self, tmp_path: Path) -> None:
        lives, journal = undone_state()
        _code, _found, root = self._close(tmp_path, lives, journal)
        code, found = accept_on(tmp_path, root, lives, journal)
        assert code == 1 and not W.accepted(1, root)
        assert found[0] == "step 1 is closed as undone (REVERTED): it is never accepted"

    def test_a_step_never_applied_is_closed_the_same_way(self, tmp_path: Path) -> None:
        code, _found, root = self._close(tmp_path, list(LIVES), [])
        assert code == 0 and W.reverted(1, root)
        record = json.loads((root / "REVERTED" / "step-001.json").read_text(encoding="utf-8"))
        assert (record["reversed_cells"], record["unwritten_cells"]) == (0, 4)

    def test_a_step_never_applied_is_closed_although_another_lane_moved_its_cells(
        self, tmp_path: Path
    ) -> None:
        """Measured 2026-12-22 (s055): a text write moved `raw_data` of 9 sites between `plan` and
        `apply`; the rehearsal refused the step, and its closing must not wait for the old value."""
        lives = [
            dataclasses.replace(live, raw_data=json.dumps({"written": "by another lane"}))
            for live in LIVES
        ]
        code, found, root = self._close(tmp_path, lives, [])
        assert (code, found) == (0, []) and W.reverted(1, root)

    def test_a_planned_value_without_a_journal_row_is_refused(self, tmp_path: Path) -> None:
        lives, _journal = written_state()
        code, found, root = self._close(tmp_path, lives, [])
        assert code == 1 and not W.reverted(1, root)
        assert any("does not hold its value from before the step" in line for line in found)

    def test_a_write_still_standing_is_refused(self, tmp_path: Path) -> None:
        lives, journal = written_state()
        code, found, root = self._close(tmp_path, lives, journal)
        assert code == 1 and not W.accepted(1, root)
        assert any("does not hold its value from before the step" in line for line in found)
        assert any("1 write(s), 0 reversal(s)" in line for line in found)

    def test_a_reversal_that_is_not_the_inverse_is_refused(self, tmp_path: Path) -> None:
        lives, journal = undone_state()
        journal[-1] = {**journal[-1], "old_value": "Another card."}
        code, found, _root = self._close(tmp_path, lives, journal)
        assert code == 1 and any("not the write's inverse" in line for line in found)

    def test_a_step_is_closed_once(self, tmp_path: Path) -> None:
        lives, journal = undone_state()
        _code, _found, root = self._close(tmp_path, lives, journal)
        with pytest.raises(MP.PlanError, match="has its REVERTED record already"):
            W.close_reverted(1, read=lambda _sql: export_for(lives, journal), root=root)


# ------------------------------------------------------------------------------ the D50 clear
YONAGUNI = "01296632-a2a1-4610-a4a9-d0c3be77b788"
RICHAT = "84b456ff-0b44-4d75-92a4-5cbe22026b95"
BALTIC = "c8d2c13e-fd9a-466c-9fdc-fc26ee798ded"
D50_RUN = "d50-card-clear-2026-11-12"
D50_TEXT = "A rock formation off Yonaguni; Kimura reads it as a monument, geologists do not."
D50_CARD = "Still fiercely contested: natural geology or submerged ruins?"
D50_SITES = L.D50_DISPUTED_SITES


def d50_live(site_id: str, **over: Any) -> W.Live:
    """A D50 site as production holds it today: retired, a card no teaser run wrote."""
    base = W.Live(
        site_id=site_id,
        name=D50_SITES[site_id],
        description=D50_TEXT,
        scope_status="retired",
        raw_data=json.dumps({"description_citations": []}),
        has_card_row=True,
        card=D50_CARD,
    )
    return replace(base, **over)


def d50_lives(**per_site: dict[str, Any]) -> dict[str, W.Live]:
    """The six D50 sites; `per_site` changes one by its id."""
    return {site_id: d50_live(site_id, **per_site.get(site_id, {})) for site_id in D50_SITES}


def d50_outcome(site_id: str = YONAGUNI, **per_site: dict[str, Any]) -> dict[str, Any]:
    outcomes, _without_card = W.d50_clear_outcomes(d50_lives(**per_site))
    return next(o for o in outcomes if o["site_id"] == site_id)


class TestTheD50Clear:
    """Orchestrator decision O17 (2026-11-10): the cards of the six retired D50 sites are cleared
    the D47 way - an owner run of `cleared` outcomes, planned as a step - so the un-retire needs
    no new card. No other outcome of a retired site is planned."""

    def test_the_run_holds_one_cleared_outcome_per_card_in_the_shape_of_the_d47_run(self) -> None:
        teaser_raw = json.dumps({"_card_provenance": T.teaser(T.SKARA)}, ensure_ascii=False)
        lives = d50_lives(**{RICHAT: {"raw_data": teaser_raw}, BALTIC: {"card": None}})
        outcomes, without_card = W.d50_clear_outcomes(lives)
        assert without_card == [BALTIC]
        assert [o["site_id"] for o in outcomes] == sorted(set(D50_SITES) - {BALTIC})
        by_site = {o["site_id"]: o for o in outcomes}
        assert by_site[YONAGUNI] == {
            "attempts": 0,
            "card": None,
            "desc_sha256": T.sha(D50_TEXT),
            "findings": [{"card": D50_CARD, "reasons": [W.D50_CLEAR_FINDING]}],
            "name": "Yonaguni Monument",
            "provenance": None,
            "reason": "owner-o17-d50-disputed",
            "seeded_card_sha256": T.sha(D50_CARD),
            "seeded_run": None,
            "site_id": YONAGUNI,
            "status": W.CLEARED,
            "verification": None,
            "verifications": [],
            "writer": None,
        }
        assert by_site[RICHAT]["seeded_run"] == "wb-test", "the run of its teaser provenance"
        assert "O17" in W.D50_CLEAR_FINDING and "D50" in W.D50_CLEAR_FINDING

    def test_a_read_that_lost_a_d50_site_stops_the_run(self) -> None:
        lives = d50_lives()
        del lives[RICHAT]
        with pytest.raises(MP.PlanError, match=f"no curated row of the D50 site.s. {RICHAT}"):
            W.d50_clear_outcomes(lives)

    def test_a_retired_d50_site_is_planned_for_its_clear(self) -> None:
        prov, card = W.classify(d50_outcome(), d50_live(YONAGUNI), {}, D50_RUN)
        assert prov is None, "no teaser provenance and no Phase-5 key: nothing to remove"
        assert (card.old_value, card.new_value) == (D50_CARD, None)
        assert card.rule == "card-clear-owner-o17-d50-disputed"
        assert card.premise == f"||{T.sha(D50_TEXT)}"
        assert card.evidence == (
            {
                "source": f"lane WB run {D50_RUN}: owner-o17-d50-disputed",
                "url": f"output/remediation/teaser/runs/{D50_RUN}/OUTCOMES.jsonl",
                "quote": W.D50_CLEAR_FINDING,
            },
        )

    def test_its_teaser_provenance_goes_with_the_card(self) -> None:
        raw = json.dumps({"_card_provenance": T.teaser(T.SKARA), "k": 1}, ensure_ascii=False)
        per_site = {RICHAT: {"raw_data": raw}}
        cleared = d50_outcome(RICHAT, **per_site)
        prov, card = W.classify(cleared, d50_lives(**per_site)[RICHAT], {}, D50_RUN)
        assert json.loads(prov.new_value) == {"k": 1} and card.new_value is None

    def test_no_other_outcome_of_a_retired_site_is_planned(self) -> None:
        """The exception is the D50 reason on a D50 site: another clear of the same retired site,
        and an accepted card or a clear of any other retired site, stay listed `retired`."""
        other_reason = {**d50_outcome(), "reason": "recheck-contradicted"}
        assert W.classify(other_reason, d50_live(YONAGUNI), {}, D50_RUN).reason == W.SITE_RETIRED
        retired = live(scope_status="retired")
        assert W.classify(outcome(), retired, {}, "wb-test").reason == W.SITE_RETIRED
        plain = outcome(status=W.CLEARED)
        assert W.classify(plain, retired, {}, "wb-test").reason == W.SITE_RETIRED

    def test_the_d50_reason_clears_a_d50_site_s_named_card_and_nothing_else(self) -> None:
        cleared = d50_outcome()
        elsewhere = {**cleared, "site_id": T.SKARA, "name": "Skara Brae"}
        with pytest.raises(MP.PlanError, match="clears the card of a D50 site"):
            W.classify(elsewhere, live(scope_status="retired"), {}, D50_RUN)
        unnamed = {k: v for k, v in cleared.items() if k != "seeded_card_sha256"}
        with pytest.raises(MP.PlanError, match="names the card it"):
            W.classify(unnamed, d50_live(YONAGUNI), {}, D50_RUN)
        rewritten = d50_live(YONAGUNI, card="A card written since the run was built.")
        assert W.classify(cleared, rewritten, {}, D50_RUN).reason == W.CARD_CHANGED
        moved = d50_live(YONAGUNI, description="A dispute text lane E wrote since.")
        assert W.classify(cleared, moved, {}, D50_RUN).reason == W.STALE_DESCRIPTION

    def test_the_run_is_written_once_from_one_read_and_planned_as_a_step(
        self, tmp_path: Path
    ) -> None:
        lives = list(d50_lives().values())
        sent: list[str] = []

        def read(sql: str) -> str:
            sent.append(sql)
            return export_for(lives)

        runs = tmp_path / "runs"
        result = W.write_d50_clear(D50_RUN, read=read, runs=runs)
        assert result["cleared"] == dict(sorted(D50_SITES.items()))
        assert result["without_card"] == [] and result["dir"] == str(runs / D50_RUN)
        assert "REPEATABLE READ READ ONLY" in sent[0]
        assert all(f"'{site_id}'" in sent[0] for site_id in D50_SITES)
        assert (runs / D50_RUN / "EXPORT.jsonl").read_text(encoding="utf-8") == export_for(lives)
        outcomes = W.read_jsonl(runs / D50_RUN / "OUTCOMES.jsonl")
        assert outcomes == W.d50_clear_outcomes(d50_lives())[0]
        with pytest.raises(MP.PlanError, match="a run is written once"):
            W.write_d50_clear(D50_RUN, read=read, runs=runs)
        assert len(sent) == 1, "an existing run is refused before production is read"
        root = tmp_path / "mechanical_teaser"
        step = W.plan_step(D50_RUN, 1, read=read, root=root, outcomes=outcomes)
        assert step["skipped"] == {} and step["card"]["cells"] == 6 and step["prov"]["cells"] == 0
        rows = A.load_records(root / "s001" / W.CARD / "PLAN.jsonl")
        A.validate_records(rows, lane=CARD)
        assert {r.new_value for r in rows} == {None}
        undo = (root / "s001" / W.CARD / "ROLLBACK.sql").read_text(encoding="utf-8")
        assert "wb-teaser-card-s001-rollback" in undo

    def test_a_run_with_nothing_to_clear_or_another_name_is_not_written(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        bare = [replace(site, card=None) for site in d50_lives().values()]
        with pytest.raises(MP.PlanError, match="nothing to clear"):
            W.write_d50_clear(D50_RUN, read=lambda _sql: export_for(bare), runs=tmp_path)
        assert not (tmp_path / D50_RUN).exists()

        def never(_sql: str) -> str:
            raise AssertionError("a refused name must not read production")

        for name in ("owner-d50-2026-11-12", "d50-card-clear", "wb-shorts-wave-a5-2026-11-12"):
            with pytest.raises(MP.PlanError, match="is not a run name like"):
                W.write_d50_clear(name, read=never, runs=tmp_path)
        assert W.main(["d50-clear", "--run", "soon"]) == 1
        printed = capsys.readouterr()
        assert "REFUSED: 'soon' is not a run name like" in printed.err
        assert "WRITE_EXIT=1" in printed.out


# ------------------------------------------------------------------------------ no card file
class TestNoCardFile:
    """D25: the database is the one copy of a card text. `card_stats.card_description` is written by
    the card lane alone; no command renders `public/data/card_descriptions.json` after a sitting."""

    def test_there_is_no_card_file_command(self) -> None:
        assert not hasattr(W, "card_file")
        with pytest.raises(SystemExit):
            W.main(["card-file", "--steps", "1"])


class TestStale:
    def test_stale_and_moved_cards_are_counted(self) -> None:
        rows = [
            {"site_id": T.SKARA, "name": "Skara Brae", "stale": True, "card_moved": False},
            {"site_id": T.SACSAY, "name": "Sacsayhuamán", "stale": False, "card_moved": True},
        ]
        result = W.stale(read=lambda _sql: T.tagged({"site": rows}))
        assert (result["teasers"], result["stale"], result["card_moved"]) == (2, 1, 1)
