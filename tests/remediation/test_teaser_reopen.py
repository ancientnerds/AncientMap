"""Lane WB in the campaign of 2026-12-21 (decisions O31, O35, D5, D47, D53; `teaser/run.py`).

What a card run is told of a site's earlier cards (the site review's findings on the live card, the
cards earlier runs refused), the sites it may not take (`--hold`), the version of shorts-v1 that keeps
no unproven claim, and the truth check of live cards no new card can replace (contract truth-v1).
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from mechanical import teaser as W  # noqa: E402
from teaser import prompts as P  # noqa: E402
from teaser import prompts_shorts as PS  # noqa: E402
from teaser import run as R  # noqa: E402

from pipeline.utils import card_provenance as CP  # noqa: E402
from tests.remediation import shorts_cases as S  # noqa: E402
from tests.remediation import teaser_cases as T  # noqa: E402
from tests.remediation.test_teaser_d131 import (  # noqa: E402
    REASON,
    current_row,
    redo_file,
    rewrite_json,
)
from tests.remediation.test_teaser_shorts_run import (  # noqa: E402
    HUACA,
    MP,
    PAGE,
    chain,
    check_json,
    judge_client,
    make_run,
    passes,
    production_row,
    put,
    rates,
    sid,
    step,
    variants_json,
    verifies,
    writes,
)

LIVE = S.BY_NAME[MP]["live_card"]
WRONG_CLAIM = "about 104 caves and rock shelters"
UNCLEAR_CLAIM = "interpreted largely as yanaconas"
QUOTE = "the burial caves lie well below the ridge"
HEDGED = "perhaps as many as 104 caves"


def claim_row(claim: str, status: str = "ok", **over: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {"claim": claim, "status": status}
    if status == "wrong":
        fields.update(why="contradicted", quote=QUOTE, detail="The caves lie lower.")
    if status == "unclear":
        fields.update(why="not_in_source", searched=["yanaconas"], detail="No source says so.")
    return {**fields, **over}


def review_row(
    name: str = MP,
    claims: list[dict[str, Any]] | None = None,
    *,
    status: str = "wrong",
    number: int = 1,
    card: str | None = None,
) -> dict[str, Any]:
    """One row of the site review's `REVIEW.jsonl`, as `site_review/run.py import` writes it."""
    entry: dict[str, Any] = {"status": status}
    if status != "missing":
        entry["claims"] = claims or [
            claim_row(WRONG_CLAIM, "wrong"),
            claim_row(UNCLEAR_CLAIM, "unclear"),
            claim_row("the Inca elite"),
        ]
    return {
        "site_id": sid(name),
        "name": name,
        "round": number,
        "batch_id": "review-001",
        "at": "2026-12-21T22:00:00+00:00",
        "by": "site_reviewer:review-001",
        "card": S.BY_NAME[name]["live_card"] if card is None else card,
        "aspects": {"identity": {"status": "ok"}, "card": entry},
        "needs_web": [],
    }


def review_file(tmp_path: Path, *rows: dict[str, Any]) -> Path:
    path = tmp_path / "REVIEW.jsonl"
    R.write_jsonl(path, rows or (review_row(),))
    return path


def reader(rows: list[dict[str, Any]]) -> Any:
    export = T.tagged({"site": rows})

    def read(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(export, encoding="utf-8", newline="\n")

    return read


def lines(tmp_path: Path, name: str, *rows: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def select(tmp_path: Path, rows: list[dict[str, Any]], **over: Any) -> Path:
    run = tmp_path / "runs" / "wb-shorts-b1"
    given: dict[str, Any] = {
        "sites_file": lines(tmp_path, "SITES.txt", *(r["site_id"] for r in rows)),
        "pilot": None,
        "exclude": [],
        "contract": R.SHORTS,
    }
    R.select(run, read=reader(rows), **{**given, **over})
    return run


def run_record(run: Path) -> dict[str, Any]:
    return json.loads((run / "RUN.json").read_text(encoding="utf-8"))


def listed(run: Path) -> dict[str, dict[str, Any]]:
    return {row["site_id"]: row for row in R.read_jsonl(run / "LISTED.jsonl")}


def prompt_of(run: Path, tmp_path: Path, stage: str, name: str = MP) -> str:
    handoff = tmp_path / f"handoff-{stage}"
    if not handoff.exists():
        R.export_stage(run, stage, handoff)
    line = next(m for m in OH.manifest(handoff) if m["label"] == sid(name))
    return (handoff / line["prompt_path"]).read_text(encoding="utf-8")


# ------------------------------------------------------------------------------ the findings
class TestTheReviewsFindings:
    def test_the_writer_sees_the_live_card_and_the_findings(self, tmp_path: Path) -> None:
        rows = [production_row(MP), production_row(HUACA)]
        run = select(tmp_path, rows, findings_file=review_file(tmp_path))
        site = R.bases(run)[sid(MP)]
        ((card, reasons),) = site.redo
        assert card == LIVE and site.refuted == (WRONG_CLAIM,)
        assert WRONG_CLAIM in reasons[0] and QUOTE in reasons[0] and "wrong" in reasons[0]
        assert UNCLEAR_CLAIM in reasons[1] and "could not confirm" in reasons[1]
        assert len(reasons) == 2 and all("Do not repeat it." in reason for reason in reasons)
        assert prompt_of(run, tmp_path, "write") == PS.rewrite_prompt(
            site, (P.Finding(LIVE, reasons),)
        )
        other = R.bases(run)[sid(HUACA)]
        assert prompt_of(run, tmp_path, "write", HUACA) == PS.writer_prompt(other)
        record = run_record(run)["findings"]
        assert (record["sites"], record["not_live"]) == (1, [])
        assert record["sha256"] == CP.text_sha256(
            (tmp_path / "REVIEW.jsonl").read_text(encoding="utf-8")
        )

    def test_a_current_card_with_a_finding_is_asked_again(self, tmp_path: Path) -> None:
        run = select(tmp_path, [current_row(MP)], findings_file=review_file(tmp_path))
        assert list(R.bases(run)) == [sid(MP)]

    def test_a_current_card_with_a_finding_outside_the_sites_file_is_not(
        self, tmp_path: Path
    ) -> None:
        run = select(
            tmp_path,
            [current_row(MP), production_row(HUACA)],
            sites_file=lines(tmp_path, "ONE.txt", sid(HUACA)),
            findings_file=review_file(tmp_path),
        )
        assert listed(run)[sid(MP)]["reason"] == R.NOT_LISTED

    def test_a_site_asked_before_is_asked_again_only_with_a_finding(self, tmp_path: Path) -> None:
        rows = [production_row(MP), production_row(HUACA)]
        earlier = make_run(tmp_path / "earlier", [MP, HUACA])
        run = select(tmp_path, rows, findings_file=review_file(tmp_path), exclude=[earlier])
        assert list(R.bases(run)) == [sid(MP)]
        assert listed(run)[sid(HUACA)]["reason"] == R.ASKED_BEFORE

    def test_a_finding_on_a_card_that_is_no_longer_live_is_dropped_and_named(
        self, tmp_path: Path
    ) -> None:
        path = review_file(tmp_path, review_row(card="An older card."))
        run = select(tmp_path, [production_row(MP)], findings_file=path)
        assert R.bases(run)[sid(MP)].redo == () and R.bases(run)[sid(MP)].refuted == ()
        assert run_record(run)["findings"]["not_live"] == [sid(MP)]
        assert run_record(run)["findings"]["sites"] == 0

    def test_the_latest_round_of_a_site_counts(self, tmp_path: Path) -> None:
        fine = review_row(claims=[claim_row(LIVE)], status="ok", number=2)
        assert R.read_review(review_file(tmp_path, fine, review_row())) == {}
        missing = review_row(HUACA, status="missing")
        assert set(R.read_review(review_file(tmp_path, review_row(), missing))) == {sid(MP)}

    def test_findings_are_of_shorts_v1(self, tmp_path: Path) -> None:
        with pytest.raises(R.RunError, match="--contract shorts-v1"):
            select(
                tmp_path,
                [production_row(MP)],
                findings_file=review_file(tmp_path),
                contract=R.V1,
            )


def draft_of(claim: str) -> str:
    """A writer's answer whose first card says `claim` word for word."""
    answer = json.loads(variants_json(MP))
    answer["variants"][0]["card"] = (
        f"At this Inca citadel, {claim} held bones. Its central buildings are made of precisely "
        "shaped stone blocks, fitted together without any mortar at all."
    )
    return json.dumps(answer)


class TestAWrongClaimDoesNotComeBack:
    def test_the_same_words_are_a_mechanical_problem(self, tmp_path: Path) -> None:
        run = select(tmp_path, [production_row(MP)], findings_file=review_file(tmp_path))
        step(run, tmp_path, "write", {sid(MP): draft_of("About 104 caves  and rock shelters")})
        variants = R.stage_records(run)["write"][sid(MP)]["variants"]
        assert any("refuted" in p and WRONG_CLAIM in p for p in variants[0]["problems"])
        assert not any("refuted" in p for v in variants[1:] for p in v["problems"])

    def test_an_unclear_claim_is_a_reason_and_no_ban(self, tmp_path: Path) -> None:
        path = review_file(
            tmp_path, review_row(claims=[claim_row(WRONG_CLAIM, "unclear")], status="unclear")
        )
        run = select(tmp_path, [production_row(MP)], findings_file=path)
        site = R.bases(run)[sid(MP)]
        assert site.refuted == () and len(site.redo) == 1

    @pytest.mark.parametrize(
        ("status", "why"),
        [("wrong", "hedge_lost"), ("unclear", "hedge_lost"), ("wrong", "misleading")],
    )
    def test_an_overstated_claim_may_come_back_with_the_sources_hedge(
        self, tmp_path: Path, status: str, why: str
    ) -> None:
        """The repair of a lost hedge keeps the claim's words, so no rule may refuse the words."""
        lost = claim_row(WRONG_CLAIM, status, why=why, quote=HEDGED, detail="It is an estimate.")
        path = review_file(tmp_path, review_row(claims=[lost], status=status))
        run = select(tmp_path, [production_row(MP), production_row(HUACA)], findings_file=path)
        site = R.bases(run)[sid(MP)]
        assert site.refuted == () and site.overstated == ((WRONG_CLAIM, HEDGED),)
        ((_, (reason,)),) = site.redo
        assert HEDGED in reason and "settled fact" in reason and "Do not repeat it" not in reason
        hedged = json.loads(variants_json(MP))
        hedged["variants"][0]["card"] = (
            "Bones found here show that most people living in this Inca citadel were immigrants. "
            f"Perhaps {WRONG_CLAIM} held burials around its precisely shaped stone blocks."
        )
        hedged["variants"][0].update(basis=["S2", "S3", "S5"], reserve=["S4"])
        answer = {sid(MP): json.dumps(hedged), sid(HUACA): variants_json(HUACA)}
        step(run, tmp_path, "write", answer)
        assert reason in prompt_of(run, tmp_path, "write")
        assert R.stage_records(run)["write"][sid(MP)]["variants"][0]["problems"] == []
        step(run, tmp_path, "rate", rates(run, [MP, HUACA]))
        told = prompt_of(run, tmp_path, "check")
        assert "KNOWN WRONG" not in told
        assert (
            PS.overstated_block(site) in told
            and f'- {WRONG_CLAIM} (the source: "{HEDGED}")' in told
        )
        assert "SAY MORE THAN THEIR SOURCE" not in prompt_of(run, tmp_path, "check", HUACA)

    def test_the_rewrite_after_a_failed_verification_is_told_of_an_overstated_claim(
        self, tmp_path: Path
    ) -> None:
        lost = claim_row(WRONG_CLAIM, "wrong", why="hedge_lost", quote=HEDGED)
        path = review_file(tmp_path, review_row(claims=[lost]))
        run = select(tmp_path, [production_row(MP)], findings_file=path)
        to_verify(run, tmp_path, ONE_UNPROVEN)
        prompt = prompt_of(run, tmp_path, "rewrite-v")
        assert "SAY MORE THAN THEIR SOURCE" in prompt and "KNOWN WRONG" not in prompt
        assert f'- {WRONG_CLAIM} (the source: "{HEDGED}")\n' in prompt

    def test_a_claim_about_another_place_is_banned(self, tmp_path: Path) -> None:
        other = claim_row(WRONG_CLAIM, "wrong", why="other_place")
        path = review_file(tmp_path, review_row(claims=[other]))
        site = R.bases(select(tmp_path, [production_row(MP)], findings_file=path))[sid(MP)]
        assert site.refuted == (WRONG_CLAIM,) and site.overstated == ()

    def test_whole_words_only(self) -> None:
        assert R.SV.states_claim("It is the OLDEST fort in\nWales.", "the oldest fort")
        assert not R.SV.states_claim("It is the oldest fortress.", "the oldest fort.")

    def test_the_checker_is_told_of_it_and_only_for_that_site(self, tmp_path: Path) -> None:
        rows = [production_row(MP), production_row(HUACA)]
        run = select(tmp_path, rows, findings_file=review_file(tmp_path))
        step(run, tmp_path, "write", writes([MP, HUACA]))
        step(run, tmp_path, "rate", rates(run, [MP, HUACA]))
        told = prompt_of(run, tmp_path, "check")
        assert "KNOWN WRONG CLAIMS" in told and f"- {WRONG_CLAIM}\n" in told
        assert UNCLEAR_CLAIM not in told.split("KNOWN WRONG CLAIMS")[1].split("YOUR TASK")[0]
        assert "KNOWN WRONG" not in prompt_of(run, tmp_path, "check", HUACA)

    def test_the_rewrite_after_a_failed_verification_is_told_too(self, tmp_path: Path) -> None:
        run = select(tmp_path, [production_row(MP)], findings_file=review_file(tmp_path))
        step(run, tmp_path, "write", writes([MP]))
        step(run, tmp_path, "rate", rates(run, [MP]))
        step(run, tmp_path, "check", passes([MP]))
        step(run, tmp_path, "verify", {sid(MP): ONE_UNPROVEN})
        prompt = prompt_of(run, tmp_path, "rewrite-v")
        assert "KNOWN WRONG - a review of the site's earlier card" in prompt
        assert f"- {WRONG_CLAIM}\n" in prompt


# ------------------------------------------------------------------------------ the refused drafts
def refused_run(tmp_path: Path, *, judge: str) -> Path:
    """A finished run of Machu Picchu whose accepted card the judge answered with `judge`."""
    base = tmp_path / "refused"
    run = make_run(base, [MP])
    chain(run, base, [MP])
    R.outcomes(run)
    handoff = base / "handoff-judge"
    R.export_judge(run, handoff)
    put(handoff, "judge", "judge-001", sid(MP), judge, "pilot_judge")
    R.import_judge(run, client=judge_client(), pace=0)
    return run


ONE_UNPROVEN = T.judge_answer(
    T.judged_claim(), T.judged_claim("UNVERIFIABLE", None, None, "built by immigrants")
)
#: The machine finds this quote on `PAGE`: a proven contradiction.
CONTRADICTS = T.judge_answer(
    T.judged_claim(), T.judged_claim("CONTRADICTED", claim="it lies at 2,430 metres")
)


class TestTheRefusedDrafts:
    def test_a_card_the_judge_refused_comes_back_with_the_judges_findings(
        self, tmp_path: Path
    ) -> None:
        refused = refused_run(tmp_path, judge=CONTRADICTS)
        run = select(tmp_path, [production_row(MP)], refused=[refused], exclude=[refused])
        ((card, reasons),) = R.bases(run)[sid(MP)].redo
        assert card == R.read_outcomes(refused)[0]["card"]
        assert reasons == (
            "The web check contradicts: it lies at 2,430 metres (https://example.org/skara-brae: "
            '"occupied from roughly 3180 BC to around 2500 BC")',
        )
        assert run_record(run)["refused_runs"] == [refused.as_posix()]

    def test_a_card_the_judge_cleared_is_no_refusal(self, tmp_path: Path) -> None:
        assert R.refused_drafts(refused_run(tmp_path, judge=T.judge_answer())) == {}

    def test_a_failed_chain_gives_its_last_card(self, tmp_path: Path) -> None:
        base = tmp_path / "failed"
        run = make_run(base, [MP])
        for n in ("", "1", "2"):
            step(run, base, "write" if not n else f"rewrite{n}", writes([MP]))
            stage = "write" if not n else f"rewrite{n}"
            step(run, base, f"rate{n}", rates(run, [MP], stage))
            step(run, base, f"check{n}", {sid(MP): check_json("FAIL")})
        R.outcomes(run)
        last = R.read_outcomes(run)[0]["findings"][-1]
        assert R.refused_drafts(run)[sid(MP)].draft == last and last["reasons"]

    def test_a_site_another_excluded_run_asks_now_is_not_asked_twice(self, tmp_path: Path) -> None:
        """A refused draft lifts the exclusion by the run that refused it, by no other."""
        refused = refused_run(tmp_path, judge=CONTRADICTS)
        running = make_run(tmp_path / "running", [MP])
        rows = [production_row(MP), production_row(HUACA)]
        run = select(tmp_path, rows, refused=[refused], exclude=[refused, running])
        assert list(R.bases(run)) == [sid(HUACA)]
        assert listed(run)[sid(MP)]["reason"] == R.ASKED_BEFORE

    def test_a_run_named_twice_is_refused(self, tmp_path: Path) -> None:
        refused = refused_run(tmp_path, judge=CONTRADICTS)
        with pytest.raises(R.RunError, match="named twice"):
            select(
                tmp_path,
                [production_row(MP)],
                refused=[refused, refused / "." / ".." / refused.name],
            )

    def test_a_run_whose_judge_did_not_answer_is_refused(self, tmp_path: Path) -> None:
        run = make_run(tmp_path, [MP])
        chain(run, tmp_path, [MP])
        R.outcomes(run)
        with pytest.raises(R.RunError, match="finish its judge round first"):
            R.refused_drafts(run)

    def test_the_owners_and_the_reviews_findings_stand_before_the_draft(
        self, tmp_path: Path
    ) -> None:
        refused = refused_run(tmp_path, judge=ONE_UNPROVEN)
        run = select(
            tmp_path,
            [current_row(MP)],
            refused=[refused],
            findings_file=review_file(tmp_path),
            redo_file=redo_file(tmp_path, MP),
        )
        redo = R.bases(run)[sid(MP)].redo
        assert [card for card, _ in redo[:2]] == [LIVE, LIVE] and len(redo) == 3
        assert redo[0][1] == (REASON,) and WRONG_CLAIM in redo[1][1][0]
        assert redo[2][1] == ("The web check could not prove: built by immigrants",)

    def test_a_run_of_another_contract_has_no_drafts(self, tmp_path: Path) -> None:
        run = make_run(tmp_path, [MP], contract=R.V1)
        with pytest.raises(R.RunError, match="not shorts-v1"):
            R.refused_drafts(run)


class TestARunThatRecordedItsOneFinding:
    def test_the_object_of_the_d132_run_is_read_as_before(self, tmp_path: Path) -> None:
        run = select(tmp_path, [production_row(MP)])
        rows = R.read_jsonl(run / "SITES.jsonl")
        rows[0]["redo"] = {"card": LIVE, "reasons": [REASON]}
        record = run_record(run)
        record["sites_sha256"] = R.write_jsonl(run / "SITES.jsonl", rows)
        R.write_json(run / "RUN.json", record)
        site = R.bases(run)[sid(MP)]
        assert site.redo == ((LIVE, (REASON,)),) and site.refuted == ()


# ------------------------------------------------------------------------------ the hold
class TestTheHold:
    def test_a_held_site_is_listed_with_the_reason(self, tmp_path: Path) -> None:
        hold = lines(tmp_path, "identity-open.txt", f"{sid(MP)} the article is the modern town")
        rows = [production_row(MP), production_row(HUACA)]
        run = select(tmp_path, rows, hold_files=[hold])
        assert list(R.bases(run)) == [sid(HUACA)]
        entry = listed(run)[sid(MP)]
        assert entry["reason"] == R.HELD
        assert entry["detail"] == "the article is the modern town (identity-open.txt)"
        record = run_record(run)
        assert record["listed"] == {"held": 1}
        assert record["hold"][0]["file"].endswith("identity-open.txt")

    def test_a_line_without_a_reason_is_held_for_what_the_file_says(self, tmp_path: Path) -> None:
        one = lines(tmp_path, "text-being-replaced.txt", sid(MP), "")
        two = lines(tmp_path, "identity-open.txt", f"{sid(MP)}  namesake")
        assert R.read_holds([one, two]) == {
            sid(MP): "text-being-replaced.txt; namesake (identity-open.txt)"
        }

    def test_the_hold_wins_over_a_finding_and_a_redo(self, tmp_path: Path) -> None:
        run = select(
            tmp_path,
            [current_row(MP), production_row(HUACA)],
            findings_file=review_file(tmp_path),
            redo_file=redo_file(tmp_path, MP),
            hold_files=[lines(tmp_path, "hold.txt", sid(MP))],
        )
        assert listed(run)[sid(MP)]["reason"] == R.HELD

    def test_a_held_id_that_is_no_curated_site_is_refused(self, tmp_path: Path) -> None:
        hold = lines(tmp_path, "hold.txt", "0e000000-0000-4000-8000-0000000000ff")
        with pytest.raises(R.RunError, match="1 held site"):
            select(tmp_path, [production_row(MP)], hold_files=[hold])


# ------------------------------------------------------------------------------ zero unproven claims
def set_limit(run: Path, limit: int) -> None:
    record = run_record(run)
    record["limits"]["max_unproven_claims"] = limit
    R.write_json(run / "RUN.json", record)


def to_verify(run: Path, tmp_path: Path, answer: str) -> None:
    step(run, tmp_path, "write", writes([MP]))
    step(run, tmp_path, "rate", rates(run, [MP]))
    step(run, tmp_path, "check", passes([MP]))
    step(run, tmp_path, "verify", {sid(MP): answer})


class TestZeroUnprovenClaims:
    def test_a_new_run_records_the_limit_and_sends_the_card_to_the_rewrite(
        self, tmp_path: Path
    ) -> None:
        run = make_run(tmp_path, [MP])
        assert run_record(run)["limits"]["max_unproven_claims"] == 0
        assert R.spec_of(run) is R.SHORTS_SPEC and R.SHORTS_SPEC.max_unproven == 0
        to_verify(run, tmp_path, ONE_UNPROVEN)
        assert R.status(run)["states"] == {"due rewrite-v": 1}
        prompt = prompt_of(run, tmp_path, "rewrite-v")
        assert PS.UNPROVEN_RULES[0] in prompt and PS.UNPROVEN_RULES[1] not in prompt
        assert "- built by immigrants" in prompt

    def test_the_rewritten_card_may_keep_none_either(self, tmp_path: Path) -> None:
        run = make_run(tmp_path, [MP])
        to_verify(run, tmp_path, ONE_UNPROVEN)
        step(run, tmp_path, "rewrite-v", {sid(MP): rewrite_json([])})
        step(run, tmp_path, "check-v", passes([MP]))
        step(run, tmp_path, "verify2", {sid(MP): ONE_UNPROVEN})
        R.outcomes(run)
        row = R.read_outcomes(run)[0]
        assert (row["status"], row["reason"]) == (R.KEPT, R.UNPROVEN_AFTER_VERIFY)
        assert "at most 0 without" in (run / "OUTCOMES.md").read_text(encoding="utf-8")

    def test_a_run_that_recorded_one_keeps_its_rule_and_its_question(self, tmp_path: Path) -> None:
        run = make_run(tmp_path, [MP])
        set_limit(run, 1)
        assert R.spec_of(run).max_unproven == 1
        to_verify(run, tmp_path, ONE_UNPROVEN)
        assert R.status(run)["states"] == {"accepted": 1}
        two = make_run(tmp_path / "two", [MP])
        set_limit(two, 1)
        to_verify(
            two,
            tmp_path / "two",
            T.judge_answer(
                T.judged_claim(),
                *(T.judged_claim("UNVERIFIABLE", None, None, c) for c in ("one", "two")),
            ),
        )
        prompt = prompt_of(two, tmp_path / "two", "rewrite-v")
        assert PS.UNPROVEN_RULES[1] in prompt and PS.UNPROVEN_RULES[0] not in prompt

    def test_the_economy_keeps_the_runs_limit(self, tmp_path: Path) -> None:
        run = make_run(tmp_path, [MP])
        set_limit(run, 1)
        R.record_economy(run, "D131")
        spec = R.spec_of(run)
        assert spec.defect_stop and spec.max_unproven == 1


class TestTheHeritageNote:
    def test_every_web_agent_is_told_and_no_other(self, tmp_path: Path) -> None:
        run = make_run(tmp_path, [MP])
        step(run, tmp_path, "write", writes([MP]))
        step(run, tmp_path, "rate", rates(run, [MP]))
        step(run, tmp_path, "check", passes([MP]))
        prompt_of(run, tmp_path, "verify")
        assert "historicengland.org.uk" in R.HERITAGE_NOTE
        assert R.HERITAGE_NOTE in R.brief(run, tmp_path / "handoff-verify", "verify-001")
        assert R.HERITAGE_NOTE not in R.brief(run, tmp_path / "handoff-write", "write-001")


# ------------------------------------------------------------------------------ the truth check
def thin_row(name: str = MP, **over: Any) -> dict[str, Any]:
    """A March card on a sourced description too short for a new card."""
    text = "A short text."
    return {
        **production_row(name),
        "description": text,
        "provenance_desc_sha256": T.sha(text),
        **over,
    }


def seed(tmp_path: Path, rows: list[dict[str, Any]], **over: Any) -> Path:
    run = tmp_path / "runs" / "wb-truth-t1"
    sites = lines(tmp_path, "TRUTH.txt", *(row["site_id"] for row in rows))
    R.seed_truth(run, read=reader(rows), **{"sites_file": sites, **over})
    return run


def judge(run: Path, tmp_path: Path, stage: str, answers: dict[str, str]) -> dict[str, Any]:
    handoff = tmp_path / f"handoff-{stage}"
    exported = R.export_stage(run, stage, handoff)
    if not exported["questions"]:
        return exported
    for batch_id, members in R.read_rounds(run)[-1]["batches"].items():
        for site_id in members:
            put(handoff, stage, batch_id, site_id, answers[site_id], R.TRUTH_SPEC.roles[stage])
    return R.import_stage(run, stage, client=judge_client(), pace=0)


NO_QUOTE = T.judge_answer(
    T.judged_claim("CONTRADICTED", "a sentence that stands nowhere on the page", PAGE, "at 2,430 m")
)
DISPUTES = T.judge_answer(T.judged_claim("DISPUTED", claim="about 104 caves"))


def settled(run: Path, name: str = MP) -> dict[str, Any]:
    R.outcomes(run)
    return next(r for r in R.read_outcomes(run) if r["site_id"] == sid(name))


class TestWhichCardsAreTruthChecked:
    def test_only_a_card_no_new_card_can_replace(self, tmp_path: Path) -> None:
        other = {**production_row(HUACA)}
        empty = thin_row(S.SAMPLES[2]["name"], description=None)
        run = seed(tmp_path, [thin_row(), other, empty])
        written = R.stage_records(run)["write"]
        assert set(written) == {sid(MP), empty["site_id"]}
        assert written[sid(MP)]["irreplaceable"].startswith("thin description: 13 of 300")
        assert written[empty["site_id"]]["irreplaceable"].startswith("no-description")
        assert listed(run)[sid(HUACA)]["reason"] == R.REPLACEABLE
        assert run_record(run)["first_answer"] == {"site-review": 0, "truth-a": 2}

    def test_a_site_refused_twice_is_one_a_site_refused_once_is_not(self, tmp_path: Path) -> None:
        one = refused_run(tmp_path / "one", judge=CONTRADICTS)
        two = refused_run(tmp_path / "two", judge=ONE_UNPROVEN)
        with pytest.raises(R.RunError, match="no listed site has a card to truth-check"):
            seed(tmp_path / "a", [production_row(MP)], refused=[one])
        run = seed(tmp_path / "b", [production_row(MP)], refused=[one, two])
        assert R.stage_records(run)["write"][sid(MP)]["irreplaceable"] == (
            "2 card runs refused it on this description"
        )

    def test_a_refusal_of_a_replaced_description_does_not_count(self, tmp_path: Path) -> None:
        one = refused_run(tmp_path / "one", judge=CONTRADICTS)
        two = refused_run(tmp_path / "two", judge=ONE_UNPROVEN)
        row = production_row(MP)
        row["description"] += " Its walls were cleared in 1912."
        row["provenance_desc_sha256"] = T.sha(row["description"])
        with pytest.raises(R.RunError, match="no listed site has a card to truth-check"):
            seed(tmp_path, [row], refused=[one, two])

    def test_one_run_named_twice_is_no_second_refusal(self, tmp_path: Path) -> None:
        one = refused_run(tmp_path, judge=CONTRADICTS)
        with pytest.raises(R.RunError, match="named twice"):
            seed(tmp_path, [production_row(MP)], refused=[one, one])

    def test_a_retired_a_held_and_a_cardless_site_are_listed(self, tmp_path: Path) -> None:
        names = [s["name"] for s in S.SAMPLES[:4]]
        rows = [
            thin_row(names[0], scope_status="retired"),
            thin_row(names[1], card=None),
            thin_row(names[2]),
            thin_row(names[3]),
        ]
        hold = lines(tmp_path, "hold.txt", f"{rows[2]['site_id']} text being replaced")
        run = seed(tmp_path, rows, hold_files=[hold])
        assert [listed(run)[r["site_id"]]["reason"] for r in rows[:3]] == [
            R.RETIRED,
            R.NO_CARD_ROW,
            R.HELD,
        ]
        assert list(R.bases(run)) == [rows[3]["site_id"]]
        with pytest.raises(R.RunError, match="still due"):
            R.outcomes(run)

    def test_a_site_id_that_is_no_curated_site_is_refused(self, tmp_path: Path) -> None:
        sites = lines(tmp_path, "S.txt", "0e000000-0000-4000-8000-0000000000ff")
        with pytest.raises(R.RunError, match="1 listed site"):
            seed(tmp_path, [thin_row()], sites_file=sites)


class TestTheTruthCheck:
    def test_two_proven_contradictions_clear_the_card(self, tmp_path: Path) -> None:
        run = seed(tmp_path, [thin_row()])
        assert R.status(run)["states"] == {"due truth-a": 1}
        judge(run, tmp_path, "truth-a", {sid(MP): CONTRADICTS})
        assert R.status(run)["states"] == {"due truth-b": 1}
        judge(run, tmp_path, "truth-b", {sid(MP): CONTRADICTS})
        assert R.status(run)["states"] == {"cleared": 1}
        row = settled(run)
        assert (row["status"], row["reason"], row["card"]) == (
            R.CLEARED,
            R.TRUTH_CONTRADICTED,
            None,
        )
        assert row["seeded_card_sha256"] == T.sha(LIVE) and row["seeded_run"] is None
        assert [v["stage"] for v in row["verifications"]] == ["truth-a", "truth-b"]
        assert LIVE in (run / "OUTCOMES.md").read_text(encoding="utf-8")
        assert R.read_jsonl(run / "DESCRIPTION_DEFECTS.jsonl") == []

    @pytest.mark.parametrize(
        ("answer", "reason"),
        [
            (T.judge_answer(), R.TRUTH_NOT_CONTRADICTED),
            (ONE_UNPROVEN, R.TRUTH_NOT_CONTRADICTED),
            (DISPUTES, R.TRUTH_NOT_CONTRADICTED),
            (NO_QUOTE, R.TRUTH_NO_QUOTE),
        ],
    )
    def test_without_a_proven_first_contradiction_the_card_stays(
        self, tmp_path: Path, answer: str, reason: str
    ) -> None:
        run = seed(tmp_path, [thin_row()])
        judge(run, tmp_path, "truth-a", {sid(MP): answer})
        assert R.status(run)["states"] == {"kept": 1}
        assert judge(run, tmp_path, "truth-b", {})["questions"] == 0
        row = settled(run)
        assert (row["status"], row["reason"]) == (R.KEPT, reason)

    @pytest.mark.parametrize(
        ("answer", "reason"),
        [
            (T.judge_answer(), R.TRUTH_SECOND_DISAGREES),
            (ONE_UNPROVEN, R.TRUTH_SECOND_DISAGREES),
            (NO_QUOTE, R.TRUTH_SECOND_NO_QUOTE),
        ],
    )
    def test_without_a_proven_second_one_it_stays_too(
        self, tmp_path: Path, answer: str, reason: str
    ) -> None:
        run = seed(tmp_path, [thin_row()])
        judge(run, tmp_path, "truth-a", {sid(MP): CONTRADICTS})
        judge(run, tmp_path, "truth-b", {sid(MP): answer})
        row = settled(run)
        assert (row["status"], row["reason"]) == (R.KEPT, reason)
        assert any("contradicts" in r for f in row["findings"] for r in f["reasons"])

    def test_the_reviews_wrong_claim_is_the_first_answer(self, tmp_path: Path) -> None:
        run = seed(tmp_path, [thin_row()], findings_file=review_file(tmp_path))
        assert run_record(run)["first_answer"] == {"site-review": 1, "truth-a": 0}
        assert judge(run, tmp_path, "truth-a", {})["questions"] == 0
        assert R.status(run)["states"] == {"due truth-b": 1}
        judge(run, tmp_path, "truth-b", {sid(MP): CONTRADICTS})
        row = settled(run)
        assert row["status"] == R.CLEARED and row["review"]["claims"][0]["quote"] == QUOTE
        assert QUOTE in row["findings"][0]["reasons"][0]
        assert len(row["review"]["reasons"]) == 1  # an unclear claim is no contradiction

    def test_an_unclear_finding_or_one_on_an_older_card_is_no_first_answer(
        self, tmp_path: Path
    ) -> None:
        unclear = review_row(claims=[claim_row(WRONG_CLAIM, "unclear")], status="unclear")
        run = seed(tmp_path / "a", [thin_row()], findings_file=review_file(tmp_path, unclear))
        assert R.status(run)["states"] == {"due truth-a": 1}
        older = review_row(card="An older card.")
        run = seed(tmp_path / "b", [thin_row()], findings_file=review_file(tmp_path, older))
        assert R.status(run)["states"] == {"due truth-a": 1}
        assert run_record(run)["findings"]["not_live"] == [sid(MP)]

    def test_judge_b_sees_the_card_and_no_earlier_verdict(self, tmp_path: Path) -> None:
        run = seed(tmp_path, [thin_row()])
        judge(run, tmp_path, "truth-a", {sid(MP): CONTRADICTS})
        prompt = prompt_of(run, tmp_path, "truth-b")
        country = S.BY_NAME[MP]["country"]
        assert prompt == P.judge_prompt(MP, country, LIVE)
        brief = R.brief(run, tmp_path / "handoff-truth-b", "truth-b-001")
        for word in ("contradict", "second", "asked before", "first judge", "earlier verdict"):
            assert word not in brief.split("WEB RESEARCH")[0].lower()
        assert "pilot_judge" in brief and R.HERITAGE_NOTE in brief
        (job,) = R.agent_jobs(run, tmp_path / "handoff-truth-b")
        assert job["effort"] == RO.role("pilot_judge").effort and job["max_parallel"] == 12

    def test_a_nameless_card_is_asked_the_nameless_question(self, tmp_path: Path) -> None:
        text = "A short text."
        row = current_row(MP)
        row["description"], row["provenance_desc_sha256"] = text, T.sha(text)
        run = seed(tmp_path, [row])
        country = S.BY_NAME[MP]["country"]
        assert prompt_of(run, tmp_path, "truth-a") == PS.judge_prompt(MP, country, LIVE)
        judge_row = R.stage_records(run)["write"][sid(MP)]
        assert judge_row["seeded_run"] == "wb-shorts-wave-a1"

    def test_the_answers_are_checked_in_shape(self, tmp_path: Path) -> None:
        run = seed(tmp_path, [thin_row()])
        handoff = tmp_path / "handoff-truth-a"
        R.export_stage(run, "truth-a", handoff)
        ok = R.check_answer(run, handoff, "truth-a-001", sid(MP), T.judge_answer())
        bad = R.check_answer(run, handoff, "truth-a-001", sid(MP), '{"claims": []}')
        assert ok == {"ok": True, "problems": []} and not bad["ok"]

    def test_it_is_seeded_never_selected_and_has_no_judge_round(self, tmp_path: Path) -> None:
        with pytest.raises(R.RunError, match="not selected"):
            make_run(tmp_path, [MP], contract=R.TRUTH)
        run = seed(tmp_path, [thin_row()])
        with pytest.raises(R.RunError, match="selected already"):
            seed(tmp_path, [thin_row()])
        with pytest.raises(R.RunError, match="writes no card"):
            R.export_judge(run, tmp_path / "handoff-judge")

    def test_a_site_without_its_seeded_card_is_refused(self) -> None:
        records: dict[str, dict[str, Any]] = {stage: {} for stage in R.TRUTH_SPEC.stages}
        with pytest.raises(R.RunError, match="no seeded card"):
            R.progress("x", records, R.TRUTH_SPEC)


class TestTheClearOfATruthCheck:
    def test_the_planner_clears_the_card_it_judged_and_no_newer_one(self, tmp_path: Path) -> None:
        """The outcome goes through the write path of every clear (`card-clear-<reason>`), also for
        a site without a description."""
        run = seed(tmp_path, [thin_row(description=None)], findings_file=review_file(tmp_path))
        judge(run, tmp_path, "truth-b", {sid(MP): CONTRADICTS})
        row = settled(run)
        site = W.Live(
            site_id=sid(MP),
            name=MP,
            description=None,
            scope_status=None,
            raw_data="{}",
            has_card_row=True,
            card=LIVE,
        )
        decided = W.classify(row, site, {}, run.name)
        assert isinstance(decided, tuple) and decided[1] is not None
        assert decided[1].new_value is None and decided[1].rule == "card-clear-truth-contradicted"
        assert QUOTE in decided[1].evidence[0]["quote"]
        newer = W.classify(row, replace(site, card="A newer card."), {}, run.name)
        assert isinstance(newer, W.Verdict) and newer.reason == W.CARD_CHANGED


class TestTheCommandLine:
    def test_the_options_parse(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rows = [production_row(MP), thin_row(HUACA)]
        monkeypatch.setattr(R, "_read_production", lambda path, contract: reader(rows)(path))
        sites = str(lines(tmp_path, "S.txt", *(r["site_id"] for r in rows)))
        hold = str(lines(tmp_path, "hold.txt", f"{sid(HUACA)} text being replaced"))
        review = str(review_file(tmp_path))
        shorts, truth = str(tmp_path / "shorts"), str(tmp_path / "truth")
        common = ["--sites", sites, "--findings", review]
        assert R.main(["select", "--run", shorts, "--contract", "shorts-v1", *common,
                       "--hold", hold]) == 0  # fmt: skip
        assert R.main(["seed-truth", "--run", truth, *common]) == 0
        assert list(R.bases(Path(shorts))) == [sid(MP)]
        assert list(R.bases(Path(truth))) == [sid(HUACA)]
        capsys.readouterr()
        assert R.main(["status", "--run", truth]) == 0
        assert '"due truth-a": 1' in capsys.readouterr().out
