"""The rounds engine of the identity questions (`scripts/remediation/identity/rounds.py`).

A toy stage stands in for the real ones: its question is a line of text, its answer a small JSON
object. What is tested is the engine - the export, the brief, the shape check, the role check at the
import, the decisions, the re-asks and the calibration gate - never a model.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import httpx  # noqa: E402
import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from identity import rounds as R  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from tests.remediation.identity_b_fixtures import (  # noqa: E402
    DECIDED_AT,
    NOW,
    FakeClient,
    answer_all,
    resolver_of,
    store,
    write_calibration,
)

PAGE = "https://example.org/page"
#: An answer recorded before owner decision D153, one under it (Fable), one under D157 (Opus 5.5)
#: and one after D159 (Opus 5.6).
BEFORE_D153 = "2026-11-10T12:00:00+00:00"
UNDER_D153 = "2026-11-11T10:00:00+00:00"
UNDER_D157 = "2026-11-11T18:00:00+00:00"
AFTER_D159 = "2026-12-22T01:30:00+00:00"


def render(ctx: dict[str, Any], earlier: str | None) -> str:
    return f"Question about {ctx['name']}." + ("" if earlier is None else f" Earlier: {earlier}")


def parse(text: str, ctx: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise R.AnswerError(f"not JSON: {exc}") from exc
    if set(data) != {"site_id", "ok"} or data["site_id"] != ctx["site_id"]:
        raise R.AnswerError("the answer is not {site_id, ok} of this question")
    return data


def decide(parsed: dict[str, Any], ctx: dict[str, Any], env: R.Env) -> R.Outcome:
    if parsed["ok"]:
        return R.Outcome(R.DECIDED, "", {"ok": True})
    return R.Outcome(R.HELD, "ok: the answer says no", {"ok": False})


SPEC = R.StageSpec(
    lane="toy",
    stage="toy-web",
    role="web_verifier",
    render=render,
    parse=parse,
    decide=decide,
    cited=lambda p, c: set(),
    titles=lambda p, c: set(),
    per_batch=1,
    guidance="Be careful.",
)
A_ID, B_ID = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"


def questions() -> list[R.Question]:
    return [
        R.Question(A_ID, {"site_id": A_ID, "name": "Alpha"}),
        R.Question(B_ID, {"site_id": B_ID, "name": "Beta"}),
    ]


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "toy" / "toy-web"


def run_import(out: Path, name: str = "r1") -> dict[str, Any]:
    return R.import_round(
        out, SPEC, name, decided_at=DECIDED_AT, http=FakeClient, resolver=resolver_of({}),
        now=lambda: NOW, pace=0,
    )  # fmt: skip


class TestTheExport:
    def test_a_round_is_exported_with_its_contexts_and_recorded(
        self, out: Path, tmp_path: Path
    ) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        assert record.name == "r1" and sorted(record.batches) == ["r1-b01", "r1-b02"]
        assert R.find_round(out, "r1") == record
        contexts = R.load_contexts(out)
        assert contexts[A_ID]["name"] == "Alpha" and set(contexts) == {A_ID, B_ID}
        prompt = (tmp_path / "h1" / "r1-b01" / "toy-web" / f"{A_ID}.prompt.txt").read_text("utf-8")
        assert prompt == "Question about Alpha."

    def test_a_used_directory_and_a_site_asked_twice_are_refused(
        self, out: Path, tmp_path: Path
    ) -> None:
        used = tmp_path / "used"
        used.mkdir()
        (used / "x").write_text("x", encoding="utf-8")
        with pytest.raises(R.RoundError, match="not empty"):
            R.export_round(out, SPEC, used, questions())
        with pytest.raises(R.RoundError, match="asked twice"):
            R.export_round(out, SPEC, tmp_path / "h", [questions()[0], questions()[0]])
        with pytest.raises(R.RoundError, match="nothing to export"):
            R.export_round(out, SPEC, tmp_path / "h", [])

    def test_batches_are_in_site_order_and_bounded(self) -> None:
        assert R.batches(["c", "a", "b"], "r1", 2) == {"r1-b01": ["a", "b"], "r1-b02": ["c"]}
        with pytest.raises(R.RoundError):
            R.batches(["a"], "r1", 0)

    def test_a_round_file_is_written_once(self, out: Path, tmp_path: Path) -> None:
        R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        with pytest.raises(R.RoundError, match="written once"):
            R._write_once(out / R.CONTEXTS_DIR / "r1.jsonl", "x")


class TestTheBriefAndTheShapeCheck:
    @pytest.mark.usefixtures("registry_until_d153")
    def test_the_brief_names_the_role_its_model_and_the_exact_commands(
        self, out: Path, tmp_path: Path
    ) -> None:
        R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        text = R.brief(out, SPEC, "r1", "r1-b01")
        assert "running as the role web_verifier" in text
        assert "--role web_verifier --model claude-sonnet-5-5" in text
        assert (
            f"--lane toy check-answer --stage toy-web --stage-dir {out.resolve().as_posix()} "
            "--round r1 --batch-id r1-b01"
        ) in text
        assert "Be careful." in text
        assert "read the site's Wikipedia text from that cache first" in text
        # the web_verifier role never takes the cached article for confirmation and has no cap
        assert "An HTTP 403 or 429 is a throttle and NEVER a finding" in text
        assert "NEVER independent confirmation" in text and "no cap on requests" in text
        assert "a few requests" not in text
        with pytest.raises(R.RoundError, match="no batch"):
            R.brief(out, SPEC, "r1", "r9-b01")

    def test_check_answer_returns_the_shape_problem_or_none(
        self, out: Path, tmp_path: Path
    ) -> None:
        R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        ok = json.dumps({"site_id": A_ID, "ok": True})
        assert R.check_answer(out, SPEC, "r1", "r1-b01", A_ID, ok) is None
        assert "not JSON" in str(R.check_answer(out, SPEC, "r1", "r1-b01", A_ID, "nope"))
        with pytest.raises(R.RoundError, match="no question"):
            R.check_answer(out, SPEC, "r1", "r1-b02", A_ID, ok)


class TestTheImport:
    @pytest.mark.usefixtures("registry_until_d153")
    def test_decided_and_held_answers_are_merged_by_site(self, out: Path, tmp_path: Path) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        answer_all(
            tmp_path / "h1",
            record,
            SPEC,
            {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": False}},
        )
        summary = run_import(out)
        assert (summary["decided"], summary["held"]) == (1, 1)
        decisions = R.decisions_by_site(out)
        assert decisions[A_ID]["status"] == R.DECIDED and decisions[A_ID]["round"] == "r1"
        assert decisions[A_ID]["answered_by"] == "web_verifier:r1-b01"
        assert decisions[A_ID]["model"] == OH.SONNET_MODEL
        assert decisions[B_ID]["reason"] == "ok: the answer says no"
        assert R.held_sites(out) == {B_ID: "ok: the answer says no"}
        with pytest.raises(R.RoundError, match="imported already"):
            run_import(out)

    def test_a_shape_problem_holds_the_site_and_is_asked_again(
        self, out: Path, tmp_path: Path
    ) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        answer_all(
            tmp_path / "h1", record, SPEC, {A_ID: {"site_id": A_ID, "ok": True}, B_ID: "not json"}
        )
        run_import(out)
        assert R.decisions_by_site(out)[B_ID]["reason"].startswith("shape: not JSON")
        held = R.reask_sites(out)
        again = R.export_round(
            out, SPEC, tmp_path / "h2", [questions()[1]], earlier=held, now=lambda: NOW
        )
        assert again.name == "r2" and again.sites == [B_ID]
        prompt = next((tmp_path / "h2").glob("*/toy-web/*.prompt.txt")).read_text("utf-8")
        assert prompt.endswith(
            "Earlier: shape: not JSON: Expecting value: line 1 column 1 (char 0)"
        )
        answer_all(tmp_path / "h2", again, SPEC, {B_ID: {"site_id": B_ID, "ok": True}})
        run_import(out, "r2")
        merged = R.decisions_by_site(out)
        assert merged[A_ID]["round"] == "r1" and merged[B_ID]["round"] == "r2"
        assert merged[B_ID]["status"] == R.DECIDED

    def test_an_unanswered_round_does_not_validate(self, out: Path, tmp_path: Path) -> None:
        R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        with pytest.raises(R.RoundError, match="does not validate"):
            run_import(out)

    def test_only_the_newest_round_is_imported_and_a_re_ask_waits_for_the_import(
        self, out: Path, tmp_path: Path
    ) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        with pytest.raises(R.RoundError, match="exported but not imported"):
            R.reask_sites(out)
        answer_all(
            tmp_path / "h1",
            record,
            SPEC,
            {A_ID: {"site_id": A_ID, "ok": False}, B_ID: {"site_id": B_ID, "ok": False}},
        )
        run_import(out)
        for number in (2, 3):
            held = R.reask_sites(out)
            again = R.export_round(
                out, SPEC, tmp_path / f"h{number}", questions(), earlier=held, now=lambda: NOW
            )
            answer_all(
                tmp_path / f"h{number}",
                again,
                SPEC,
                {A_ID: {"site_id": A_ID, "ok": False}, B_ID: {"site_id": B_ID, "ok": False}},
            )
            run_import(out, f"r{number}")
        with pytest.raises(R.RoundError, match="2 re-ask rounds are out"):
            R.reask_sites(out)
        with pytest.raises(R.RoundError, match="not the newest"):
            run_import(out, "r1")

    def test_a_follow_on_round_asks_the_sites_never_asked_after_the_first_is_imported(
        self, out: Path, tmp_path: Path
    ) -> None:
        a, b = questions()
        yes = {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": True}}
        first = R.export_round(out, SPEC, tmp_path / "h1", [a], now=lambda: NOW)
        with pytest.raises(R.RoundError, match="not imported"):
            R.export_round(out, SPEC, tmp_path / "h2", [b], now=lambda: NOW)
        answer_all(tmp_path / "h1", first, SPEC, yes)
        run_import(out)
        with pytest.raises(R.RoundError, match="only sites never asked: 1 were"):
            R.export_round(out, SPEC, tmp_path / "h2", [a, b], now=lambda: NOW)
        second = R.export_round(out, SPEC, tmp_path / "h2", [b], now=lambda: NOW)
        assert second.name == "r2" and second.earlier == {} and second.sites == [B_ID]
        answer_all(tmp_path / "h2", second, SPEC, yes)
        run_import(out, "r2")
        assert {d["site_id"] for d in R.load_decisions(out)} == {A_ID, B_ID}

    def test_a_follow_on_round_does_not_use_up_a_held_site_s_two_re_asks(
        self, out: Path, tmp_path: Path
    ) -> None:
        a, b = questions()
        no = {A_ID: {"site_id": A_ID, "ok": False}, B_ID: {"site_id": B_ID, "ok": False}}
        first = R.export_round(out, SPEC, tmp_path / "h1", [a], now=lambda: NOW)
        answer_all(tmp_path / "h1", first, SPEC, no)
        run_import(out)
        follow = R.export_round(out, SPEC, tmp_path / "h2", [b], now=lambda: NOW)
        answer_all(tmp_path / "h2", follow, SPEC, no)
        run_import(out, "r2")
        for number in (3, 4):
            held = R.reask_sites(out)
            assert set(held) == {A_ID, B_ID}
            again = R.export_round(
                out, SPEC, tmp_path / f"h{number}", questions(), earlier=held, now=lambda: NOW
            )
            answer_all(tmp_path / f"h{number}", again, SPEC, no)
            run_import(out, f"r{number}")
        with pytest.raises(R.RoundError, match="2 re-ask rounds are out"):
            R.reask_sites(out)

    def test_a_re_ask_asks_exactly_the_held_sites(self, out: Path, tmp_path: Path) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        answer_all(
            tmp_path / "h1",
            record,
            SPEC,
            {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": False}},
        )
        run_import(out)
        with pytest.raises(R.RoundError, match="exactly the held sites"):
            R.export_round(out, SPEC, tmp_path / "h2", questions(), earlier={B_ID: "x", A_ID: "y"})
        with pytest.raises(R.RoundError, match="round 1 re-asks nothing"):
            R.export_round(
                tmp_path / "other", SPEC, tmp_path / "h3", questions(), earlier={A_ID: "x"}
            )

    def test_a_moved_round_asks_a_decided_site_again_on_the_context_it_is_given_now(
        self, out: Path, tmp_path: Path
    ) -> None:
        """The plan found the entry of a decided site changed: the site is asked again in a round
        of its own, its prompt the plain question on the new context, and the decision and the
        stored context are that round's from its import on."""
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        yes = {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": True}}
        answer_all(tmp_path / "h1", record, SPEC, yes)
        run_import(out)
        renamed = R.Question(A_ID, {"site_id": A_ID, "name": "Alpha the Great"})
        again = R.export_round(
            out, SPEC, tmp_path / "h2", [renamed], moved={A_ID: "wave w1"}, now=lambda: NOW
        )
        assert (again.name, again.sites, again.moved, again.earlier) == (
            "r2",
            [A_ID],
            {A_ID: "wave w1"},
            {},
        )
        assert R.find_round(out, "r2") == again and R.find_round(out, "r1").moved == {}
        prompt = (tmp_path / "h2" / "r2-b01" / "toy-web" / f"{A_ID}.prompt.txt").read_text("utf-8")
        assert prompt == "Question about Alpha the Great."
        assert R.asked_again(out) == set(), "exported only: the round has decided nothing yet"
        # ... and the decision that stands judged the entry of its own round, not the new one
        assert R.load_contexts(out)[A_ID]["name"] == "Alpha the Great"
        judged = R.judged_contexts(out)
        assert sorted(judged) == [A_ID, B_ID]
        assert judged[A_ID] == questions()[0].context != renamed.context
        answer_all(tmp_path / "h2", again, SPEC, {A_ID: {"site_id": A_ID, "ok": False}})
        summary = run_import(out, "r2")
        assert (summary["held"], summary["sites_decided_overall"]) == (1, 1)
        assert R.asked_again(out) == {(A_ID, "wave w1")}
        assert R.load_contexts(out)[A_ID]["name"] == "Alpha the Great"
        assert R.judged_contexts(out)[A_ID] == renamed.context
        # the new answer is held: the re-ask asks it on the moved round's context, and the moved
        # round used up neither of the two re-asks
        for number in (3, 4):
            held = R.reask_sites(out)
            assert set(held) == {A_ID}
            reask = R.export_round(
                out,
                SPEC,
                tmp_path / f"h{number}",
                [R.Question(A_ID, R.load_contexts(out)[A_ID])],
                earlier=held,
                now=lambda: NOW,
            )
            answer_all(tmp_path / f"h{number}", reask, SPEC, {A_ID: {"site_id": A_ID, "ok": False}})
            run_import(out, f"r{number}")
        with pytest.raises(R.RoundError, match="2 re-ask rounds are out"):
            R.reask_sites(out)

    def test_a_moved_round_asks_exactly_the_decided_sites_it_names(
        self, out: Path, tmp_path: Path
    ) -> None:
        a, b = questions()
        with pytest.raises(R.RoundError, match="a later round of its own"):
            R.export_round(out, SPEC, tmp_path / "h0", [a], moved={A_ID: "w"})
        record = R.export_round(out, SPEC, tmp_path / "h1", [a, b], now=lambda: NOW)
        with pytest.raises(R.RoundError, match="not imported"):
            R.export_round(out, SPEC, tmp_path / "h2", [a], moved={A_ID: "w"})
        answer_all(
            tmp_path / "h1",
            record,
            SPEC,
            {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": False}},
        )
        run_import(out)
        with pytest.raises(R.RoundError, match="a later round of its own"):
            R.export_round(
                out, SPEC, tmp_path / "h2", [a], moved={A_ID: "w"}, earlier={A_ID: "held"}
            )
        with pytest.raises(R.RoundError, match="exactly the decided sites"):
            R.export_round(out, SPEC, tmp_path / "h2", [a, b], moved={A_ID: "w"})
        with pytest.raises(R.RoundError, match="exactly the decided sites"):
            R.export_round(out, SPEC, tmp_path / "h2", [b], moved={B_ID: "w"})
        never = R.Question("cccccccc-0000-4000-8000-000000000003", {"site_id": "c", "name": "C"})
        with pytest.raises(R.RoundError, match="exactly the decided sites"):
            R.export_round(out, SPEC, tmp_path / "h2", [never], moved={never.site_id: "w"})
        assert not (tmp_path / "h2").exists() or not any((tmp_path / "h2").iterdir())


class TestTheRoleCheck:
    """An answer is the stage's role's or it is not imported; nothing is written for a round whose
    answers are not (the model census of 2026-10-01 found 8,471 answers stamped Opus that Sonnet
    had written)."""

    def record_with(self, out: Path, tmp_path: Path, answered_by: str, model: str) -> R.Round:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        for batch_id, sids in record.batches.items():
            for sid in sids:
                OH.write_answer(
                    tmp_path / "h1",
                    batch_id=batch_id,
                    stage=SPEC.stage,
                    label=sid,
                    text=json.dumps({"site_id": sid, "ok": True}),
                    answered_by=answered_by
                    if answered_by != "role"
                    else f"web_verifier:{batch_id}",
                    model=model,
                    now=lambda: NOW,
                )
        return record

    def test_an_answer_under_no_role_is_refused(self, out: Path, tmp_path: Path) -> None:
        self.record_with(out, tmp_path, "agent-1", OH.SONNET_MODEL)
        with pytest.raises(R.RoundError, match="recorded under no role"):
            run_import(out)
        assert not (out / R.ANSWERS_DIR).exists() and not (out / R.DECISIONS_FILE).exists()

    def test_an_answer_under_another_role_is_refused(self, out: Path, tmp_path: Path) -> None:
        self.record_with(out, tmp_path, "adversarial:r1", OH.OPUS_MODEL)
        with pytest.raises(R.RoundError, match="recorded under adversarial"):
            run_import(out)

    @pytest.mark.usefixtures("registry_until_d153")
    @pytest.mark.parametrize("stamp", [OH.OPUS_MODEL, OH.HAIKU_MODEL, OH.MINIMAX_MODEL])
    def test_an_answer_stamped_by_another_model_than_the_role_s_is_refused(
        self, out: Path, tmp_path: Path, stamp: str
    ) -> None:
        self.record_with(out, tmp_path, "role", stamp)
        with pytest.raises(R.RoundError, match="registered to claude-sonnet-5-5"):
            run_import(out)
        assert not (out / R.DECISIONS_FILE).exists()


class TestTheCalibrationGate:
    STAGE = "toy-web"

    def calibrate(self, root: Path, calibration_id: str, role: str, **verdict: Any) -> None:
        write_calibration(root, calibration_id, role, self.STAGE, **verdict)

    def reseal(self, root: Path, calibration_id: str, **over: Any) -> None:
        seals = root / R.THRESHOLDS_FILE
        known = json.loads(seals.read_text("utf-8"))
        known[calibration_id].update(over)
        seals.write_text(json.dumps(known), encoding="utf-8")

    def gate(self, root: Path, calibration_id: str, role: str = "web_verifier") -> dict[str, Any]:
        return R.require_calibration(root, calibration_id, role, self.STAGE)

    @pytest.mark.usefixtures("registry_until_d153")
    def test_a_passed_sealed_verdict_of_the_role_opens_the_gate(self, tmp_path: Path) -> None:
        self.calibrate(tmp_path, "c1", "web_verifier")
        assert self.gate(tmp_path, "c1")["passed"] is True

    @pytest.mark.usefixtures("registry_until_d153")
    def test_no_verdict_a_failed_verdict_and_another_role_close_it(self, tmp_path: Path) -> None:
        with pytest.raises(R.RoundError, match="has no verdict"):
            self.gate(tmp_path, "c1")
        self.calibrate(tmp_path, "c1", "web_verifier", passed=False, tier_move={"to": "x"})
        with pytest.raises(R.RoundError, match="did not pass"):
            self.gate(tmp_path, "c1")
        self.calibrate(tmp_path, "c2", "web_verifier")
        with pytest.raises(R.RoundError, match="measured role web_verifier, not adversarial"):
            self.gate(tmp_path, "c2", "adversarial")

    @pytest.mark.usefixtures("registry_until_d153")
    def test_a_verdict_of_another_model_or_under_another_registry_entry_is_stale(
        self, tmp_path: Path
    ) -> None:
        self.calibrate(tmp_path, "c3", "web_verifier", model="claude-haiku-5-5")
        with pytest.raises(R.RoundError, match="calibrate again"):
            self.gate(tmp_path, "c3")
        self.calibrate(tmp_path, "c4", "web_verifier")
        self.reseal(tmp_path, "c4", role_sha256="0" * 64)
        with pytest.raises(R.RoundError, match="sealed under another registry entry"):
            self.gate(tmp_path, "c4")
        self.calibrate(tmp_path, "c5", "web_verifier")
        (tmp_path / R.THRESHOLDS_FILE).write_text("{}", encoding="utf-8")
        with pytest.raises(R.RoundError, match="sealed under another registry entry"):
            self.gate(tmp_path, "c5")

    @pytest.mark.usefixtures("registry_until_d153")
    def test_a_calibration_of_another_lane_s_pool_does_not_open_the_gate(
        self, tmp_path: Path
    ) -> None:
        write_calibration(tmp_path, "other", "web_verifier", "scope-window-web")
        with pytest.raises(R.RoundError, match="not on the lane's own toy-web"):
            self.gate(tmp_path, "other")

    @pytest.mark.usefixtures("registry_until_d153")
    @pytest.mark.parametrize(
        ("seal_over", "verdict_over", "match"),
        [
            ({"write_verdicts": ["RETARGET"]}, {}, "bar of 0 false writes"),
            ({"write_verdicts": []}, {}, "bar of 0 false writes"),
            ({"max_false_writes": 1}, {}, "bar of 0 false writes"),
            ({}, {"false_writes": 2}, "counted 2 false write"),
            ({}, {"false_writes": None}, "counted None false write"),
        ],
    )
    def test_a_calibration_without_the_bar_of_no_false_write_does_not_open_the_gate(
        self, tmp_path: Path, seal_over: dict[str, Any], verdict_over: dict[str, Any], match: str
    ) -> None:
        self.calibrate(tmp_path, "w", "web_verifier", **verdict_over)
        self.reseal(tmp_path, "w", **seal_over)
        with pytest.raises(R.RoundError, match=match):
            self.gate(tmp_path, "w")

    @pytest.mark.parametrize(
        ("models", "at"),
        [
            ((OH.FABLE_MODEL, OH.OPUS_MODEL), (UNDER_D153, UNDER_D157)),
            ((OH.OPUS_MODEL, OH.OPUS_5_6_MODEL), (UNDER_D157, AFTER_D159)),
        ],
        ids=["fable-then-opus-5.5", "opus-5.5-then-opus-5.6"],
    )
    def test_a_role_that_stands_by_the_owners_decision_imports_without_a_calibration(
        self, out: Path, tmp_path: Path, models: tuple[str, str], at: tuple[str, str]
    ) -> None:
        """D153/D154, D157 and D159: the web verifier stands by the owner's decision - there is no
        calibration id to name and no verdict time an answer could precede. An open round holds the
        answers given under one decision and those that finish it under the next: both are the
        role's, and each decision keeps the stamp of the answer it rests on."""
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        stamps = dict(zip(sorted(record.batches), models, strict=True))
        times = dict(zip(sorted(record.batches), at, strict=True))
        for batch_id, [site] in record.batches.items():
            OH.write_answer(
                tmp_path / "h1", batch_id=batch_id, stage=SPEC.stage, label=site,
                text=json.dumps({"site_id": site, "ok": True}),
                answered_by=RO.answered_by(SPEC.role, batch_id), model=stamps[batch_id],
                now=lambda batch_id=batch_id: times[batch_id],
            )  # fmt: skip
        verdict = R.require_calibration(tmp_path / "no-calibration", None, SPEC.role, "toy-web")
        assert verdict["standing"] == RO.owner_standing_text("D159")
        assert verdict["owner_decision"] == "D159"
        assert (verdict["calibration_id"], verdict["agreement"], verdict["decided_at"]) == (
            None,
            None,
            None,
        )
        summary = R.import_round(
            out, SPEC, "r1", decided_at=verdict["decided_at"], http=FakeClient,
            resolver=resolver_of({}), now=lambda: NOW, pace=0,
        )  # fmt: skip
        assert (summary["decided"], summary["held"]) == (2, 0)
        decisions = R.decisions_by_site(out)
        assert {decisions[A_ID]["model"], decisions[B_ID]["model"]} == set(stamps.values())

    def test_an_answer_from_before_the_owners_standing_is_not_imported(
        self, out: Path, tmp_path: Path
    ) -> None:
        """Rule 2 at the gate: the owner's standing covers what was answered since D153 put the role
        on Fable. A Sonnet answer of the web verifier from before was written on a model that stood
        by a calibration this gate did not ask: the import stops, nothing is decided."""
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        stamps = dict(zip(sorted(record.batches), (OH.SONNET_MODEL, OH.OPUS_MODEL), strict=True))
        times = dict(zip(sorted(record.batches), (BEFORE_D153, UNDER_D157), strict=True))
        for batch_id, [site] in record.batches.items():
            OH.write_answer(
                tmp_path / "h1", batch_id=batch_id, stage=SPEC.stage, label=site,
                text=json.dumps({"site_id": site, "ok": True}),
                answered_by=RO.answered_by(SPEC.role, batch_id), model=stamps[batch_id],
                now=lambda batch_id=batch_id: times[batch_id],
            )  # fmt: skip
        verdict = R.require_calibration(tmp_path / "no-calibration", None, SPEC.role, "toy-web")
        with pytest.raises(R.RoundError, match="before role web_verifier stood by the owner's"):
            R.import_round(
                out, SPEC, "r1", decided_at=verdict["decided_at"], http=FakeClient,
                resolver=resolver_of({}), now=lambda: NOW, pace=0,
            )  # fmt: skip
        assert R.decisions_by_site(out) == {}

    def test_an_answer_given_before_the_calibration_was_decided_is_not_imported(
        self, out: Path, tmp_path: Path
    ) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        yes = {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": True}}
        answer_all(tmp_path / "h1", record, SPEC, yes)
        with pytest.raises(R.RoundError, match="2 answer.s. were given before the calibration"):
            R.import_round(
                out, SPEC, "r1", decided_at="2026-12-22T02:00:01+00:00", http=FakeClient,
                resolver=resolver_of({}), now=lambda: NOW, pace=0,
            )  # fmt: skip
        assert not (out / R.DECISIONS_FILE).exists()
        # decided at the very second the answers were given: not before
        R.import_round(
            out, SPEC, "r1", decided_at=NOW, http=FakeClient, resolver=resolver_of({}),
            now=lambda: NOW, pace=0,
        )  # fmt: skip
        assert (out / R.DECISIONS_FILE).exists()


class TestTheEdges:
    def test_a_re_ask_before_any_round_is_refused(self, out: Path) -> None:
        with pytest.raises(R.RoundError, match="no round is exported yet"):
            R.reask_sites(out)

    def test_a_round_whose_stored_contexts_are_gone_cannot_be_checked(
        self, out: Path, tmp_path: Path
    ) -> None:
        R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        (out / R.CONTEXTS_DIR / "r1.jsonl").unlink()
        ok = json.dumps({"site_id": A_ID, "ok": True})
        with pytest.raises(R.RoundError, match="contexts were never stored"):
            R.check_answer(out, SPEC, "r1", "r1-b01", A_ID, ok)

    def test_a_fourth_round_is_never_exported(self, out: Path, tmp_path: Path) -> None:
        record = R.export_round(out, SPEC, tmp_path / "h1", questions(), now=lambda: NOW)
        no = {A_ID: {"site_id": A_ID, "ok": False}, B_ID: {"site_id": B_ID, "ok": False}}
        answer_all(tmp_path / "h1", record, SPEC, no)
        run_import(out)
        for number in (2, 3):
            again = R.export_round(
                out,
                SPEC,
                tmp_path / f"h{number}",
                questions(),
                earlier=R.held_sites(out),
                now=lambda: NOW,
            )
            answer_all(tmp_path / f"h{number}", again, SPEC, no)
            run_import(out, f"r{number}")
        with pytest.raises(R.RoundError, match="2 re-ask rounds are out"):
            R.export_round(out, SPEC, tmp_path / "h4", questions(), earlier=R.held_sites(out))

    def test_a_title_the_resolver_does_not_answer_stops_the_import(
        self, out: Path, tmp_path: Path
    ) -> None:
        import dataclasses

        titled = dataclasses.replace(SPEC, titles=lambda p, c: {"Some Title"})
        record = R.export_round(out, titled, tmp_path / "h1", questions(), now=lambda: NOW)
        answer_all(
            tmp_path / "h1", record, titled,
            {A_ID: {"site_id": A_ID, "ok": True}, B_ID: {"site_id": B_ID, "ok": True}},
        )  # fmt: skip
        with pytest.raises(R.RoundError, match="1 title.s. came back unresolved"):
            R.import_round(
                out,
                titled,
                "r1",
                decided_at=DECIDED_AT,
                http=FakeClient,
                resolver=lambda wanted, client: {},
                now=lambda: NOW,
                pace=0,
            )
        assert not (out / R.DECISIONS_FILE).exists()


class TestTheAgreement:
    def decide_all(self, out: Path, tmp_path: Path, tag: str, verdicts: dict[str, bool]) -> None:
        record = R.export_round(
            out,
            SPEC,
            tmp_path / f"h-{tag}",
            [q for q in questions() if q.site_id in verdicts],
            now=lambda: NOW,
        )
        answer_all(
            tmp_path / f"h-{tag}",
            record,
            SPEC,
            {sid: {"site_id": sid, "ok": ok} for sid, ok in verdicts.items()},
        )
        run_import(out)

    def test_two_imports_of_the_same_questions_are_compared_by_site(self, tmp_path: Path) -> None:
        first, second = tmp_path / "a", tmp_path / "b"
        self.decide_all(first, tmp_path, "a", {A_ID: True, B_ID: True})
        self.decide_all(second, tmp_path, "b", {A_ID: True})
        got = R.agreement(first, second)
        # the toy decision records no verdict: both sides read None, so they agree
        assert got == {
            "shared": 1,
            "agree": 1,
            "disagree": [],
            "only_first": [B_ID],
            "only_second": [],
        }

    def test_a_different_verdict_is_listed(self, tmp_path: Path) -> None:
        first, second = tmp_path / "a", tmp_path / "b"
        for out, verdict in ((first, "KEEP"), (second, "RETARGET")):
            out.mkdir()
            R.write_jsonl(
                out / R.DECISIONS_FILE,
                [{"site_id": A_ID, "status": R.DECIDED, "data": {"verdict": verdict}}],
            )
        got = R.agreement(first, second)
        assert got["shared"] == 1 and got["agree"] == 0
        assert got["disagree"] == [{"site_id": A_ID, "first": "KEEP", "second": "RETARGET"}]


# ------------------------------------------------------------------------------ a refused page
class TestARefusedPage:
    #: After every owner move of the role table, so the answers stand on its model of today.
    AT = "2026-12-22T02:00:00+00:00"

    def test_a_throttled_page_is_fetched_again_and_the_page_s_own_answer_is_kept(
        self, out: Path, tmp_path: Path
    ) -> None:
        """The first wave's second open point: a 403 kept from the first import held its site
        through both re-asks, though the page answered later."""
        urls = {f"https://example.org/{n}": s for n, s in
                (("ok", 200), ("gone", 404), ("throttled", 429), ("denied", 403), ("down", 503))}  # fmt: skip
        for url, status in urls.items():
            store(out / R.PAGES_DIR, url, b"old", status=status)
        broken = "https://example.org/broken"
        Q.store_page(out / R.PAGES_DIR, broken, status=None, final_url="", content_type="",
                     body=b"", error="ConnectError", fetched_at=NOW)  # fmt: skip
        fetched: list[str] = []

        def serve(request: httpx.Request) -> httpx.Response:
            fetched.append(str(request.url))
            return httpx.Response(200, text="new")

        spec = dataclasses.replace(SPEC, cited=lambda p, c: {*urls, broken})
        record = R.export_round(out, spec, tmp_path / "h", questions()[:1], now=lambda: self.AT)
        answer_all(tmp_path / "h", record, spec, {A_ID: {"site_id": A_ID, "ok": True}}, now=self.AT)
        got = R.import_round(
            out, spec, "r1", decided_at=None, http=lambda: httpx.Client(transport=httpx.MockTransport(serve)),
            resolver=resolver_of({}), now=lambda: self.AT, pace=0,
        )  # fmt: skip
        again = sorted([broken, *(u for u, s in urls.items() if s in (403, 429, 503))])
        assert sorted(fetched) == again
        assert (got["pages"]["asked again"], got["pages"]["fetched"], got["pages"]["cached"]) == (
            4,
            4,
            2,
        )
        kept = {r["url"]: r["status"] for r in Q.page_index([*urls, broken], out / R.PAGES_DIR)}
        assert kept == {**dict.fromkeys(again, 200), "https://example.org/ok": 200,
                        "https://example.org/gone": 404}  # fmt: skip

    def test_a_page_never_fetched_is_no_refused_page(self, tmp_path: Path) -> None:
        assert R.drop_refused_pages([PAGE], tmp_path) == 0


def test_the_recorded_answer_of_a_decision_is_found_in_its_round(out: Path, tmp_path: Path) -> None:
    record = R.export_round(out, SPEC, tmp_path / "h", questions(), now=lambda: NOW)
    decision = {"site_id": B_ID, "round": "r1"}
    with pytest.raises(R.RoundError, match="is gone"):
        R.answer_file(out, SPEC, decision)
    answer_all(tmp_path / "h", record, SPEC, {s: {"site_id": s, "ok": True} for s in (A_ID, B_ID)})
    path = R.answer_file(out, SPEC, decision)
    assert json.loads(json.loads(path.read_text("utf-8"))["text"])["site_id"] == B_ID
