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


def _found(sid: str, picture_id: int | None, status: str, why: str | None, n: int = 1) -> dict:
    """One row of `REVIEW.jsonl`, with the keys this lane reads of it."""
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
        "aspects": {"picture": entry},
    }


def _snapshot() -> dict[str, dict[str, Any]]:
    shown = {sid: {"site_id": sid, "picture": {"url": None}} for sid in (THASOS, HABU, BARE)}
    return shown | {HOTLINK: {"site_id": HOTLINK, "picture": {"url": RELIEF}}}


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

    def test_the_latest_round_of_a_site_counts(self, tmp_path: Path) -> None:
        rows = [
            _found(THASOS, 1, "ok", None, 2),
            _found(THASOS, 1, "wrong", "other_place", 1),
        ]
        (tmp_path / "REVIEW.jsonl").write_text(ST.jsonl_text(rows), encoding="utf-8")
        (tmp_path / "SNAPSHOT.jsonl").write_text(
            ST.jsonl_text(_snapshot().values()), encoding="utf-8"
        )
        latest, snapshot = RV.read_review(tmp_path)
        assert [r["round"] for r in latest] == [2] and set(snapshot) == set(_snapshot())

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


def test_an_address_that_serves_nothing_needs_no_second_verdict() -> None:
    assert V.review_result({"verdict": V.UNFETCHABLE}) == V.DENIED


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
    V.export_check(
        run, handoff, state, PC.load_prechecks(run / "PRECHECK.jsonl"), pictures,
        population=V.REVIEW, sites=list(first), context=context,
    )  # fmt: skip
    _answer_all(handoff, V.STAGE_CHECK, lambda sid: TR._answer(second[sid]))
    V.import_stage(run, V.STAGE_CHECK, None)
    return run, pictures, handoff


def _replace(tmp_path: Path, run: Path, pictures: Any) -> Path:
    state = ST.load_read(run / "READ.json")
    handoff = tmp_path / "handoff-replace"
    V.export_replace(
        run, handoff, state, PC.load_prechecks(run / "PRECHECK.jsonl"),
        PC.load_harvest(tmp_path / "harvest"), pictures,
    )  # fmt: skip
    questions = {q["site_id"]: q for q in V.read_jsonl(run / V.QUESTIONS_REPLACE)}

    def pick_first(sid: str) -> str:
        labels = [c["label"] for c in questions[sid]["candidates"]]
        return json.dumps(
            {
                "candidates": dict.fromkeys(labels, "depicts"),
                "pick": labels[0],
                "basis": "commons.wikimedia.org/wiki/File:Thasos_agora.jpg names the site",
            }
        )

    _answer_all(handoff, V.STAGE_REPLACE, pick_first)
    V.import_stage(run, V.STAGE_REPLACE, None)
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
        run, _, _ = _review_run(
            tmp_path,
            {THASOS: "other_site", BARE: "unclear", HABU: "unclear"},
            {THASOS: "other_site", BARE: "region_or_type", HABU: "depicts"},
        )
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


# =============================================================================== the outcomes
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
                    {"site_id": HOTLINK, "reason": RV.OWNER_LINK, "answered_by": "site_reviewer:b"},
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

    def test_the_candidate_pictures_go_once_the_run_is_planned(self, tmp_path: Path) -> None:
        run, pictures, _ = _review_run(tmp_path, {THASOS: "other_site"}, {THASOS: "other_site"})
        handoff = _replace(tmp_path, run, pictures)
        with pytest.raises(ST.StateError, match="no plan yet"):
            PL.prune_pictures(run, handoff)
        PL.write_plan(run)
        with pytest.raises(ST.StateError, match="not the replacement handoff"):
            PL.prune_pictures(run, tmp_path / "handoff-check")
        shown = len(list((handoff / "images").iterdir()))
        gone = PL.prune_pictures(run, handoff)
        assert gone[(handoff / "images").as_posix()]["pictures"] == shown > 0
        assert not (handoff / "images").exists()
        assert OH.validate(handoff).ok and OH.validate(tmp_path / "handoff-check").ok
        with pytest.raises(ST.StateError, match="nothing to prune"):
            PL.prune_pictures(run, handoff)


def test_the_command_line_derives_from_the_review_and_from_a_first_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run, _, _ = _review_run(tmp_path, {BARE: "unclear"}, {BARE: "other_site"})
    second, review, source = tmp_path / "second", tmp_path / "review", tmp_path / "import.geojson"
    TS.write_read(second)
    assert RN.main(["derive-second", "--run-dir", str(second), "--first-run", str(run)]) == 0
    assert json.loads(capsys.readouterr().out)["first_verdicts"] == {"other_site": 1}
    assert RC.read_sites(second / RC.SITES_FILE) == [BARE]

    third = tmp_path / "third"
    TS.write_read(third)
    review.mkdir()
    (review / "REVIEW.jsonl").write_text(
        ST.jsonl_text(
            [_found(THASOS, 1, "wrong", "other_place"), _found(HABU, 10, "wrong", "other_place")]
        ),
        encoding="utf-8",
    )
    (tmp_path / "open.txt").write_text(f"{HABU}\n", encoding="utf-8")
    (review / "SNAPSHOT.jsonl").write_text(ST.jsonl_text(_snapshot().values()), encoding="utf-8")
    feature = {
        "geometry": {"coordinates": [0.0, 0.0]},
        "properties": {"Title": "Elsewhere", "Source": "https://e.org/x", "Images": None},
    }
    source.write_text(json.dumps({"features": [feature]}), encoding="utf-8")
    words = ["derive-review", "--run-dir", str(third), "--review", str(review)]
    words += ["--import", str(source), "--identity-open", str(tmp_path / "open.txt")]
    assert RN.main(words) == 0
    assert RC.read_sites(third / RC.SITES_FILE) == [THASOS]


def test_a_chunk_that_does_not_exist_is_refused_by_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    chunk = str(tmp_path / "chunk-001")
    assert RN.main(["review-outcomes", "--run-dir", str(tmp_path), "--chunk", chunk]) == 1
    assert "REFUSED: " in capsys.readouterr().err
