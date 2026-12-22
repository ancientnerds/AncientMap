"""The site review's picture findings through the re-check chain (campaign of 2026-12-21).

DB-less and offline, on the fixtures of `test_served_image.py`: which findings are asked again and
which only listed, what the two verdicts come to, the plan of a review run, the second round of an
unsettled picture, the closing rows, and the deletion of a planned run's candidate pictures.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from served_image import commons as C  # noqa: E402
from served_image import plan as PL  # noqa: E402
from served_image import precheck as PC  # noqa: E402
from served_image import recheck as RC  # noqa: E402
from served_image import review as RV  # noqa: E402
from served_image import run as RN  # noqa: E402
from served_image import state as ST  # noqa: E402
from served_image import vision as V  # noqa: E402

from tests.remediation import test_served_image as TS  # noqa: E402
from tests.remediation import test_served_image_recheck as TR  # noqa: E402

THASOS, HABU, BARE, HOTLINK, NOTHING = TS.THASOS, TS.HABU, TS.BARE, TS.HOTLINK, TS.NOTHING
ANSWERED = "2026-12-22T03:00:00+00:00"
RELIEF = "https://example.org/relief.jpg"
#: The owner's 2025 links of the fixture: Thasos's hero is his file, the relief his address.
OWNER = {
    THASOS: {"image": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Thasos.jpg"},
    HOTLINK: {"image": RELIEF},
    HABU: {"image": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Another.jpg"},
}


def _found(
    sid: str,
    picture_id: int | None,
    status: str,
    why: str | None,
    n: int = 1,
    identity: str = "ok",
    part: str = "article",
) -> dict:
    """One row of `REVIEW.jsonl`, with the keys this lane reads of it."""
    doubt = {"status": identity}
    if identity != "ok":
        doubt |= {"part": part, "detail": f"the {part} is of another place"}
    entry: dict[str, Any] = {"status": status}
    if why is not None:
        entry |= {"why": why, "seen": "a street with parked cars", "detail": "no ruin"}
    return {
        "site_id": sid,
        "round": n,
        "at": "2026-12-21T23:00:00+00:00",
        "by": "site_reviewer:r1-001",
        "model": "claude-opus-5-6",
        "picture_id": picture_id,
        "aspects": {"picture": entry, "identity": doubt},
    }


def _snapshot(hotlink: str = RELIEF) -> dict[str, dict[str, Any]]:
    shown = {sid: {"site_id": sid, "picture": {"url": None}} for sid in (THASOS, HABU, BARE)}
    nothing = {NOTHING: {"site_id": NOTHING, "picture": None}}
    return shown | nothing | {HOTLINK: {"site_id": HOTLINK, "picture": {"url": hotlink}}}


def _write_review(folder: Path, rows: list[dict[str, Any]], *reads: dict[str, Any]) -> Path:
    """The files of a site review as `site_review/run.py` leaves them: round n asked from read n."""
    folder.mkdir(exist_ok=True)
    (folder / "REVIEW.jsonl").write_text(ST.jsonl_text(rows), encoding="utf-8")
    rounds = []
    for n, read in enumerate(reads, start=1):
        name = f"SNAPSHOT-{n}.jsonl"
        (folder / name).write_text(ST.jsonl_text(read.values()), encoding="utf-8")
        rounds.append({"round": n, "snapshot": name})
    (folder / "ROUNDS.jsonl").write_text(ST.jsonl_text(rounds), encoding="utf-8")
    return folder


# ============================================================================= the derivation
class TestWhatIsAskedAgain:
    def _derive(self, tmp_path: Path, rows: list[dict[str, Any]], data: Any = None) -> Any:
        state = TS.write_read(tmp_path / "run", data)
        return RV.pictures_to_ask(state, rows, _snapshot(), OWNER)

    def test_a_wrong_and_an_unclear_picture_are_asked_an_ok_one_is_not(
        self, tmp_path: Path
    ) -> None:
        heroes, left = self._derive(
            tmp_path,
            [
                _found(THASOS, 1, "wrong", "other_place"),
                _found(HABU, 10, "ok", None),
                _found(BARE, 20, "unclear", "not_the_site"),
                _found(NOTHING, None, "missing", None),
            ],
        )
        assert left == []
        got = {h["site_id"]: (h["image_id"], h["verdict"], h["stage"]) for h in heroes}
        assert got == {
            THASOS: (1, "other_site", "site-review"),
            BARE: (20, "unclear", "site-review"),
        }
        thasos = next(h for h in heroes if h["site_id"] == THASOS)
        assert thasos["shows"] == "a street with parked cars" and thasos["basis"] == "no ruin"
        assert thasos["file"] == "Thasos.jpg" and thasos["answered_by"] == "site_reviewer:r1-001"

    @pytest.mark.parametrize(
        ("why", "verdict"),
        [
            ("other_place", "other_site"),
            ("not_the_site", "region_or_type"),
            ("region_or_type", "region_or_type"),
            ("unreadable", "unclear"),
        ],
    )
    def test_each_reason_of_a_wrong_picture_is_a_first_verdict(
        self, tmp_path: Path, why: str, verdict: str
    ) -> None:
        (hero,), _ = self._derive(tmp_path, [_found(HABU, 10, "wrong", why)])
        assert hero["verdict"] == verdict

    def test_an_unknown_reason_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(RC.RecheckError, match="'blurred' is not known"):
            self._derive(tmp_path, [_found(HABU, 10, "wrong", "blurred")])

    def test_the_owners_own_view_of_the_region_is_listed_and_not_asked(
        self, tmp_path: Path
    ) -> None:
        heroes, left = self._derive(
            tmp_path,
            [
                _found(THASOS, 1, "wrong", "region_or_type"),  # his Commons file
                _found(HOTLINK, None, "unclear", "region_or_type"),  # his address, no Commons file
                _found(HABU, 10, "wrong", "region_or_type"),  # he linked another file
            ],
        )
        assert [h["site_id"] for h in heroes] == [HABU]
        assert {(r["site_id"], r["reason"]) for r in left} == {
            (THASOS, RV.OWNER_LINK),
            (HOTLINK, RV.OWNER_LINK),
        }

    def test_the_owners_link_to_another_site_is_asked(self, tmp_path: Path) -> None:
        heroes, left = self._derive(tmp_path, [_found(THASOS, 1, "wrong", "other_place")])
        assert [h["site_id"] for h in heroes] == [THASOS] and left == []

    def test_a_picture_that_changed_since_the_review_is_not_asked(self, tmp_path: Path) -> None:
        data = TS.read_fixture()
        data["images"][0]["is_excluded"] = True  # Thasos now serves row 2
        next(s for s in data["sites"] if s["id"] == HOTLINK)["thumbnail_url"] = (
            "https://e.org/n.jpg"
        )
        retired = _found(TS.RETIRED_SITE, 99, "wrong", "other_place")
        heroes, left = self._derive(
            tmp_path,
            [
                _found(THASOS, 1, "wrong", "other_place"),
                _found(HOTLINK, None, "wrong", "other_place"),
                retired,
            ],
            data,
        )
        assert heroes == []
        assert {r["site_id"]: r["reason"] for r in left} == {
            THASOS: RV.CHANGED,
            HOTLINK: RV.CHANGED,
            TS.RETIRED_SITE: RV.NOT_SHOWN,
        }

    def test_a_site_whose_identity_is_open_waits(self, tmp_path: Path) -> None:
        state = TS.write_read(tmp_path / "run")
        rows = [_found(THASOS, 1, "wrong", "other_place"), _found(HABU, 10, "wrong", "other_place")]
        heroes, left = RV.pictures_to_ask(state, rows, _snapshot(), OWNER, [THASOS])
        assert [h["site_id"] for h in heroes] == [HABU]
        assert [(r["site_id"], r["reason"]) for r in left] == [(THASOS, RV.IDENTITY_OPEN)]

    def test_a_doubted_identity_is_open_until_a_later_row_settles_it(self) -> None:
        def closed(sid: str, outcome: str, at: str, aspect: str = "identity") -> dict[str, str]:
            return {"site_id": sid, "aspect": aspect, "outcome": outcome, "at": at}

        rows = [
            _found(THASOS, 1, "ok", None, identity="wrong"),
            _found(HABU, 10, "ok", None, identity="unclear"),
            _found(BARE, 20, "ok", None, identity="wrong"),
            _found(HOTLINK, None, "ok", None),
        ]
        later, before = "2026-12-22T09:00:00+00:00", "2026-12-21T09:00:00+00:00"
        ledger = [
            closed(THASOS, "fixed", later),
            closed(THASOS, "fixed", before),
            closed(HABU, "confirmed", before),  # before the review: it settles nothing
            closed(HABU, "fixed", later, "name"),
            closed(BARE, "owner", later),  # the owner has not decided yet
        ]
        assert RV.identity_open(rows, []) == {THASOS, HABU, BARE}
        assert RV.identity_open(rows, ledger) == {HABU, BARE}

    def test_an_identity_that_only_the_picture_breaks_does_not_wait(self, tmp_path: Path) -> None:
        """Record, article and item agree: the picture's own write is what closes the finding."""
        state = TS.write_read(tmp_path / "run")
        rows = [
            _found(THASOS, 1, "wrong", "other_place", identity="wrong", part="picture"),
            _found(HABU, 10, "wrong", "other_place", identity="wrong", part="article"),
            _found(BARE, 20, "wrong", "other_place"),
        ]
        waiting = RV.identity_open(rows, [])
        assert waiting == {HABU}
        heroes, left = RV.pictures_to_ask(state, rows, _snapshot(), OWNER, waiting)
        assert {h["site_id"]: h["closes"] for h in heroes} == {
            THASOS: ["picture", "identity"],
            BARE: ["picture"],
        }
        assert [(r["site_id"], r["closes"]) for r in left] == [(HABU, ["picture"])]

    def test_a_picture_only_the_identity_finding_names_is_asked_too(self, tmp_path: Path) -> None:
        rows = [
            _found(THASOS, 1, "ok", None, identity="wrong", part="picture"),
            _found(BARE, 20, "ok", None, identity="unclear", part="picture"),
        ]
        heroes, _ = self._derive(tmp_path, rows)
        assert {h["site_id"]: (h["verdict"], h["basis"]) for h in heroes} == {
            THASOS: ("other_site", "the picture is of another place"),
            BARE: ("unclear", "the picture is of another place"),
        }

    def test_a_finding_of_an_earlier_block_is_not_asked_again(self, tmp_path: Path) -> None:
        """The review confirmed by run 1 stays confirmed: REVIEW.jsonl keeps its row, and a second
        question would remove the picture on the first agent that denies it."""
        review = tmp_path / "review"
        block1 = [
            _found(HABU, 10, "wrong", "other_place"),
            _found(BARE, 20, "wrong", "other_place"),
            _found(THASOS, 1, "wrong", "region_or_type"),
        ]
        (tmp_path / "one").mkdir()
        run, _, _ = _review_run(tmp_path / "one", {HABU: "other_site"}, {HABU: "depicts"})
        first = run.rename(tmp_path / "served-image-2026-12-22-review1")
        for name in (RV.NOT_ASKED_FILE, RC.HEROES_FILE):  # the fixture's, without the findings
            (first / name).unlink()
        state = ST.load_read(first / "READ.json")
        got = RV.pictures_to_ask(state, block1, _snapshot(), OWNER)
        assert RV.write_derivation(first, *got, review)["sites"] == 2

        second = tmp_path / "served-image-2026-12-23-review2"
        block2 = [*block1, _found(HOTLINK, None, "wrong", "other_place")]
        asked = RV.asked_before(second, review)
        heroes, left = RV.pictures_to_ask(state, block2, _snapshot(), OWNER, asked=asked)
        assert [h["site_id"] for h in heroes] == [HOTLINK]
        assert {r["site_id"]: r["result"] for r in left} == {
            HABU: f"{first.name}: {V.SHOWS_SITE}",
            BARE: f"{first.name}: no answer imported yet",
            THASOS: f"{first.name}: listed for the owner",
        }
        assert {r["reason"] for r in left} == {RV.ASKED}
        # a later round of the review is a new finding, and another review's rows are its own
        again = [_found(HABU, 10, "wrong", "other_place", 2)]
        assert RV.pictures_to_ask(state, again, _snapshot(), OWNER, asked=asked)[0]
        assert RV.asked_before(second, tmp_path / "trial") == {}

    def test_the_latest_round_of_a_site_counts(self, tmp_path: Path) -> None:
        rows = [
            _found(THASOS, 1, "ok", None, 2),
            _found(THASOS, 1, "wrong", "other_place", 1),
        ]
        review = _write_review(tmp_path / "review", rows, _snapshot(), _snapshot())
        assert [r["round"] for r in RV.read_review(review)] == [2]

    def test_a_picture_is_compared_with_the_read_of_its_own_round(self, tmp_path: Path) -> None:
        """Round 2 asked Habu alone, from a later read: it says nothing of the picture round 1
        judged at the hotlink site."""
        rows = [
            _found(HOTLINK, None, "wrong", "other_place", 1),
            _found(HABU, 10, "wrong", "other_place", 1),
            _found(HABU, 10, "unclear", "unreadable", 2),
        ]
        review = _write_review(
            tmp_path / "review", rows, _snapshot(), _snapshot("https://e.org/later.jpg")
        )
        latest = RV.read_review(review)
        snapshot = RV.read_snapshots(review, latest)
        assert set(snapshot) == {HOTLINK, HABU}
        assert snapshot[HOTLINK]["picture"]["url"] == RELIEF
        state = TS.write_read(tmp_path / "run")
        heroes, left = RV.pictures_to_ask(state, latest, snapshot, OWNER)
        assert left == [] and {h["site_id"]: h["review_round"] for h in heroes} == {
            HOTLINK: 1,
            HABU: 2,
        }

    def test_without_a_picture_to_ask_the_list_is_written_all_the_same(
        self, tmp_path: Path
    ) -> None:
        _, left = self._derive(tmp_path, [_found(THASOS, 1, "wrong", "region_or_type")])
        got = RV.write_derivation(tmp_path / "run", [], left)
        assert got["sites"] == 0 and got["not_asked"] == {RV.OWNER_LINK: 1}
        assert not (tmp_path / "run" / RC.SITES_FILE).exists()
        assert (tmp_path / "run" / RV.NOT_ASKED_FILE).is_file()


# ============================================================================ the two verdicts
@pytest.mark.parametrize(
    ("first", "second", "owner", "result"),
    [
        ("other_site", "other_site", True, V.DENIED),
        ("other_site", "region_or_type", True, V.OWNER_KEPT),
        ("other_site", "region_or_type", False, V.DENIED),
        ("region_or_type", "other_site", False, V.DENIED),
        ("other_site", "depicts", False, V.SHOWS_SITE),
        ("unclear", "depicts", False, V.SHOWS_SITE),
        ("unclear", "other_site", False, V.UNSETTLED),
        ("unclear", "other_site", True, V.UNSETTLED),
        ("unclear", "region_or_type", False, V.UNSETTLED),
        ("unclear", "region_or_type", True, V.OWNER_KEPT),
    ],
)
def test_a_picture_goes_only_when_both_verdicts_are_against_it(
    first: str, second: str, owner: bool, result: str
) -> None:
    check = {"verdict": second, "first_verdict": first, "owner_linked": owner}
    assert V.review_result(check) == result
    assert V.needs_replacement(check, V.REVIEW) is (result == V.DENIED)


@pytest.mark.parametrize(
    ("first", "unreachable", "result"),
    [
        ("unclear", False, V.DENIED),  # HTTP 404: there is nothing to keep
        ("other_site", True, V.UNSETTLED),  # no connection: asked again by the next run
        (V.UNFETCHABLE, True, V.DENIED),  # and the next run could not reach it either
    ],
)
def test_an_address_that_serves_nothing(first: str, unreachable: bool, result: str) -> None:
    check = {"verdict": V.UNFETCHABLE, "first_verdict": first, "unreachable": unreachable}
    assert V.review_result(check) == result


def test_a_picture_that_was_only_out_of_reach_still_needs_two_verdicts() -> None:
    check = {"verdict": "other_site", "first_verdict": V.UNFETCHABLE, "owner_linked": False}
    assert V.review_result(check) == V.UNSETTLED


@pytest.mark.parametrize("error", [C.Unreachable("no route"), C.Unfetchable("HTTP 404")])
def test_the_check_says_whether_an_address_was_out_of_reach(
    tmp_path: Path, error: C.Unfetchable
) -> None:
    run, handoff, pictures = TS._setup(tmp_path)

    def url(address: str) -> bytes:
        raise error

    pictures.url = url
    V.export_check(
        run, handoff, ST.load_read(run / "READ.json"), PC.load_prechecks(run / "PRECHECK.jsonl"),
        pictures, population=V.REVIEW, sites=[HOTLINK, THASOS],
        context={s: TR._context(s, earlier_verdict="unclear") for s in (HOTLINK, THASOS)},
    )  # fmt: skip
    _answer_all(handoff, V.STAGE_CHECK, lambda sid: TR._answer("depicts"))
    V.import_stage(run, V.STAGE_CHECK, None)
    gone = next(c for c in V.read_jsonl(run / V.CHECK) if c["site_id"] == HOTLINK)
    assert gone["verdict"] == V.UNFETCHABLE and gone["first_verdict"] == "unclear"
    assert gone["unreachable"] is isinstance(error, C.Unreachable)


# ================================================================================== the chain
def _answer_all(handoff: Path, stage: str, text: Any) -> None:
    role = "image_adversarial"
    for line in OH.manifest(handoff):
        OH.write_answer(
            handoff,
            batch_id=line["batch_id"],
            stage=stage,
            label=line["label"],
            text=text(line["label"]),
            answered_by=f"{role}:{line['batch_id']}",
            model=OH.ANSWER_MODELS[RO.role(role).model],
            now=lambda: ANSWERED,
        )


def _review_run(
    tmp_path: Path, first: dict[str, str], second: dict[str, str], *, owner: str | None = None
) -> tuple[Path, Any, Path]:
    """A review run up to CHECK.jsonl: the first verdict of each site in its context, the answers
    of the re-check, `owner` the site whose picture he linked."""
    run, handoff, pictures = TS._setup(tmp_path)
    state = ST.load_read(run / "READ.json")
    links = {
        sid: "Thasos.jpg" if sid == owner == THASOS else "Another picture.jpg" for sid in first
    }
    context = {
        sid: TR._context(sid, earlier_verdict=first[sid], owner_link_file=links[sid])
        for sid in first
    }
    ST.write_text_once(run / RV.NOT_ASKED_FILE, "")
    heroes = ({"site_id": sid, "closes": ["picture"]} for sid in first)
    ST.write_text_once(run / RC.HEROES_FILE, ST.jsonl_text(heroes))
    V.export_check(
        run, handoff, state, PC.load_prechecks(run / "PRECHECK.jsonl"), pictures,
        population=V.REVIEW, sites=list(first), context=context,
    )  # fmt: skip
    _answer_all(handoff, V.STAGE_CHECK, lambda sid: TR._answer(second[sid]))
    V.import_stage(run, V.STAGE_CHECK, None)
    return run, pictures, handoff


def _replace(
    tmp_path: Path,
    run: Path,
    pictures: Any,
    first: dict[str, str] | None = None,
    second: dict[str, str] | None = None,
) -> Path:
    """The replacement question answered twice: `first` and `second` give a verdict per label, the
    others are `depicts`; each agent picks the first label it called so."""
    state = ST.load_read(run / "READ.json")
    handoff = tmp_path / "handoff-replace"
    V.export_replace(
        run, handoff, state, PC.load_prechecks(run / "PRECHECK.jsonl"),
        PC.load_harvest(tmp_path / "harvest"), pictures,
    )  # fmt: skip
    questions = {q["site_id"]: q for q in V.read_jsonl(run / V.QUESTIONS_REPLACE)}

    def pick(given: dict[str, str] | None) -> Any:
        def answer(sid: str) -> str:
            said = {c["label"]: "depicts" for c in questions[sid]["candidates"]} | (given or {})
            return json.dumps(
                {
                    "candidates": said,
                    "pick": next((label for label, v in said.items() if v == "depicts"), None),
                    "basis": "commons.wikimedia.org/wiki/File:Thasos_agora.jpg names the site",
                }
            )

        return answer

    _answer_all(handoff, V.STAGE_REPLACE, pick(first))
    V.import_stage(run, V.STAGE_REPLACE, None)
    if V.export_confirm(run, tmp_path / "handoff-confirm")["questions"]:
        _answer_all(tmp_path / "handoff-confirm", V.STAGE_CONFIRM, pick(second))
        V.import_stage(run, V.STAGE_CONFIRM, None)
    return handoff


class TestTheChain:
    def test_the_check_records_the_first_verdict_and_the_owners_link(self, tmp_path: Path) -> None:
        run, _, _ = _review_run(
            tmp_path,
            {THASOS: "region_or_type", HABU: "unclear"},
            {THASOS: "region_or_type", HABU: "depicts"},
            owner=THASOS,
        )
        checks = {c["site_id"]: c for c in V.read_jsonl(run / V.CHECK)}
        assert (checks[THASOS]["first_verdict"], checks[THASOS]["owner_linked"]) == (
            "region_or_type",
            True,
        )
        assert (checks[HABU]["first_verdict"], checks[HABU]["owner_linked"]) == ("unclear", False)
        assert {c["prompt_id"] for c in checks.values()} == {V.RECHECK_PROMPT_ID}

    def test_the_plan_moves_the_denied_picture_and_nothing_else(self, tmp_path: Path) -> None:
        run, pictures, _ = _review_run(
            tmp_path,
            {THASOS: "other_site", HABU: "unclear", BARE: "unclear"},
            {THASOS: "other_site", HABU: "depicts", BARE: "other_site"},
        )
        _replace(tmp_path, run, pictures)
        plans, _ = PL.build(run)
        assert {p.site_id: p.outcome for p in plans} == {
            THASOS: PL.REPLACED,
            HABU: PL.CONFIRMED,
            BARE: PL.UNSETTLED,
        }
        bare = next(p for p in plans if p.site_id == BARE)
        assert bare.changes == [] and bare.served_image_id == 20
        assert [q["site_id"] for q in V.read_jsonl(run / V.QUESTIONS_REPLACE)] == [THASOS]

    def test_another_role_cannot_answer_the_review_population(self, tmp_path: Path) -> None:
        with pytest.raises(ST.StateError, match="image_adversarial"):
            V.bound_role(
                _review_run(tmp_path, {THASOS: "unclear"}, {THASOS: "depicts"})[0],
                V.STAGE_CHECK,
                "image_depicts",
            )

    def test_the_second_run_asks_what_the_first_left_unsettled(self, tmp_path: Path) -> None:
        run, pictures, _ = _review_run(
            tmp_path,
            {THASOS: "other_site", BARE: "unclear", HABU: "unclear"},
            {THASOS: "other_site", BARE: "region_or_type", HABU: "depicts"},
        )
        _replace(tmp_path, run, pictures)
        PL.write_plan(run)
        state = ST.load_read(run / "READ.json")
        heroes, left = RV.unsettled(state, run)
        assert left == [] and [(h["site_id"], h["verdict"]) for h in heroes] == [
            (BARE, "region_or_type")
        ]
        assert heroes[0]["image_id"] == 20 and heroes[0]["stage"] == "served-check"
        assert heroes[0]["answered_by"].startswith("image_adversarial:")

        data = TS.read_fixture()
        next(r for r in data["images"] if r["id"] == 20)["is_excluded"] = True
        later = TS.write_read(tmp_path / "later", data)
        heroes, left = RV.unsettled(later, run)
        assert heroes == [] and [r["reason"] for r in left] == [RV.CHANGED]

    def test_a_run_of_another_population_has_no_second_round(self, tmp_path: Path) -> None:
        run, _, _ = TS._setup(tmp_path)
        (run / V.EXPORT_CHECK).write_text('{"population": "recheck"}', encoding="utf-8")
        with pytest.raises(RC.RecheckError, match="not a run of the site review"):
            RV.unsettled(ST.load_read(run / "READ.json"), run)


# ================================================================== two answers per other picture
class TestTheSecondReplacementAnswer:
    """Thasos: row 1 is denied by the review and the check; rows 2 and 3 are G1 and G2, and its
    Commons category offers W1. Only what both agents say moves or removes another picture."""

    WRONG = {"G1": "region_or_type", "G2": "region_or_type", "W1": "other_site"}

    def _plan(
        self,
        tmp_path: Path,
        first: dict[str, str],
        second: dict[str, str],
        link: str = "Another picture.jpg",
    ) -> tuple[Path, Any]:
        run, pictures, _ = _review_run(tmp_path, {THASOS: "other_site"}, {THASOS: "other_site"})
        rows = V.read_jsonl(run / V.CHECK)
        rows[0]["owner_link_file"] = link
        (run / V.CHECK).write_text(ST.jsonl_text(rows), encoding="utf-8")
        _replace(tmp_path, run, pictures, first, second)
        PL.write_plan(run)
        (plan,), _ = PL.build(run)
        return run, plan

    @staticmethod
    def _out(plan: Any) -> set[str]:
        return {c.row_key for c in plan.changes if c.column == "is_excluded"}

    def test_the_second_agent_gets_the_same_question_and_nothing_of_the_first(
        self, tmp_path: Path
    ) -> None:
        run, _ = self._plan(tmp_path, {}, {})
        (one,), (two,) = (V.read_jsonl(run / n) for n in (V.QUESTIONS_REPLACE, V.QUESTIONS_CONFIRM))
        assert two == one | {"batch_id": "confirm-001"}
        (first,), (second,) = (V.read_jsonl(run / name) for name in (V.REPLACE, V.CONFIRM))
        assert first["answered_by"] != second["answered_by"]
        assert first["prompt_sha256"] == second["prompt_sha256"]
        shown = {c["image"] for c in one["candidates"]}
        assert all((tmp_path / "handoff-confirm" / image).is_file() for image in shown)

    def test_a_new_hero_needs_two_depicts(self, tmp_path: Path) -> None:
        run, plan = self._plan(tmp_path, {}, {"G1": "other_site"})
        assert (plan.outcome, plan.served_image_id) == (PL.REPLACED, 3)  # row 2 is disputed
        assert self._out(plan) == {"1"}
        assert [r["image_id"] for r in plan.stays] == [2]
        hero = next(c for c in plan.changes if c.row_key == "3")
        assert [e["source"] for e in hero.evidence] == [
            "served_image/CHECK.jsonl", "served_image/REPLACE.jsonl", "served_image/CONFIRM.jsonl",
        ]  # fmt: skip
        assert hero.evidence[0]["first_verdict"] == "other_site"

    def test_a_row_both_call_another_site_leaves_and_a_region_view_stays_below_the_hero(
        self, tmp_path: Path
    ) -> None:
        _, plan = self._plan(tmp_path / "a", {"G2": "other_site"}, {"G2": "other_site"})
        assert (plan.served_image_id, self._out(plan)) == (2, {"1", "3"})
        _, plan = self._plan(tmp_path / "b", {"G2": "other_site"}, {"G2": "region_or_type"})
        assert (plan.served_image_id, self._out(plan)) == (2, {"1"})

    def test_the_gallery_is_cleared_only_when_both_deny_every_row(self, tmp_path: Path) -> None:
        _, plan = self._plan(tmp_path, self.WRONG, self.WRONG)
        assert (plan.outcome, plan.thumbnail_url) == (PL.CLEARED, None)
        assert self._out(plan) == {"1", "2", "3"} and plan.stays == []

    def test_a_commons_file_needs_two_depicts_too(self, tmp_path: Path) -> None:
        good = self.WRONG | {"W1": "depicts"}
        _, plan = self._plan(tmp_path / "a", good, good)
        assert plan.outcome == PL.CLEARED and plan.thumbnail_url.endswith("Thasos_gate.jpg")
        _, plan = self._plan(tmp_path / "b", good, self.WRONG)
        assert (plan.outcome, plan.thumbnail_url) == (PL.CLEARED, None)

    def test_a_disputed_row_is_what_the_page_falls_back_on_and_is_asked_again(
        self, tmp_path: Path
    ) -> None:
        run, plan = self._plan(tmp_path, self.WRONG, self.WRONG | {"G1": "depicts"})
        assert (plan.outcome, plan.served_image_id) == (PL.REMOVED, 2)
        assert plan.thumbnail_url.endswith("/Thasos_agora.webp")
        assert self._out(plan) == {"1", "3"}
        chunk = run / PL.CHUNKS / "chunk-001"
        got = RV.write_outcomes(run, [chunk])
        assert got["closing"] == {} and sum(got["open"].values()) == 1

        data = TS.read_fixture()
        before = ST.load_read(run / "READ.json")
        assert [r["reason"] for r in RV.unsettled(before, run)[1]] == [RV.CHANGED]  # not applied
        for image in data["images"]:
            if image["id"] in (1, 3):
                image.update(is_excluded=True, is_hero=False)
        heroes, left = RV.unsettled(TS.write_read(tmp_path / "later", data), run)
        assert left == [] and [(h["image_id"], h["verdict"]) for h in heroes] == [
            (2, "region_or_type")
        ]
        assert heroes[0]["answered_by"].startswith("image_adversarial:replace-")

    def test_the_owners_view_of_the_region_stays_in_the_gallery_and_is_listed(
        self, tmp_path: Path
    ) -> None:
        run, plan = self._plan(
            tmp_path, self.WRONG | {"W1": "depicts"}, self.WRONG | {"W1": "depicts"},
            link="Thasos agora.jpg",
        )  # fmt: skip
        assert (plan.outcome, plan.served_image_id) == (PL.REMOVED, 2)
        assert self._out(plan) == {"1", "3"}
        (stays,) = V.read_jsonl(run / PL.CHUNKS / PL.STAYS)
        assert (stays["image_id"], stays["reason"]) == (2, PL.STAYS_OWNER)
        assert stays["confirmed_file"] is not None  # the file the owner may want instead
        assert RV.write_outcomes(run, [])["closing"] == {}
        got = RV.write_outcomes(run, [run / PL.CHUNKS / "chunk-001"])
        assert got["closing"] == {"owner": 1}
        state = ST.load_read(run / "READ.json")
        assert RV.unsettled(state, run) == ([], [])

    def test_the_owners_link_to_another_site_leaves_on_two_answers(self, tmp_path: Path) -> None:
        both = self.WRONG | {"G1": "other_site"}
        _, plan = self._plan(tmp_path, both, both, link="Thasos agora.jpg")
        assert plan.outcome == PL.CLEARED and self._out(plan) == {"1", "2", "3"}

    def test_without_the_second_answer_there_is_no_plan(self, tmp_path: Path) -> None:
        run, pictures, _ = _review_run(tmp_path, {THASOS: "other_site"}, {THASOS: "other_site"})
        _replace(tmp_path, run, pictures)
        (run / V.CONFIRM).write_text("", encoding="utf-8")
        with pytest.raises(ST.StateError, match="has no second one"):
            PL.build(run)
        with pytest.raises(ST.StateError, match="the second agent needs its own"):
            V.export_confirm(run, tmp_path / "handoff-replace")

    def test_a_run_of_another_population_has_no_second_answer(self, tmp_path: Path) -> None:
        run, _, _ = TS._setup(tmp_path)
        (run / V.EXPORT_CHECK).write_text('{"population": "recheck"}', encoding="utf-8")
        with pytest.raises(ST.StateError, match="a recheck run has no served-confirm stage"):
            V.export_confirm(run, tmp_path / "h")


# =============================================================================== the outcomes
def _closes_identity(run: Path, sid: str) -> None:
    """The run's hero record of a site whose identity only the picture breaks."""
    rows = V.read_jsonl(run / RC.HEROES_FILE)
    text = ST.jsonl_text(r | {"closes": list(RV.BOTH)} if r["site_id"] == sid else r for r in rows)
    (run / RC.HEROES_FILE).write_text(text, encoding="utf-8")


class TestTheClosingRows:
    def _planned(self, tmp_path: Path) -> tuple[Path, Path]:
        run, pictures, _ = _review_run(
            tmp_path,
            {THASOS: "other_site", HABU: "unclear", BARE: "unclear"},
            {THASOS: "other_site", HABU: "depicts", BARE: "other_site"},
        )
        handoff = _replace(tmp_path, run, pictures)
        PL.write_plan(run)
        return run, handoff

    def test_each_outcome_closes_or_stays_open_by_name(self, tmp_path: Path) -> None:
        run, _ = self._planned(tmp_path)
        (run / RV.NOT_ASKED_FILE).write_text(
            ST.jsonl_text(
                [
                    {
                        "site_id": HOTLINK,
                        "reason": RV.OWNER_LINK,
                        "answered_by": "site_reviewer:b",
                        "closes": ["picture"],
                    },
                    {"site_id": NOTHING, "reason": RV.CHANGED, "answered_by": "site_reviewer:b"},
                ]
            ),
            encoding="utf-8",
        )
        got = RV.write_outcomes(run, [])
        assert got["closing"] == {"confirmed": 1, "owner": 1}
        assert sum(got["open"].values()) == 3  # Thasos (not applied), Klopot, the changed one

        got = RV.write_outcomes(run, [run / PL.CHUNKS / "chunk-001"])
        rows = {r["site_id"]: r for r in V.read_jsonl(run / RV.OUTCOMES_FILE)}
        assert {sid: r["outcome"] for sid, r in rows.items()} == {
            THASOS: "fixed",
            HABU: "confirmed",
            HOTLINK: "owner",
        }
        # the shape `goal_status.py close` takes: exactly these keys, the proof inside `evidence`
        keys = {"site_id", "aspect", "outcome", "evidence", "by", "at"}
        assert all(set(r) == keys and r["aspect"] == "picture" and r["by"] for r in rows.values())
        assert rows[THASOS]["evidence"] == {"run_stamp": "served-image-2026-09-26-001"}
        confirmed = rows[HABU]["evidence"]
        assert confirmed["quote"] in Path(confirmed["path"]).read_text(encoding="utf-8")
        assert Path(rows[HOTLINK]["evidence"]["path"]).name == RV.NOT_ASKED_FILE

    def test_the_pictures_outcome_closes_the_identity_finding_that_names_it(
        self, tmp_path: Path
    ) -> None:
        run, _ = self._planned(tmp_path)
        for sid in (THASOS, HABU, BARE):
            _closes_identity(run, sid)
        listed = {"site_id": HOTLINK, "reason": RV.OWNER_LINK, "answered_by": "site_reviewer:b"}
        (run / RV.NOT_ASKED_FILE).write_text(
            ST.jsonl_text([listed | {"closes": list(RV.BOTH)}]), encoding="utf-8"
        )
        RV.write_outcomes(run, [run / PL.CHUNKS / "chunk-001"])
        rows = V.read_jsonl(run / RV.OUTCOMES_FILE)
        by = {(r["site_id"], r["aspect"]): r for r in rows}
        assert set(by) == {(s, a) for s in (THASOS, HABU, HOTLINK) for a in RV.BOTH}
        for sid in (THASOS, HABU, HOTLINK):
            assert by[(sid, "identity")] == by[(sid, "picture")] | {"aspect": "identity"}

        # Klopot is unsettled: the second run closes both, so its record says so
        heroes, _ = RV.unsettled(ST.load_read(run / "READ.json"), run)
        assert [(h["site_id"], h["closes"]) for h in heroes] == [(BARE, ["picture", "identity"])]

    def test_a_run_that_asked_nothing_still_closes_the_owners_links(self, tmp_path: Path) -> None:
        state = TS.write_read(tmp_path / "run")
        rows = [
            _found(THASOS, 1, "wrong", "region_or_type"),
            _found(HABU, 11, "unclear", "unreadable"),
        ]
        got = RV.pictures_to_ask(state, rows, _snapshot(), OWNER)
        assert RV.write_derivation(tmp_path / "run", *got, tmp_path / "review")["sites"] == 0
        done = RV.write_outcomes(tmp_path / "run", [])
        assert done["closing"] == {"owner": 1} and done["open"] == {RV.CHANGED: 1}

    def test_a_run_without_its_plan_closes_nothing(self, tmp_path: Path) -> None:
        run, _, _ = _review_run(tmp_path, {THASOS: "unclear"}, {THASOS: "depicts"})
        assert RN.main(["review-outcomes", "--run-dir", str(run)]) == 1
        assert not (run / RV.OUTCOMES_FILE).exists()

    def test_the_candidate_pictures_go_once_the_run_is_planned(self, tmp_path: Path) -> None:
        run, pictures, _ = _review_run(tmp_path, {THASOS: "other_site"}, {THASOS: "other_site"})
        handoff = _replace(tmp_path, run, pictures)
        with pytest.raises(ST.StateError, match="no plan yet"):
            PL.prune_pictures(run, handoff)
        PL.write_plan(run)
        with pytest.raises(ST.StateError, match="not a replacement handoff"):
            PL.prune_pictures(run, tmp_path / "handoff-check")
        shown = len(list((handoff / "images").iterdir()))
        gone = PL.prune_pictures(run, handoff)
        assert gone[(handoff / "images").as_posix()]["pictures"] == shown > 0
        assert not (handoff / "images").exists()
        assert OH.validate(handoff).ok and OH.validate(tmp_path / "handoff-check").ok
        again = tmp_path / "handoff-confirm"
        assert list(PL.prune_pictures(run, again)) == [(again / "images").as_posix()]
        assert OH.validate(again).ok
        with pytest.raises(ST.StateError, match="nothing to prune"):
            PL.prune_pictures(run, handoff)


def test_the_command_line_derives_from_the_review_and_from_a_first_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run, _, _ = _review_run(tmp_path, {BARE: "unclear"}, {BARE: "other_site"})
    PL.write_plan(run)
    second, source = tmp_path / "second", tmp_path / "import.geojson"
    TS.write_read(second)
    assert RN.main(["derive-second", "--run-dir", str(second), "--first-run", str(run)]) == 0
    assert json.loads(capsys.readouterr().out)["first_verdicts"] == {"other_site": 1}
    assert RC.read_sites(second / RC.SITES_FILE) == [BARE]

    third = tmp_path / "third"
    TS.write_read(third)
    review = _write_review(
        tmp_path / "review",
        [
            _found(THASOS, 1, "wrong", "other_place", identity="wrong"),
            _found(HABU, 10, "wrong", "other_place", identity="unclear"),
            _found(TS.RETIRED_SITE, 99, "ok", None, identity="wrong"),
        ],
        _snapshot() | {TS.RETIRED_SITE: {"site_id": TS.RETIRED_SITE, "picture": {"url": None}}},
    )
    ledger, waiting = tmp_path / "LEDGER.jsonl", tmp_path / "IDENTITY_OPEN.txt"
    settled = {"site_id": THASOS, "aspect": "identity", "outcome": "fixed", "at": ANSWERED}
    ledger.write_text(ST.jsonl_text([settled]), encoding="utf-8")
    feature = {
        "geometry": {"coordinates": [0.0, 0.0]},
        "properties": {"Title": "Elsewhere", "Source": "https://e.org/x", "Images": None},
    }
    source.write_text(json.dumps({"features": [feature]}), encoding="utf-8")
    words = ["derive-review", "--run-dir", str(third), "--review", str(review)]
    assert RN.main([*words, "--import", str(source), "--ledger", str(ledger)]) == 0
    assert RC.read_sites(third / RC.SITES_FILE) == [THASOS]
    words = ["identity-open", *words[1:], "--out", str(waiting)]
    assert RN.main(words) == 0
    assert waiting.read_text(encoding="utf-8").split() == sorted([THASOS, HABU])
    assert RN.main([*words, "--ledger", str(ledger)]) == 0
    assert waiting.read_text(encoding="utf-8").split() == [HABU]


def _verdicts_of_2026_09_30(folder: Path, *image_ids: tuple[str, int]) -> Path:
    folder.mkdir()
    rows = [TR._check_row(sid, image_id, "other_site") for sid, image_id in image_ids]
    (folder / V.CHECK).write_text(ST.jsonl_text(rows), encoding="utf-8")
    (folder / V.REPLACE).write_text("", encoding="utf-8")
    return folder


def test_d15_leaves_out_what_a_review_run_asked_and_what_waits_for_its_identity(
    tmp_path: Path,
) -> None:
    """The verdict of 2026-09-30 would count as the first one again, and one further answer would
    move a picture this campaign has just confirmed."""
    runs = tmp_path / "runs"
    runs.mkdir()
    (tmp_path / "one").mkdir()
    done, _, _ = _review_run(tmp_path / "one", {HABU: "other_site"}, {HABU: "depicts"})
    (done / RC.HEROES_FILE).write_text(
        ST.jsonl_text([{"site_id": HABU, "image_id": 10, "closes": ["picture"]}]), encoding="utf-8"
    )
    done.rename(runs / "served-image-2026-12-22-review1")
    old = _verdicts_of_2026_09_30(tmp_path / "old", (THASOS, 1), (HABU, 10), (BARE, 20))
    rows = [_found(BARE, 20, "ok", None, identity="wrong")]
    review = _write_review(tmp_path / "review", rows, _snapshot())

    run = runs / "served-image-2026-12-23-os47"
    TS.write_read(run)
    got = RN.cmd_derive_sites(run, old, review, None)
    assert got["sites"] == 1 and RC.read_sites(run / RC.SITES_FILE) == [THASOS]
    left = {r["site_id"]: r for r in V.read_jsonl(run / RV.NOT_ASKED_FILE)}
    assert {sid: r["reason"] for sid, r in left.items()} == {
        HABU: RV.ASKED,
        BARE: RV.IDENTITY_OPEN,
    }
    assert left[HABU]["result"] == f"served-image-2026-12-22-review1: {V.SHOWS_SITE}"


def test_a_chunk_that_does_not_exist_is_refused_by_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    chunk = str(tmp_path / "chunk-001")
    assert RN.main(["review-outcomes", "--run-dir", str(tmp_path), "--chunk", chunk]) == 1
    assert "REFUSED: " in capsys.readouterr().err
