"""Lane WB's contract repair-v1 (`scripts/remediation/teaser/repair.py`): what a repaired card may rest
on, what its three answers must look like, and which card reaches the write."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import opus_handoff as OH  # noqa: E402
from identity import common  # noqa: E402
from teaser import repair as RP  # noqa: E402

from pipeline.utils import card_provenance as CP  # noqa: E402

SITE_ID = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
MODEL = "claude-opus-5-6"
TEXT = (
    "Two banks and a ditch ring the hill above the river. "
    "Excavation in 1934 found 12 clay ovens inside the western bank. "
    "It is the oldest fort in the county."
)
CARD = (
    "Two banks and a ditch ring the hill above the river. In 1934 diggers found 12 clay ovens inside "
    "the western bank of this fort."
)


def fit(_name: str, _card: str) -> Any:
    return SimpleNamespace(missing=(), drawn="x", drawn_px=10)


def row(**over: Any) -> dict[str, Any]:
    return {
        "site_id": SITE_ID,
        "name": "Caer Test",
        "country": "United Kingdom",
        "site_type": "Fort",
        "band": "1000 - 500 BC",
        "description": TEXT,
        "card": "Two banks and a ditch ring the hill, the oldest fort in the county.",
        "card_provenance": None,
        "description_check": None,
        "source_url": "",
        **over,
    }


def review(**over: Any) -> dict[str, Any]:
    return {
        "site_id": SITE_ID,
        "card": row()["card"],
        "description_sha256": RP.P.sha(TEXT),
        "at": "2026-12-21T20:00:00+00:00",
        "aspects": {
            "card": {
                "status": "wrong",
                "claims": [
                    {"claim": "Two banks and a ditch ring the hill", "status": "ok"},
                    {
                        "claim": "the oldest fort in the county",
                        "status": "wrong",
                        "detail": "The register names an older one.",
                        "quote": "an older fort stands at Pen Test",
                    },
                ],
            },
            "description": {
                "status": "wrong",
                "sentences": [
                    {"n": 1, "status": "ok"},
                    {"n": 2, "status": "ok"},
                    {
                        "n": 3,
                        "status": "wrong",
                        "text": "It is the oldest fort in the county.",
                        "detail": "no",
                    },
                ],
            },
        },
        **over,
    }


def site(**over: Any) -> dict[str, Any]:
    return {
        "site_id": SITE_ID,
        "name": "Caer Test",
        "country": "United Kingdom",
        "site_type": "Fort",
        "band": "1000 - 500 BC",
        "description": TEXT,
        "card": row()["card"],
        "card_run": None,
        "claims": [{**claim, "quote": None} for claim in review()["aspects"]["card"]["claims"]],
        "sentences": [
            {"id": "S1", "text": "Two banks and a ditch ring the hill above the river."},
            {
                "id": "S2",
                "text": "Excavation in 1934 found 12 clay ovens inside the western bank.",
            },
        ],
        "web": [
            {"id": "W1", "url": "https://example.org/fort", "quote": "The fort was dug in 1934."}
        ],
        **over,
    }


def answer(**over: Any) -> dict[str, Any]:
    first, second = CARD.split(". ", 1)
    return {
        "site_id": SITE_ID,
        "card": CARD,
        "claims": [
            {"claim": first, "support": ["S1"]},
            {"claim": second, "support": ["S2", "W1"]},
        ],
        **over,
    }


class TestTheFacts:
    def test_a_sentence_the_review_objects_to_is_no_fact_and_the_ids_stay(self) -> None:
        assert [s.id for s in RP.usable_sentences(row(), review())] == ["S1", "S2"]

    def test_a_text_the_review_did_not_read_counts_whole(self) -> None:
        other = review(description_sha256="0" * 64)
        assert [s.id for s in RP.usable_sentences(row(), other)] == ["S1", "S2", "S3"]

    def test_claims_of_another_card_are_not_this_card_s(self) -> None:
        assert RP.card_claims(row(card="A newer card."), review()) == []
        assert len(RP.card_claims(row(), review())) == 2

    def test_the_passages_nearest_to_a_right_claim_are_shown_and_nothing_twice(self) -> None:
        near = RP.Passage("https://a", "The hill is ringed by two banks and a rock-cut ditch.")
        far = RP.Passage("https://a", "The car park is closed in winter for the whole season.")
        lead = [
            RP.Passage("https://b", f"Lead sentence number {n} about the fort.") for n in range(5)
        ]
        claims = RP.card_claims(row(), review())
        got = RP.passages_of(row(), claims, [], [[*lead, far, near]], [near])
        assert got[0] == near and got.count(near) == 1 and far not in got
        assert [p for p in got if p.url == "https://b"] == lead[: RP.LEAD_PASSAGES]

    def test_a_quote_of_a_finding_counts_only_when_a_page_holds_it(self) -> None:
        claims = RP.card_claims(row(), review())
        pages = {"https://a": "Nearby, an older fort stands at Pen Test today."}
        found, said = RP.review_quotes(claims, pages)
        assert found == [RP.Passage("https://a", "an older fort stands at Pen Test")]
        assert said == {"the oldest fort in the county": "an older fort stands at Pen Test"}
        assert RP.review_quotes(claims, {"https://a": "nothing of it"})[0] == []

    def test_a_finding_that_names_its_page_brings_its_own_source(self) -> None:
        claims = [
            {
                "claim": "the oldest fort",
                "status": "wrong",
                "quote": "the younger of two forts",
                "url": "https://de",
            }
        ]
        assert RP.review_quotes(claims, {})[0] == [
            RP.Passage("https://de", "the younger of two forts")
        ]


class TestTheRepair:
    def check(self, given: dict[str, Any], **over: Any) -> dict[str, Any]:
        return RP.check_repair(given, site(**over), fit=fit)

    def test_a_card_whose_claims_cover_it_and_name_facts_passes(self) -> None:
        assert self.check(answer())["card"] == CARD

    @pytest.mark.parametrize(
        ("over", "match"),
        [
            ({"card": "Two banks."}, "length:"),
            ({"card": CARD.replace("12", "14")}, "numbers not in the description: 14"),
            ({"claims": answer()["claims"][:1]}, "no claim covers"),
            ({"claims": [{"claim": "Three banks", "support": ["S1"]}]}, "not in the card"),
            ({"claims": [{"claim": CARD, "support": ["S3"]}]}, "not a list of ids"),
            ({"claims": [{"claim": CARD, "support": []}]}, "not a list of ids"),
            ({"card": CARD.replace("this fort", "the oldest fort in the county")}, "found wrong"),
            ({"card": row()["card"]}, "the live one"),
        ],
    )
    def test_every_way_a_card_can_break_the_contract(
        self, over: dict[str, Any], match: str
    ) -> None:
        with pytest.raises(RP.AnswerRefused) as refused:
            self.check(answer(**over))
        assert any(match in problem for problem in refused.value.problems), refused.value.problems

    def test_a_card_for_a_site_without_one_rests_on_the_description_alone(self) -> None:
        with pytest.raises(RP.AnswerRefused, match="not a list of ids"):
            self.check(answer(), card=None, claims=[])

    def test_a_site_whose_facts_carry_no_card_says_why(self) -> None:
        got = self.check({"site_id": SITE_ID, "card": None, "reason": "one bare sentence"})
        assert got == {"card": None, "reason": "one bare sentence", "claims": []}
        with pytest.raises(RP.AnswerRefused):
            self.check({"site_id": SITE_ID, "card": None, "reason": " "})


class TestTheReaders:
    def test_a_fail_needs_its_problems(self) -> None:
        assert RP.check_check({"site_id": SITE_ID, "verdict": "PASS"})["verdict"] == "PASS"
        assert RP.check_check({"site_id": SITE_ID, "verdict": "FAIL", "problems": ["x"]})[
            "problems"
        ]
        with pytest.raises(RP.AnswerRefused):
            RP.check_check({"site_id": SITE_ID, "verdict": "FAIL"})
        with pytest.raises(RP.AnswerRefused):
            RP.check_check({"site_id": SITE_ID, "verdict": "FINE"})

    def verify(self, *entries: Any) -> dict[str, Any]:
        return RP.check_verify({"site_id": SITE_ID, "claims": list(entries)}, site(), answer())

    def test_the_quote_of_a_verdict_is_the_passage_s_own(self) -> None:
        got = self.verify(["SUPPORTED", ["P2"]], ["SUPPORTED", ["P1"]])
        assert got["verdict"] == CP.VERIFIED
        assert got["claims"][1]["url"] == "https://example.org/fort"
        assert got["claims"][1]["quote"] == "The fort was dug in 1934."

    def test_one_claim_without_proof_fails_the_card(self) -> None:
        got = self.verify(["SUPPORTED", ["P2"]], ["UNPROVEN", [], "no passage has 12"])
        assert got["verdict"] == "FAIL"

    @pytest.mark.parametrize(
        "entries",
        [
            [["SUPPORTED", ["P2"]]],
            [["SUPPORTED", []], ["SUPPORTED", ["P1"]]],
            [["SUPPORTED", ["P9"]], ["SUPPORTED", ["P1"]]],
            [["UNPROVEN", []], ["SUPPORTED", ["P1"]]],
            [["MAYBE", ["P1"]], ["SUPPORTED", ["P1"]]],
        ],
    )
    def test_a_verdict_out_of_shape_is_refused(self, entries: list[Any]) -> None:
        with pytest.raises(RP.AnswerRefused):
            self.verify(*entries)


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(RP, "handoff_of", lambda r, s, n: tmp_path / "handoff" / f"{s}{n}")
    monkeypatch.setattr(RP, "_fit", fit)
    monkeypatch.setattr(RP.check_repair, "__kwdefaults__", {"fit": fit})
    folder = tmp_path / "card-repair-test"
    folder.mkdir()
    common.write_jsonl(folder / RP.SITES, [site(), site(site_id=OTHER, name="Caer Other")])
    return folder


def answer_all(run: Path, stage: str, make: Any) -> dict[str, Any]:
    for batch in RP.export(run, stage, batch_size=1)["batches"]:
        rows = RP.batch_order(run, batch)
        given = [{"site_id": r["label"], **make(r)} for r in rows]
        got = RP.record(run, batch, agent=f"t-{batch}", model=MODEL, answers=given)
        assert "problems" not in got, got
    return RP.import_stage(run, stage)


def repair_answer(_row: Any) -> dict[str, Any]:
    return {key: value for key, value in answer().items() if key != "site_id"}


def honest(r: dict[str, Any]) -> dict[str, Any]:
    return {"verdict": "FAIL", "problems": ["seeded"]} if r["canary"] else {"verdict": "PASS"}


def proven(_row: Any) -> dict[str, Any]:
    return {"claims": [["SUPPORTED", ["P2"]], ["SUPPORTED", ["P3"]]]}


def test_a_round_has_its_own_handoff_beside_the_other_lanes() -> None:
    path = RP.handoff_of(Path("runs/card-repair-x"), RP.CHECK, 2)
    assert path.parts[-3:] == ("remediation", "handoff", "card-repair-x-check2")


class TestARun:
    def test_a_card_two_readers_pass_reaches_the_write_with_its_provenance(self, run: Path) -> None:
        answer_all(run, RP.REPAIR, repair_answer)
        assert answer_all(run, RP.CHECK, honest)["void"] == []
        answer_all(run, RP.VERIFY, proven)
        assert RP.outcomes(run)["outcomes"] == {"accepted": 2}
        first = json.loads((run / "OUTCOMES.jsonl").read_text(encoding="utf-8").splitlines()[0])
        provenance = CP.validate(first["provenance"])
        assert (provenance["check"]["stage"], provenance["verify"]["stage"]) == (
            "check-v",
            "verify2",
        )
        assert [fact["id"] for fact in provenance["web_facts"]] == ["W1"]
        assert first["seeded_card_sha256"] == CP.text_sha256(row()["card"])
        assert first["verification"] == CP.VERIFIED and first["card"] == CARD

    def test_a_batch_that_passes_its_flawed_card_counts_for_nothing(self, run: Path) -> None:
        answer_all(run, RP.REPAIR, repair_answer)
        got = answer_all(run, RP.CHECK, lambda _r: {"verdict": "PASS"})
        assert got["imported"] == 0 and len(got["void"]) == 2
        assert {s.due for s in RP.states(run).values()} == {RP.CHECK}
        assert answer_all(run, RP.CHECK, honest)["imported"] == 2

    def test_the_flawed_card_s_question_looks_like_any_other(self, run: Path) -> None:
        answer_all(run, RP.REPAIR, repair_answer)
        batch = RP.export(run, RP.CHECK, batch_size=1)["batches"][0]
        rows = RP.batch_order(run, batch)
        assert sorted(bool(r["canary"]) for r in rows) == [False, True]
        seeded = next(r for r in rows if r["canary"])
        assert seeded["label"] not in (SITE_ID, OTHER)
        text = (run / "packets" / f"{batch}.txt").read_text(encoding="utf-8")
        assert "canary" not in text and "seeded" not in text

    def test_a_failed_card_is_repaired_once_more_and_then_the_live_one_stays(
        self, run: Path
    ) -> None:
        def failing(r: dict[str, Any]) -> dict[str, Any]:
            return {"verdict": "FAIL", "problems": ["it says more than S2"]}

        for number in (1, 2):
            answer_all(run, RP.REPAIR, repair_answer)
            answer_all(run, RP.CHECK, failing)
            if number == 1:
                again = RP.states(run)[SITE_ID]
                assert (again.due, again.round) == (RP.REPAIR, 2)
                packet = RP.repair_packet(1, site(), again.failures[-1])
                assert "AN EARLIER REPAIR FAILED" in packet and "it says more than S2" in packet
        assert RP.outcomes(run)["outcomes"] == {"kept": 2}

    def test_nothing_is_written_while_a_site_is_due(self, run: Path) -> None:
        with pytest.raises(RP.RepairError, match="still due"):
            RP.outcomes(run)

    def test_a_batch_with_one_bad_answer_records_none(self, run: Path) -> None:
        batch = RP.export(run, RP.REPAIR)["batches"][0]
        good = {"site_id": SITE_ID, **repair_answer(None)}
        bad = {"site_id": OTHER, **repair_answer(None), "card": "Short."}
        got = RP.record(run, batch, agent="t", model=MODEL, answers=[good, bad])
        assert got["recorded"] == 0 and any("Caer Other" in p for p in got["problems"])
        handoff = RP.handoff_of(run, RP.REPAIR, 1)
        assert not (handoff / OH.answer_relpath(batch, RP.REPAIR, SITE_ID)).exists()

    def test_the_brief_is_the_whole_job(self, run: Path) -> None:
        batch = RP.export(run, RP.REPAIR)["batches"][0]
        text = RP.brief(run, batch)
        assert "THE REPAIR" in text and f"{batch}.txt" in text and "record --run" in text
