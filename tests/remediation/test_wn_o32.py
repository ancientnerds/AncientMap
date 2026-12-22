"""Lane WN's second contract (orchestrator decision O32 of 2026-12-21): a new description is written on
two witnesses, repaired instead of cleared, read whole by the judge, and published only as far as the
judge calls it SUPPORTED.

The frozen texts (`wc/prompts_o32.py`), the answers (`wc/answers_o32.py`), the repair (`wc/repair.py`),
the leads (`wc/leads.py`), the decision code (`wc4.run_verification`, `cli.o32_site`) on the texts both
December pilots were judged on, and whole runs by their commands up to the gate and the writer. Nothing
here opens a socket, calls a model or touches a database.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _path in (REPO / "scripts" / "remediation", REPO / "output" / "remediation" / "tools"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from phase3.run import read_jsonl  # noqa: E402
from phase4 import wc4 as WC4  # noqa: E402
from wc import answers as A  # noqa: E402
from wc import answers_o32 as A2  # noqa: E402
from wc import cli  # noqa: E402
from wc import leads as L  # noqa: E402
from wc import prompts_o32 as P3  # noqa: E402
from wc import repair as R  # noqa: E402

from tests.remediation import phase4_write_fixtures as PFX  # noqa: E402
from tests.remediation import test_wn_write as WNW  # noqa: E402 - the gate as its tests call it
from tests.remediation import wc_fixtures as FX  # noqa: E402
from tests.remediation import wn_fixtures as WX  # noqa: E402
from tests.remediation import wn_o32_fixtures as OX  # noqa: E402
from tests.remediation.test_wn_write import lane_n_history  # noqa: E402,F401 - a fixture
from tests.remediation.wc_fixtures import OH, M, wiki_cache  # noqa: E402,F401 - autouse fixture

SITE, BLANK, EMPTY, BAD = WX.SITE_N, WX.SITE_BLANK, WX.SITE_EMPTY, WX.SITE_BAD
NAMES = ["Tarxien Temples"]
PILOTS = json.loads(
    (Path(__file__).parent / "fixtures" / "wn_pilots_2026_12.json").read_text(encoding="utf-8")
)


# ------------------------------------------------------------------------------ the frozen texts
#: Pinned 2026-12-21, before any run was exported under them. A changed text makes every answer
#: exported under it stale: a change is a new contract, never an edit under a running round.
PINS: dict[str, str] = {
    "WRITE_QUESTION": "6ccfdd25d139cdaeeebbce0e8229b296ab768e0369ac0f2bbf579b392dd220f5",
    "LEADS_HEAD": "e50285f7d171f5585dc2bcecac8d0217d78747900bf505c25a348a0b313c5e9e",
    "LEADS_OLD": "ff232cab32c48d2971c5193fc5ec7ede795418de34ad10775699fa2e2f069e0f",
    "LEADS_FINDINGS": "d5550bcc4e69965f093d433a07e1f05ce51e6a7857d51c24484e3fe0c5835b1a",
    "REVISE_QUESTION": "13a62c72a3ca0962f8bd703607767a2b35c294ef1cdf62b253cd7559cccb41f9",
    "VERIFY_QUESTION": "75942949483f81c998ff3fd02d557db77245bb7bbf3cc50071c7de78a595ed9a",
    "JUDGE_QUESTION": "c014579a00803271d9d952de288818bfbfdc9f2327e3bf60d49dcd0525a7a408",
    "WRITE_BRIEF": "748734846b04a463065b35d298fa5b458c6c8c6a879112010583bb57c95fc73a",
    "REVISE_BRIEF": "8535e4ce35d70faf0bd6a5aefc6a517b7bfa82463daf277f4ddc349e967afa4b",
    "VERIFY_BRIEF": "0861bede7589b27a9ae35251b473b6f078ff7572a14bcce09e7fc63e2c709f9c",
    "JUDGE_BRIEF": "1b4760ac95c5a45e5a1db38b8be70858ceb62662bc7d2f3f830da2627762d911",
}


def test_the_texts_of_the_second_contract_are_pinned() -> None:
    measured = {
        name: hashlib.sha256(getattr(P3, name).encode("utf-8")).hexdigest() for name in PINS
    }
    assert measured == PINS and len(PINS) == 11
    assert P3.AFTER == {"verify": "a verifier", "judge": "the judge of the finished text"}


def _texts() -> str:
    return "\n".join(getattr(P3, name) for name in PINS)


def test_no_prompt_carries_a_site_or_a_sentence_of_the_pilots() -> None:
    texts = A2._plain(_texts())
    for pilot in PILOTS:
        assert A2._plain(pilot["name"]) not in texts
        for sentence in pilot["sentences"]:
            assert A2._plain(sentence["text"]) not in texts


def test_the_writer_is_told_the_rules_of_the_order() -> None:
    text = P3.WRITE_QUESTION
    assert "Prefer Wikipedia" not in text and "prefer wikipedia" not in text.lower()
    for piece in (
        "superlative",
        "name origin",
        "cause",
        "look for a page that says something else",
        "both positions",
        "nothing else: no date",
        "No filler",
        "namesake",
    ):
        assert piece in text, piece
    assert P3.VERIFY_QUESTION.count("proposed") >= 2
    assert "is WRONG, with the quote of the source that disputes it" in P3.VERIFY_QUESTION


# ------------------------------------------------------------------------------ the write answer
def _parse(text: str) -> A2.Draft:
    return A2.parse_write(text, site_id=SITE, stored_names=NAMES)


def test_a_draft_on_two_witnesses_is_read() -> None:
    parsed = _parse(OX.draft(SITE, *OX.four()))
    assert parsed.name == OX.CALLED and len(parsed.sentences) == 4
    assert [a.verdict for a in parsed.as_check()] == [WC4.Verdict.KEEP] * 4
    assert _parse(OX.nothing(SITE)) == A2.Draft(None, (), "searched")


@pytest.mark.parametrize(
    ("second", "message"),
    [
        (OX.sentence(OX.S2, OX.Q_DATE), "on one witness"),
        # two pages of Wikimedia are one witness
        (OX.sentence(OX.S2, OX.Q_DATE, FX.quote("https://www.wikidata.org/wiki/Q1195938",
                                                "inception of the temples is given as 3150 BC")),
         "on one witness"),
        (OX.sentence("The monuments belong to the fourth millennium before our era.", OX.Q_DATE),
         "on one witness"),
        (OX.sentence(OX.S2, OX.Q_DATE, by="Heritage Malta"), "does not stand in the sentence"),
        (OX.sentence("Wikipedia dates the monuments to approximately 3150 BC.", OX.Q_DATE,
                     by="Wikipedia"), "never to Wikipedia"),
        (OX.sentence("It is dated to about 3150 BC.", OX.Q_DATE, OX.Q_DATE_2), "pronoun"),
    ],
)  # fmt: skip
def test_a_figure_needs_two_witnesses_or_its_holder_in_the_sentence(second, message: str) -> None:
    with pytest.raises(A.AnswerError, match=message):
        _parse(OX.draft(SITE, OX.sentence(OX.S1, OX.Q_SITE), second))


def test_an_attributed_figure_stands_on_one_page() -> None:
    held = "Heritage Malta dates the monuments to approximately 3150 BC."
    parsed = _parse(
        OX.draft(
            SITE,
            OX.sentence(OX.S1, OX.Q_SITE),
            OX.sentence(held, OX.Q_DATE, by="Heritage Malta"),
        )
    )
    assert parsed.sentences[1].attributed_to == "Heritage Malta"


@pytest.mark.parametrize(
    ("sentences", "name", "message"),
    [
        ([OX.sentence(OX.S1, OX.Q_SITE)], OX.CALLED, "1 sentences; a text has 2 to 8"),
        ([OX.sentence(OX.S4, OX.Q_FINDS), OX.sentence(OX.S1, OX.Q_SITE)], OX.CALLED,
         "sentence 1 does not carry the name"),
        ([OX.sentence("The Tarxien Temples were built on Malta near 3150 BC.", OX.Q_DATE, OX.Q_DATE_2),
          OX.sentence(OX.S4, OX.Q_FINDS)], OX.CALLED, "sentence 1 carries a figure"),
        ([OX.sentence(OX.S1, OX.Q_SITE), OX.sentence(OX.S1, OX.Q_SITE)], OX.CALLED, "written twice"),
        ([], OX.CALLED, "names nothing"),
    ],
)  # fmt: skip
def test_the_text_is_held_as_one(sentences, name, message: str) -> None:
    with pytest.raises(A.AnswerError, match=message):
        _parse(OX.draft(SITE, *sentences, name=name))


def test_a_digit_of_the_sites_own_name_is_no_figure() -> None:
    assert not A2.has_figure("Qumran Cave 4 lies in the West Bank.", ["Qumran Cave 4"])
    assert A2.has_figure("Qumran Cave 4 held 500 scrolls.", ["Qumran Cave 4"])
    assert A2.has_figure("The walls are of the 2nd century.", [])


def test_one_organisation_is_one_witness() -> None:
    assert A2.witness("https://lugares.inah.gob.mx/a") == A2.witness("https://www.inah.gob.mx/b")
    assert A2.witness("https://canmore.org.uk/x") != A2.witness("https://www.trove.scot/x")
    assert A2.witness("https://de.wikipedia.org/wiki/X") == A2.witness(
        "https://www.wikidata.org/Q1"
    )


# ------------------------------------------------------------------------------ the repair answer
def _repair_record(*objections: dict[str, Any]) -> dict[str, Any]:
    return R.record(
        after=R.VERIFY, source="wn-a", called=OX.CALLED, drafted=OX.four(), objections=objections
    )


def _objection(n: int | None, verdict: str = "UNSUPPORTED") -> dict[str, Any]:
    return R._objection(n, "a verifier", verdict, "no source says so")


def _revise(text: str, *objections: dict[str, Any]) -> A2.Draft:
    return A2.parse_revise(
        text, site_id=SITE, repair=_repair_record(*objections), stored_names=NAMES
    )


REVISED = OX.change(2, "revise", OX.S2_BOTH, OX.Q_DATE, OX.Q_DATE_2, OX.Q_OLDER)


def test_a_repair_touches_the_objected_sentence_and_its_neighbours_only() -> None:
    parsed = _revise(OX.repair(SITE, REVISED), _objection(2))
    assert [s.text for s in parsed.sentences] == [OX.S1, OX.S2_BOTH, OX.S3, OX.S4]
    adjusted = OX.change(
        3, "adjust", "Themistocles Zammit dug the complex in 1915.", OX.Q_ZAMMIT, OX.Q_ZAMMIT_2
    )
    gone = _revise(OX.repair(SITE, OX.change(2, "delete"), adjusted), _objection(2))
    assert [s.text for s in gone.sentences] == [
        OX.S1, "Themistocles Zammit dug the complex in 1915.", OX.S4,
    ]  # fmt: skip
    assert _revise(OX.withdraw(SITE), _objection(2)).sentences == ()


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (OX.repair(SITE), r"S\[2\]: an objected sentence is revised or deleted"),
        (OX.repair(SITE, REVISED, OX.change(4, "adjust", "Finds are shown in Valletta today.",
                                            OX.Q_FINDS)), "only a direct neighbour"),
        (OX.repair(SITE, REVISED, OX.change(4, "delete")), "no objection names it"),
        (OX.repair(SITE, OX.change(2, "adjust", OX.S2_BOTH, OX.Q_DATE, OX.Q_DATE_2)),
         "revised or deleted, not adjusted"),
        (OX.repair(SITE, OX.change(2, "revise", OX.S2, OX.Q_DATE, OX.Q_DATE_2)),
         "answer no objection"),
        (OX.repair(SITE, OX.change(2, "revise", OX.S2, OX.Q_DATE)), "on one witness"),
        (OX.repair(SITE, REVISED, REVISED), "ascending numbers"),
        (OX.repair(SITE, OX.change(2, "hedge", OX.S2)), "is not one of"),
    ],
)  # fmt: skip
def test_a_repair_that_does_more_or_less_is_refused(answer: str, message: str) -> None:
    with pytest.raises(A.AnswerError, match=message):
        _revise(answer, _objection(2))


def test_a_sentence_that_was_right_is_kept_on_a_new_quote() -> None:
    kept = OX.change(2, "revise", OX.S2, OX.Q_DATE, OX.Q_DATE_2, OX.Q_OLDER)
    assert _revise(OX.repair(SITE, kept), _objection(2)).sentences[1].text == OX.S2


def test_an_objection_to_the_whole_text_opens_every_sentence() -> None:
    whole = OX.change(4, "delete")
    assert len(_revise(OX.repair(SITE, whole), _objection(None, R.INCOHERENT)).sentences) == 3
    with pytest.raises(A.AnswerError, match="at least one change"):
        _revise(OX.repair(SITE), _objection(None, R.INCOHERENT))


def test_a_repair_without_an_objection_is_no_repair() -> None:
    with pytest.raises(ValueError, match="without an objection"):
        _repair_record()


# ------------------------------------------------------------------------------ verify and judge
def test_the_verifier_proposes_a_wording_for_what_it_does_not_support() -> None:
    answer = OX.verdicts(SITE, 3, {2: ("WRONG", OX.S2_BOTH), 3: ("UNSUPPORTED", None)})
    assert A2.parse_verify(answer, site_id=SITE, kept=3).proposed == {2: OX.S2_BOTH}
    with pytest.raises(A.AnswerError, match="needs no other wording"):
        A2.parse_verify(OX.verdicts(SITE, 1, {1: ("SUPPORTED", "x")}), site_id=SITE, kept=1)
    with pytest.raises(A.AnswerError, match="names the sentence that broke"):
        A2.parse_verify(OX.verdicts(SITE, 2, coherent=False), site_id=SITE, kept=2)


def test_the_judge_says_whether_the_rest_still_reads() -> None:
    answer = OX.judged(SITE, 3, {1: "UNSUPPORTED"}, without=False)
    parsed = A2.parse_judge(answer, site_id=SITE, kept=3, dropped=0)
    assert parsed.coherent and parsed.coherent_without is False
    with pytest.raises(A.AnswerError, match="nothing is taken out"):
        A2.parse_judge(OX.judged(SITE, 3, without=False), site_id=SITE, kept=3, dropped=0)


# ------------------------------------------------------------------------------ the pilots' cases
def _checked(pilot: dict[str, Any]):
    decisions = [
        WC4.Decision(n, s["text"], WC4.Verdict.KEEP, None, None)
        if s["kept"]
        else WC4.Decision(n, s["text"], WC4.Verdict.DROP, None, WC4.DropReason.UNVERIFIED)
        for n, s in enumerate(pilot["sentences"], start=1)
    ]
    quotes = {
        n: [WC4.Quote(**q) for q in s["quotes"]]
        for n, s in enumerate(pilot["sentences"], start=1)
        if s["kept"]
    }
    return decisions, quotes


def _pilot_cases(key: str) -> list[Any]:
    return [
        pytest.param(pilot, n, id=f"{pilot['name']} S{n}") for pilot in PILOTS for n in pilot[key]
    ]


def test_the_fixture_holds_the_ten_and_the_twenty_three() -> None:
    assert len(_pilot_cases("rejected")) == 10 and len(_pilot_cases("wrongly_dropped")) == 23


@pytest.mark.parametrize(("pilot", "n"), _pilot_cases("rejected"))
def test_a_sentence_the_judge_rejected_is_never_published(pilot: dict[str, Any], n: int) -> None:
    """The decision over the judge's own answers: the rejected sentence is out, and with it nothing
    else; the rest is published only where the judge says it still reads."""
    decisions, _ = _checked(pilot)
    shown = pilot["judge"]["shown"]
    kept = [d if d.n in shown else _dropped(d) for d in decisions]
    for without in (True, False):
        row = {**pilot["judge"], "coherent_without": without}
        drops, why = cli.o32_site(kept, row, pilot["name"])
        assert n in drops and sorted(drops) == pilot["rejected"]
        assert set(drops.values()) <= {"judge-wrong", "judge-unsupported"}
        left = [d.sentence for d in kept if d.kept and d.n not in drops]
        named = any(A2.names_site(text, pilot["name"]) for text in left)
        if len(left) < 2:
            assert why == "too-short"
        elif not named:
            assert why == "no-sentence-names-the-site"
        else:
            assert why == (None if without else cli.O32_INCOHERENT)
    objections = R.judge_objections(
        {**pilot["judge"], "note": "n", "coherent_without": False},
        shown,
        pilot["judge"]["dropped"],
    )
    assert n in {o["n"] for o in objections} and objections[-1]["n"] is None


def _dropped(decision: WC4.Decision) -> WC4.Decision:
    return WC4.Decision(
        decision.n, decision.sentence, WC4.Verdict.DROP, None, WC4.DropReason.VERIFY_UNSUPPORTED
    )


@pytest.mark.parametrize(("pilot", "n"), _pilot_cases("wrongly_dropped"))
def test_a_true_sentence_is_no_longer_lost_to_the_doubt_about_another(
    pilot: dict[str, Any], n: int
) -> None:
    """21 of the 23 fell only because the second verifier doubted some other sentence and the whole
    text was cleared. Under O32 a sentence falls only to a doubt about itself; the two the verifier
    did doubt go to the repair with its objection instead of being lost."""
    decisions, quotes = _checked(pilot)
    verify = pilot["verify"]
    doubted = {v["n"] for v in verify["verdicts"] if v["verdict"] != "SUPPORTED"}
    current, record = WC4.apply_verification(decisions, quotes, [verify], whole_judged=True)
    assert record["status"] == WC4.VerifyStatus.LESS_DROPS.value
    assert (not current[n - 1].kept) == (n in doubted)
    # the pilot's row under the old rule went on to a second round, which cleared the text
    _, _, status = WC4.run_verification(decisions, quotes, [verify])
    assert status is None
    objections = R.verify_objections({**verify, "proposed": {}})
    assert {o["n"] for o in objections} == doubted


def test_only_two_of_the_twenty_three_were_doubted_themselves() -> None:
    doubted = [
        case.id
        for case in _pilot_cases("wrongly_dropped")
        if case.values[1]
        in {v["n"] for v in case.values[0]["verify"]["verdicts"] if v["verdict"] != "SUPPORTED"}
    ]
    assert doubted == ["Sfireh Roman Temple S4", "Museo Regional de Campeche S3"]


def test_the_incoherent_text_of_the_first_pilot_is_not_published() -> None:
    (pilot,) = [p for p in PILOTS if not p["judge"]["coherent"]]
    decisions, _ = _checked(pilot)
    kept = [d if d.n in pilot["judge"]["shown"] else _dropped(d) for d in decisions]
    _, why = cli.o32_site(kept, {**pilot["judge"], "coherent_without": False}, pilot["name"])
    assert why in ("no-sentence-names-the-site", cli.O32_INCOHERENT)


def test_one_round_of_verification_and_a_named_broken_sentence() -> None:
    decisions, quotes = _checked(PILOTS[0])
    verify = PILOTS[0]["verify"]
    with pytest.raises(WC4.WcError):
        WC4.run_verification(decisions, quotes, [verify, {**verify, "round": 2}], whole_judged=True)
    with pytest.raises(WC4.WcError, match="names the broken"):
        WC4.run_verification(decisions, quotes, [{**verify, "coherent": False}], whole_judged=True)


# ------------------------------------------------------------------------------ whole runs
def _all_good(site: str, kept: int) -> str:
    return OX.verdicts(site, kept)


def _judge_good(site: str, kept: int, dropped: int) -> str:
    return OX.judged(site, kept, dropped=dropped)


def _draft(site: str) -> str:
    return OX.draft(site, *OX.four())


@pytest.fixture(scope="module")
def chain(tmp_path_factory) -> dict[str, Any]:
    """The whole chain over four sites: SITE is confirmed and loses one sentence to the judge; BLANK is
    repaired after its verifier and published; BAD is repaired, falls to one sentence at its second
    verifier, is repaired once more and published; EMPTY gets no text."""
    root = tmp_path_factory.mktemp("o32")
    cache = root / "wiki_cache"
    cache.mkdir()
    (cache / "INDEX.jsonl").write_text("", encoding="utf-8")
    patch = pytest.MonkeyPatch()
    patch.setattr(cli, "WIKI_CACHE", cache)
    first = OX.write(
        root,
        "wn-a",
        {SITE: _draft(SITE), BLANK: _draft(BLANK), BAD: _draft(BAD), EMPTY: OX.nothing(EMPTY)},
    )
    OX.verify(
        root,
        first,
        lambda s, k: OX.verdicts(s, k, {2: ("WRONG", OX.S2_BOTH)} if s != SITE else None),
    )
    before = cli.cmd_build(first, first_batch=WC4.FIRST_BATCH)
    OX.judge(root, first, lambda s, k, d: OX.judged(s, k, {4: "UNSUPPORTED"}, dropped=d))
    drops = cli.cmd_judge_drops(first, apply=True)
    after = cli.cmd_build(first, first_batch=WC4.FIRST_BATCH)
    repaired = OX.revise(
        root, "wn-a-r1", [first], R.VERIFY,
        {BLANK: OX.repair(BLANK, REVISED), BAD: OX.repair(BAD, REVISED)},
    )  # fmt: skip
    OX.verify(
        root,
        repaired,
        lambda s, k: OX.verdicts(
            s, k, dict.fromkeys((2, 3, 4), ("UNSUPPORTED", None)) if s == BAD else None
        ),
    )
    r1 = cli.cmd_build(repaired, first_batch=WC4.FIRST_BATCH + 1)
    OX.judge(root, repaired, _judge_good)
    cli.cmd_judge_drops(repaired, apply=True)
    cli.cmd_build(repaired, first_batch=WC4.FIRST_BATCH + 1)
    last = OX.revise(
        root, "wn-a-r2", [repaired], R.JUDGE,
        {BAD: OX.repair(BAD, OX.change(2, "delete"), OX.change(3, "delete"),
                        OX.change(4, "revise", "Finds of the dig are now shown in Valletta.",
                                  OX.Q_FINDS))},
    )  # fmt: skip
    OX.verify(root, last, _all_good)
    cli.cmd_build(last, first_batch=WC4.FIRST_BATCH + 2)
    OX.judge(root, last, _judge_good)
    cli.cmd_judge_drops(last, apply=True)
    r2 = cli.cmd_build(last, first_batch=WC4.FIRST_BATCH + 2)
    yield {
        "root": root, "runs": [first, repaired, last], "before": before, "after": after,
        "drops": drops, "r1": r1, "r2": r2,
        "plans": [run / cli.PLAN_FILE for run in (first, repaired, last)],
    }  # fmt: skip
    patch.undo()


def _planned(plan: Path) -> dict[str, dict[str, Any]]:
    return {o["site_id"]: o for batch in read_jsonl(plan) for o in batch["outcomes"]}


def test_a_doubted_text_is_repaired_and_a_confirmed_one_goes_to_the_judge(chain) -> None:
    assert chain["before"]["not_planned"] == {
        cli.O32_EMPTY: [EMPTY],
        cli.O32_TO_REPAIR: sorted([BLANK, BAD]),
    }
    assert chain["drops"]["sentences_dropped"] == {"judge-unsupported": 1}
    (outcome,) = _planned(chain["plans"][0]).values()
    assert WC4.strip_markers(outcome["description"]) == " ".join([OX.S1, OX.S2, OX.S3])
    check = outcome["raw_data"][WC4.CHECK_KEY]
    assert check["judged"]["decision"] == WC4.O32_DECISION and check["judged"]["dropped"] == [4]
    assert check["judged"]["judged_sha256"] == check["verified_sha256"] != check["desc_sha256"]


def test_a_repaired_text_is_published_and_names_every_answer_that_shaped_it(chain) -> None:
    (outcome,) = _planned(chain["plans"][1]).values()
    assert outcome["site_id"] == BLANK
    text = WC4.strip_markers(outcome["description"])
    assert text == " ".join([OX.S1, OX.S2_BOTH, OX.S3, OX.S4])
    evidence = outcome["evidence"]
    assert evidence["decision"] == WC4.EVIDENCE_DECISION_WN2
    assert [(a["run"], a["stage"]) for a in evidence["answers"]] == [
        ("wn-a", "write"), ("wn-a", "verify"), ("wn-a-r1", "revise"),
    ]  # fmt: skip
    assert chain["r1"]["not_planned"] == {"too-short": [BAD]}


def test_the_second_repair_is_the_last_one(chain) -> None:
    (outcome,) = _planned(chain["plans"][2]).values()
    assert outcome["site_id"] == BAD and chain["r2"]["not_planned"] == {}
    assert [(a["run"], a["stage"]) for a in outcome["evidence"]["answers"]] == [
        ("wn-a", "write"), ("wn-a", "verify"), ("wn-a-r1", "revise"), ("wn-a-r1", "verify"),
        ("wn-a-r2", "revise"),
    ]  # fmt: skip
    first, repaired, last = chain["runs"]
    root = chain["root"]
    for sources, after, message in (
        ([last], R.JUDGE, "was repaired after its judge already"),
        ([repaired], R.VERIFY, "is a repair run"),
        ([first], R.VERIFY, "went to a repair already"),
        ([first, first], R.JUDGE, "named twice"),
        ([first], R.JUDGE, "no text of"),
    ):
        with pytest.raises(cli.WcRunError, match=message):
            cli.cmd_revise_export(
                root / "runs" / "x", root / "hx", sources=sources, after=after, batch_size=5
            )
    assert not (root / "runs" / "x").exists()


def test_the_gate_takes_a_plan_on_its_own_record_without_a_pilot(chain) -> None:
    approvals = cli.pilot_approval(chain["plans"])
    assert len(approvals) == 3 and all(a["decision_sha256"] for a in approvals)
    assert cli.o23_approvals(chain["plans"]) == []


def _production() -> PFX.FakeDb:
    rows = [WX.wn_row(site) for site in (SITE, BLANK, BAD)]
    return PFX.FakeDb(
        {r["id"]: PFX.Site(description=r["description"], raw_data=r["raw_data"]) for r in rows}
    )


def test_the_writer_plans_the_texts_with_their_provenance(chain) -> None:
    db = _production()
    live = {s: {"description": None, "raw_data": site.raw_data} for s, site in db.sites.items()}
    batches, outcomes = PFX.W4.load_wc_plan(chain["plans"])
    for batch in batches:
        plan = PFX.W4.plan_wc(batch, outcomes=outcomes, live=live)
        assert not plan.refusals
        (raw,) = [json.loads(r.new_value) for r in plan.rows if r.column == "raw_data"]
        assert raw[M.PROVENANCE_KEY]["lane"] == "N"
        assert raw[M.PROVENANCE_KEY]["ai_system"] == M.ai_system_for([OX.MODEL])


def test_the_gate_command_writes_the_plans_and_says_what_they_rest_on(
    chain,
    tmp_path,
    capsys,
    monkeypatch,
    lane_n_history,  # noqa: F811
) -> None:
    monkeypatch.setattr(WNW.G, "LANE_N_REPO", Path(lane_n_history["repo"]))
    db = _production()
    argv = ["--group", "WC", "--apply-root", str(tmp_path / "apply")]
    for plan in chain["plans"]:
        argv += ["--wc-plan", str(plan)]
    assert WNW._gate(argv, runner=db) == 0
    out = capsys.readouterr().out
    assert out.count("every text judged, written on decision O32: ") == 3
    assert "pilot passed" not in out and "rows planned: 6 | refused by rule: {}" in out
    assert WNW._gate([*argv, "--rehearse"], runner=db) == 0 and not db.journal
    assert WNW._gate([*argv, "--apply", "--step", "100"], runner=db) == 0
    texts = [WC4.strip_markers(db.sites[site].description) for site in (SITE, BLANK, BAD)]
    assert texts[0] == " ".join([OX.S1, OX.S2, OX.S3])
    assert texts[1] == " ".join([OX.S1, OX.S2_BOTH, OX.S3, OX.S4])
    assert texts[2] == f"{OX.S1} Finds of the dig are now shown in Valletta."
    accepted = WNW._accept_output(
        tmp_path,
        capsys,
        monkeypatch,
        WNW._production(db, tmp_path / "apply" / WNW.G.LANE_PLAN_FILE),
    )
    assert "RESULT: 0 deviation(s)" in accepted
    assert "re-checked 3 written site(s) against their journal evidence" in accepted


def _copy(run: Path, to: Path) -> Path:
    import shutil

    shutil.copytree(run, to)
    return to


def test_nothing_unjudged_or_changed_since_passes_the_gate(chain, tmp_path) -> None:
    first = chain["runs"][0]
    bare = _copy(first, tmp_path / "bare")
    (bare / "judge" / cli.O32_FILE).unlink()
    with pytest.raises(cli.WcRunError, match="no decision O32"):
        cli.pilot_approval([bare / cli.PLAN_FILE])

    edited = _copy(first, tmp_path / "edited")
    path = edited / "judge" / cli.O32_FILE
    record = json.loads(path.read_text(encoding="utf-8"))
    record["sites"][SITE]["drops"] = {}
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(cli.WcRunError, match="not built on the recorded decision O32"):
        cli.pilot_approval([edited / cli.PLAN_FILE])

    out = _copy(first, tmp_path / "out")
    path = out / "judge" / cli.O32_FILE
    record = json.loads(path.read_text(encoding="utf-8"))
    record["excluded"] = {SITE: cli.O32_INCOHERENT}
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(cli.WcRunError, match="decision O32 leaves it out"):
        cli.pilot_approval([out / cli.PLAN_FILE])

    verdict = _copy(first, tmp_path / "verdict")
    path = verdict / "judge" / "RESULT.json"
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(cli.WcRunError, match="not the judge's verdict as imported"):
        cli.pilot_approval([verdict / cli.PLAN_FILE])


def test_the_writer_refuses_an_outcome_no_judge_read(chain) -> None:
    (outcome,) = _planned(chain["plans"][1]).values()
    evidence = {k: v for k, v in outcome["evidence"].items() if k != WC4.JUDGE_KEY}
    problems = WC4.evidence_problems(evidence, outcome["description"], outcome["raw_data"])
    assert WC4.UNJUDGED in problems
    old = json.loads(json.dumps(outcome["evidence"]))
    old["judge"]["judged_sha256"] = "0" * 64
    problems = WC4.evidence_problems(old, outcome["description"], outcome["raw_data"])
    assert "the judge was not shown the text the verification left (O32)" in problems
    march = {**outcome["evidence"], "decision": WC4.EVIDENCE_DECISION_WN}
    problems = WC4.evidence_problems(march, outcome["description"], outcome["raw_data"])
    assert "the judge record names O32, the evidence is no text of that decision" in problems


def test_a_text_the_judge_calls_incoherent_goes_to_the_repair_after_it(tmp_path) -> None:
    run = OX.write(tmp_path, "wn-b", {SITE: _draft(SITE), BLANK: _draft(BLANK)})
    OX.verify(tmp_path, run, _all_good)
    cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    with pytest.raises(cli.WcRunError, match="no decision O32 is recorded"):
        cli.cmd_revise_export(
            tmp_path / "runs/x", tmp_path / "hx", sources=[run], after=R.JUDGE, batch_size=5
        )
    result = OX.judge(
        tmp_path,
        run,
        lambda s, k, d: (
            OX.judged(s, k, {1: "WRONG"}, without=False) if s == SITE else OX.judged(s, k)
        ),
    )
    # the judge objected and still "passes": what it objects to is taken out, not measured
    assert result["passed"] and result["thresholds"] is None and result["measured"]["wrong"] == 1
    with pytest.raises(cli.WcRunError, match="no decision O32"):
        cli.pilot_approval([run / cli.PLAN_FILE])
    dry = cli.cmd_judge_drops(run, apply=False)
    assert not dry["applied"] and not (run / "judge" / cli.O32_FILE).exists()
    done = cli.cmd_judge_drops(run, apply=True)
    # sentence 1 was the one that names the site
    assert [(e["site_id"], e["why"]) for e in done["excluded"]] == [
        (SITE, "no-sentence-names-the-site")
    ]
    with pytest.raises(cli.WcRunError, match="recorded for this run once"):
        cli.cmd_judge_drops(run, apply=True)
    with pytest.raises(cli.WcRunError, match="never imported again"):
        cli.cmd_judge_import(run, tmp_path / "handoff/wn-b-j", client=FX.FakeClient(OX.PAGES))
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    assert built["not_planned"] == {"no-sentence-names-the-site": [SITE]}
    assert set(_planned(run / cli.PLAN_FILE)) == {BLANK}
    again = tmp_path / "runs/wn-b-r"
    cli.cmd_revise_export(
        again, tmp_path / "handoff/wn-b-r", sources=[run], after=R.JUDGE, batch_size=5
    )
    (entry,) = read_jsonl(again / cli.SITES_FILE)
    assert [(o["n"], o["verdict"], o["by"]) for o in entry["repair"]["objections"]] == [
        (1, "WRONG", "the judge"), (None, R.INCOHERENT, "the judge"),
    ]  # fmt: skip
    assert [a["stage"] for a in entry["lineage"]] == ["write", "verify", "judge"]
    (line,) = OH.manifest(tmp_path / "handoff/wn-b-r")
    prompt = (tmp_path / "handoff/wn-b-r" / line["prompt_path"]).read_text(encoding="utf-8")
    assert "the judge of the finished text read it" in prompt
    assert "S1: WRONG (a source contradicts or disputes it), says the judge" in prompt
    assert "The text as a whole: INCOHERENT" in prompt


def test_a_sentence_whose_quote_is_on_no_page_is_an_objection_too(tmp_path) -> None:
    bad = [*OX.four()[:3], OX.sentence("Bronze tools lay below the western apse.", OX.Q_NOWHERE)]
    run = OX.write(tmp_path, "wn-c", {SITE: OX.draft(SITE, *bad)})
    OX.verify(tmp_path, run, _all_good)
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    assert built["not_planned"] == {cli.O32_TO_REPAIR: [SITE]}
    with pytest.raises(cli.WcRunError, match="the judge has nothing to read"):
        cli.cmd_judge_export(run, tmp_path / "hj", batch_size=5)
    out = cli.cmd_revise_export(
        tmp_path / "runs/r", tmp_path / "hr", sources=[run], after=R.VERIFY, batch_size=5
    )
    assert out["objections"] == {R.QUOTE_NOT_FOUND: 1} and out["from"] == {"wn-c": 1}


def test_an_agent_that_had_the_text_before_neither_verifies_nor_judges_its_repair(tmp_path) -> None:
    run = OX.write(tmp_path, "wn-d", {SITE: _draft(SITE)})
    OX.verify(tmp_path, run, lambda s, k: OX.verdicts(s, k, {2: ("WRONG", None)}))
    again = OX.revise(tmp_path, "wn-d-r", [run], R.VERIFY, {SITE: OX.repair(SITE, REVISED)})
    handoff = tmp_path / "handoff" / "again"
    cli.cmd_verify_export(again, handoff, batch_size=5)
    (line,) = OH.manifest(handoff)
    # the verifier of the first draft takes the repair under the name it had there
    OH.write_answer(
        handoff, model=OX.MODEL, batch_id=line["batch_id"], stage=line["stage"],
        label=SITE, text=OX.verdicts(SITE, 4),
        answered_by=f"{cli.ROLE_VERIFY}:{cli._run_agent(run, cli.ROLE_VERIFY, 'verify-0001')}",
        now=lambda: OX.AT,
    )  # fmt: skip
    with pytest.raises(cli.WcRunError, match="checked or verified this site before"):
        cli.cmd_verify_import(again, handoff, client=FX.FakeClient(OX.PAGES), pace=0.0)


# ------------------------------------------------------------------------------ the export and briefs
def test_a_wn_run_is_exported_under_the_second_contract(tmp_path) -> None:
    run = OX.write(tmp_path, "wn-e", {SITE: _draft(SITE)})
    assert cli.run_contract(run) == 2
    handoff = tmp_path / "handoff/wn-e-w"
    brief = cli.brief(run, handoff, "wn-0001")
    assert "opus-wn-e-wn-0001" in brief and "search for what disagrees" in brief
    assert "claude-opus-5-6" in brief and "{" not in re.sub(r"\{\"|\{\{|\"\}|\}\}", "", brief[:400])
    with pytest.raises(cli.WcRunError, match="never a sample"):
        OX.verify(tmp_path, run, _all_good)
        cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
        cli.cmd_judge_export(run, tmp_path / "hj", batch_size=5, sample=1, seed=1)
    text = OX.draft(SITE, OX.sentence(OX.S1, OX.Q_SITE), OX.sentence(OX.S2, OX.Q_DATE))
    ok, report = cli.check_answer(run, handoff, "wn-0001", SITE, text, fetch_pages=False)
    assert not ok and "on one witness" in report
    client = FX.FakeClient(OX.PAGES)
    ok, report = cli.check_answer(
        run, handoff, "wn-0001", SITE, _draft(SITE), client=client, pace=0
    )
    assert ok and "S2 KEEP: counts" in report and "NOT CLEAN" not in report


def test_the_briefs_of_the_other_rounds_name_the_run(chain) -> None:
    root = chain["root"]
    first, repaired, _ = chain["runs"]
    texts = {
        "repairer": cli.brief(repaired, root / "handoff/wn-a-r1-r", "rv-0001"),
        "verify": cli.verify_brief(first, root / "handoff/wn-a-v", "verify-0001"),
        "judge": cli.judge_brief(first, root / "handoff/wn-a-j", "judge-0001"),
    }
    assert "repairer rv-0001" in texts["repairer"]
    assert "--stage revise" in texts["repairer"]
    assert "opus-wn-a-r1-rv-0001" in texts["repairer"]
    assert "opus-wn-a-verify-0001" in texts["verify"]
    assert "opus-wn-a-judge-0001" in texts["judge"]


# ------------------------------------------------------------------------------ the leads
def test_the_leads_carry_the_last_text_and_the_findings(chain, tmp_path) -> None:
    run = tmp_path / "new"
    run.mkdir()
    cli.cmd_read(run, runner=FX.ReadRunner([WX.wn_row(s) for s in (SITE, BLANK, EMPTY)]))
    findings = tmp_path / "findings.jsonl"
    findings.write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in (
                # a row as `site_review/run.py findings --out` writes it
                {"site_id": EMPTY, "name": "x", "round": 1, "at": "2026-12-22", "aspect": "period",
                 "status": "wrong", "coherent": None, "detail": "the linked article is older",
                 "findings": [{"status": "wrong", "proposed": -3700, "quote": "around 3700"}]},
                {"site_id": SITE, "aspect": "period", "status": "ok"},
            )
        ),
        encoding="utf-8",
    )  # fmt: skip
    out = tmp_path / "LEADS.jsonl"
    made = cli.cmd_leads(run, [chain["root"] / "runs"], out, findings=findings)
    assert (made["sites"], made["old_texts"], made["with_findings"]) == (3, 2, 1)
    handoff = tmp_path / "h"
    cli.cmd_export(
        run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None, wn=True,
        leads=out,
    )  # fmt: skip
    prompts = {
        line["label"]: (handoff / line["prompt_path"]).read_text(encoding="utf-8")
        for line in OH.manifest(handoff)
    }
    assert "NO evidence" in prompts[SITE] and OX.S4 in prompts[SITE]
    assert "an earlier check removed it: judge-unsupported" in prompts[SITE]
    assert f'quote on record: "{OX.Q_SITE["quote"]}"' in prompts[SITE]
    assert (
        "- period is wrong (detail: the linked article is older)\n"
        "    proposed: -3700; quote: around 3700; status: wrong\n"
    ) in prompts[EMPTY]
    record = json.loads((run / cli.POPULATION_FILE).read_text(encoding="utf-8"))
    assert record["leads"]["sites"] == 3


def test_a_text_other_than_the_live_one_is_no_lead(chain) -> None:
    finals = [run / cli.FINAL_FILE for run in chain["runs"]]
    assert L.last_texts(finals, {SITE: "Another text."}) == {}
    live = json.loads((chain["plans"][0]).read_text(encoding="utf-8").splitlines()[0])
    text = live["outcomes"][0]["description"]
    assert L.last_texts(finals, {SITE: text})[SITE]["run"] == "wn-a"


def test_leads_go_only_with_the_writer(tmp_path) -> None:
    with pytest.raises(cli.WcRunError, match="it goes with --wn"):
        cli.cmd_export(
            tmp_path, tmp_path / "h", batch_size=5, exclude=None, after=[], pilot=None,
            seed=None, leads=tmp_path / "l",
        )  # fmt: skip
    path = tmp_path / "l"
    path.write_text(json.dumps({"site_id": SITE}) + "\n", encoding="utf-8")
    with pytest.raises(L.LeadsError, match="carries"):
        L.read_leads(path, {SITE})


# ------------------------------------------------------------------------------ the command line
def test_the_command_line_knows_the_new_commands() -> None:
    parse = cli.build_parser().parse_args
    args = parse(["revise-export", "--run-dir", "R2", "--handoff", "H", "--from", "A", "--from",
                  "B", "--after", "verify"])  # fmt: skip
    assert args.sources == [Path("A"), Path("B")] and args.after == "verify"
    args = parse(["leads", "--run-dir", "R", "--runs-root", "D", "--findings", "F", "--out", "O"])
    assert args.runs_root == [Path("D")] and args.findings == Path("F")
    assert parse(["export", "--run-dir", "R", "--handoff", "H", "--wn", "--leads", "O"]).leads
    with pytest.raises(SystemExit):
        parse(["revise-export", "--run-dir", "R", "--handoff", "H", "--from", "A", "--after", "x"])


def test_the_commands_run_end_to_end_by_main(chain, tmp_path, capsys) -> None:
    out = tmp_path / "L.jsonl"
    root = chain["root"] / "runs"
    argv = ["leads", "--run-dir", str(root / "wn-a"), "--runs-root", str(root), "--out", str(out)]
    assert cli.main(argv) == 0 and out.exists()
    argv = ["judge-drops", "--run-dir", str(root / "wn-a")]
    assert cli.main(argv) == 1 and "recorded for this run once" in capsys.readouterr().err
    argv = ["revise-export", "--run-dir", str(tmp_path / "r"), "--handoff", str(tmp_path / "h"),
            "--from", str(root / "wn-a"), "--after", "verify"]  # fmt: skip
    assert cli.main(argv) == 1 and "went to a repair already" in capsys.readouterr().err
