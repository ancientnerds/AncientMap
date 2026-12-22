"""D17 (2026-10-08): the whole picture research on three invented sites, from the population to the
targets, with every Claude answer written by the test in the stamp of the role's registered model.

Offline: Commons is `test_candidate_routes.FakeCommons`, the picture download a stub client.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from candidate_search import judge as CJ  # noqa: E402
from candidate_search import search as CS  # noqa: E402
from image_roles import d59 as D59  # noqa: E402
from image_roles import depicts as DP  # noqa: E402
from image_roles import flow as FL  # noqa: E402
from image_roles import hero_recheck as HR  # noqa: E402
from image_roles import identity as ID  # noqa: E402
from image_roles import prefilter as PF  # noqa: E402
from image_roles import stage as SG  # noqa: E402
from served_image import state as ST  # noqa: E402

from tests.remediation.test_candidate_routes import FLOOR, FakeCommons, Store, item  # noqa: E402

A, B, C = (
    "aaaaaaaa-0000-4000-8000-000000000001",
    "bbbbbbbb-0000-4000-8000-000000000002",
    "cccccccc-0000-4000-8000-000000000003",
)
NOW = "2026-12-22T03:00:00+00:00"  # after D159: the registry's model answers


def jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1600, 900), (90, 90, 90)).save(out, format="JPEG")
    return out.getvalue()


def read_line(site_id: str, name: str, **over: Any) -> dict[str, Any]:
    base = {
        "site_id": site_id, "name": name, "country": "Italy", "site_type": "Tomb", "lat": 40.0,
        "lon": 9.0, "description": f"{name} is a tomb.", "qids": [], "enwiki_titles": [],
        "coord_kind": None, "coord_marker_current": False, "rows": [],
    }  # fmt: skip
    return base | over


class Response:
    status_code = 200

    def __init__(self, content: bytes) -> None:
        self.content = content


class Client:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def get(self, url: str) -> Response:
        self.urls.append(url)
        return Response(jpeg())


def answer(handoff: Path, spec: SG.Spec, texts: dict[str, str]) -> None:
    for line in OH.manifest(handoff):
        OH.write_answer(
            handoff, batch_id=line["batch_id"], stage=spec.name, label=line["label"],
            text=texts[line["label"]], answered_by=f"{spec.role}:{line['batch_id']}",
            model=OH.ANSWER_MODELS[RO.role(spec.role).model], now=lambda: NOW,
        )  # fmt: skip


def search_run(tmp_path: Path) -> Path:
    run = tmp_path / "candidates"
    FL.write_population(
        run,
        [
            read_line(A, "Tomb Alpha", qids=["Q9"], enwiki_titles=["Tomb Alpha"]),
            read_line(B, "Tomb Beta"),
            read_line(C, "Tomb Gamma"),
        ],
    )
    commons = FakeCommons()
    commons.categories["Tomb Alpha (site)"] = ["A-front.jpg", "A-back.jpg"]
    commons.articles["Tomb Alpha"] = {"missing": False, "lead": "A-front.jpg", "files": []}
    commons.hits["Tomb Beta filetype:bitmap"] = ["B-map.jpg"]
    commons.hits["Tomb Gamma filetype:bitmap"] = ["C-good.jpg", "C-better.jpg"]
    store = Store({"Q9": item(p373=["Tomb Alpha (site)"])})
    FL.search(run, commons, entities=store, floor=FLOOR)
    return run


def kinds(run: Path, plan: dict[str, tuple[str, bool]]) -> str:
    """A prefilter answer for each question: `{file: (kind, usable)}`."""
    question = next(iter(SG.load_questions(run, PF.SPEC).values()))
    items = {
        item["label"]: {"kind": plan[item["file"]][0], "usable": plan[item["file"]][1]}
        for item in question.meta["items"]
    }
    return json.dumps({"items": items})


def judged(
    run: Path, spec: SG.Spec, verdicts: dict[tuple[str, str], tuple[str, int | None]]
) -> dict[str, str]:
    """A depicts answer for each site-question: `{(site, file): (verdict, quality)}`."""
    out = {}
    for (_, label), question in SG.load_questions(run, spec).items():
        candidates = {}
        for entry in question.meta["items"]:
            verdict, quality = verdicts[(label, entry["file"])]
            candidates[entry["label"]] = {
                "verdict": verdict,
                "quality": quality,
                "note": f"{verdict} {entry['file']}",
            }
        out[label] = json.dumps({"candidates": candidates})
    return out


def recheck_answers(run: Path, spec: SG.Spec, verdicts: dict[str, str]) -> dict[str, str]:
    out = {}
    for _, label in SG.load_questions(run, spec):
        verdict = verdicts[label]
        shows = "the Treasury at Petra in Jordan" if verdict == "other_site" else "the tomb"
        basis = (
            "commons.wikimedia.org/wiki/File:X.jpg"
            if verdict == "other_site"
            else "the chamber is visible"
        )
        out[label] = json.dumps({"verdict": verdict, "shows": shows, "basis": basis})
    return out


def depicted_run(tmp_path: Path) -> Path:
    """A run after the depicts stage: Alpha has one `depicts` (A-front, 5), Gamma two (C-better 4,
    C-good 3), Beta none (its only picture is a map)."""
    run = search_run(tmp_path)
    FL.pictures(run, Client())
    FL.prefilter_export(run, tmp_path / "h-pre", read=lambda c: jpeg())
    plan = dict.fromkeys(
        ("A-front.jpg", "A-back.jpg", "C-good.jpg", "C-better.jpg"), ("site_photo", True)
    )
    plan["B-map.jpg"] = ("map_or_document", True)
    answer(tmp_path / "h-pre", PF.SPEC, {"pre-0001": kinds(run, plan)})
    SG.import_answers(run, tmp_path / "h-pre", PF.SPEC)
    FL.depicts_export(run, tmp_path / "h-dep", cache=None, read=lambda c: jpeg())
    verdicts = {
        (A, "A-front.jpg"): ("depicts", 5), (A, "A-back.jpg"): ("region_or_type", None),
        (C, "C-good.jpg"): ("depicts", 3), (C, "C-better.jpg"): ("depicts", 4),
    }  # fmt: skip
    answer(tmp_path / "h-dep", DP.SPEC, judged(run, DP.SPEC, verdicts))
    FL.depicts_import(run, tmp_path / "h-dep")
    return run


def recheck_round(tmp_path: Path, run: Path, verdicts: dict[str, str], **kwargs: Any) -> int:
    """Export, answer and import the next re-check round; returns its number."""
    number = FL.next_round(run)
    handoff = tmp_path / f"h-rck-{number}"
    FL.recheck_export(run, handoff, read=lambda p: jpeg(), **kwargs)
    spec = HR.spec_for_round(number)
    answer(handoff, spec, recheck_answers(run, spec, verdicts))
    SG.import_answers(run, handoff, spec)
    return number


def insert_run(tmp_path: Path, name: str, refused: dict[str, tuple[str, str]]) -> Path:
    """An INSERT run that claimed `{site: (file, refusal reason)}` and whose plan refused each:
    its seeds, its claims, its plan's refusals and - for a `not_fetched` - the fetch's failure."""
    run = tmp_path / name
    run.mkdir()
    seeds = [{"site_id": sid, "reason": "no_target_row"} for sid in refused]
    (run / D59.INSERT_SEEDS).write_text(ST.jsonl_text(seeds), encoding="utf-8")
    claims = {
        sid: {"image": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{file}"}
        for sid, (file, _) in refused.items()
    }
    (run / D59.INSERT_CLAIMS).write_text(json.dumps(claims), encoding="utf-8")
    refusals = [{"site_id": sid, "reason": why, "detail": "d"} for sid, (_, why) in refused.items()]
    (run / D59.INSERT_REFUSALS).write_text(ST.jsonl_text(refusals), encoding="utf-8")
    failures = [
        {
            "site_id": sid,
            "commons_file": file,
            "why": f"the fetch failed: {sid}: the fetch of {file!r} names no author, which the "
            "licence 'CC BY-SA 4.0' demands",
        }
        for sid, (file, why) in refused.items()
        if why == "not_fetched"
    ]
    (run / D59.FETCH_FAILURES).write_text(ST.jsonl_text(failures), encoding="utf-8")
    return run


def targets_of(run: Path) -> dict[str, str]:
    lines = (run / CJ.TARGETS).read_text(encoding="utf-8").splitlines()
    return {t["site_id"]: t["commons_file"] for t in map(json.loads, lines)}


class TestTheNextCandidateAfterAnInsertRefusal:
    """A confirmed pick the INSERT lane refuses for a reason that lies in the file (a missing
    credit, an upscale, a file type, a file a row already holds) is not the site's end."""

    def _first_wave(self, tmp_path: Path) -> Path:
        run = depicted_run(tmp_path)
        recheck_round(tmp_path, run, {A: "depicts", C: "depicts"})
        FL.write_targets(run)
        assert targets_of(run) == {A: "A-front.jpg", C: "C-better.jpg"}
        return run

    def test_the_next_ranked_depicts_is_re_checked_and_becomes_the_target(
        self, tmp_path: Path
    ) -> None:
        run = self._first_wave(tmp_path)
        insert = insert_run(tmp_path, "insert-1", {C: ("C-better.jpg", "not_fetched")})
        refused = D59.refused_files([insert])
        assert list(refused) == [(C, "C-better.jpg")]
        assert refused[(C, "C-better.jpg")]["insert_refusal"] == "not_fetched"
        # the targets are not written while the site's next candidate waits for its re-check
        with pytest.raises(SG.StageError, match="wait for a re-check round"):
            FL.write_targets(run, refused)
        assert recheck_round(tmp_path, run, {C: "depicts"}, refused=refused) == 2
        asked = SG.load_questions(run, HR.spec_for_round(2))
        assert [(q.meta["site_id"], q.meta["file"]) for q in asked.values()] == [(C, "C-good.jpg")]
        summary = FL.write_targets(run, refused)
        assert summary["sites_to_fetch"] == 2 and summary["insert_refused"] == 1
        assert targets_of(run) == {A: "A-front.jpg", C: "C-good.jpg"}

    def test_a_site_with_no_candidate_left_loses_its_target_line(self, tmp_path: Path) -> None:
        run = self._first_wave(tmp_path)
        insert = insert_run(tmp_path, "insert-1", {C: ("C-better.jpg", "already_holds_the_file")})
        refused = D59.refused_files([insert])
        recheck_round(tmp_path, run, {C: "region_or_type"}, refused=refused)
        summary = FL.write_targets(run, refused)
        assert targets_of(run) == {A: "A-front.jpg"}
        assert (summary["sites_to_fetch"], summary["exhausted"]) == (1, 1)
        with pytest.raises(FL.FlowError, match="no site waits"):
            FL.recheck_export(run, tmp_path / "h-x", read=lambda p: jpeg(), refused=refused)

    def test_a_refusal_that_speaks_of_the_site_passes_nothing_over(self, tmp_path: Path) -> None:
        run = self._first_wave(tmp_path)
        insert = insert_run(tmp_path, "insert-1", {C: ("C-better.jpg", "retired")})
        assert D59.refused_files([insert]) == {}
        with pytest.raises(FL.FlowError, match="no site waits"):
            FL.recheck_export(run, tmp_path / "h-x", read=lambda p: jpeg(), refused={})

    def test_a_pick_a_later_run_wrote_or_whose_fetch_got_no_answer_stays_the_target(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        """The runs are read together and a refusal only by the fetch's own word: the pick the
        retry run plans is live, and a download that got no answer says nothing about the file."""
        from image_roles import run as CLI

        run = self._first_wave(tmp_path)
        refusing = insert_run(tmp_path, "insert-1", {C: ("C-better.jpg", "not_fetched")})
        retry = insert_run(tmp_path, "insert-1b", {C: ("C-better.jpg", "not_fetched")})
        (retry / D59.INSERT_REFUSALS).write_text("", encoding="utf-8")
        (retry / "chunk-001").mkdir()
        (retry / "chunk-001" / "INSERT.jsonl").write_text(
            ST.jsonl_text([{"site_id": C}]), encoding="utf-8"
        )
        assert D59.refused_files([refusing, retry]) == {}
        runs = ["--insert-run", str(refusing), str(retry)]
        assert CLI.main(["write-targets", "--run-dir", str(run), *runs]) == 0
        assert json.loads(capsys.readouterr().out)["insert_refused"] == 0
        assert targets_of(run) == {A: "A-front.jpg", C: "C-better.jpg"}
        throttled = insert_run(tmp_path, "insert-2", {C: ("C-better.jpg", "not_fetched")})
        line = {
            "site_id": C,
            "commons_file": "C-better.jpg",
            "why": "the fetch failed: HTTP 503: u",
        }
        (throttled / D59.FETCH_FAILURES).write_text(ST.jsonl_text([line]), encoding="utf-8")
        assert D59.refused_files([throttled]) == {}
        with pytest.raises(FL.FlowError, match="no site waits"):
            FL.recheck_export(
                run, tmp_path / "h-x", read=lambda p: jpeg(), refused=D59.refused_files([throttled])
            )

    def test_the_command_line_names_the_insert_runs(self, tmp_path: Path, capsys: Any) -> None:
        from image_roles import run as CLI

        run = self._first_wave(tmp_path)
        insert = insert_run(tmp_path, "insert-1", {C: ("C-better.jpg", "not_fetched")})
        argv = ["--run-dir", str(run), "--insert-run", str(insert)]
        assert CLI.main(["write-targets", *argv]) == 1
        assert "wait for a re-check round" in capsys.readouterr().err
        cache = tmp_path / "wiki"
        cache.mkdir()
        (cache / "INDEX.jsonl").write_text("", encoding="utf-8")
        handoff = tmp_path / "h-cli"
        export = ["recheck-export", *argv, "--handoff", str(handoff), "--wiki-cache", str(cache)]
        assert CLI.main(export) == 0
        printed = json.loads(capsys.readouterr().out)
        assert (printed["round"], printed["picks"]) == (2, 1)
        spec = HR.spec_for_round(2)
        answer(handoff, spec, recheck_answers(run, spec, {C: "depicts"}))
        SG.import_answers(run, handoff, spec)
        assert CLI.main(["write-targets", *argv]) == 0
        assert targets_of(run)[C] == "C-good.jpg"
        args = CLI.build_parser().parse_args(
            ["recheck-export", "--run-dir", "r", "--handoff", "h", "--insert-run", "i1", "i2"]
        )
        assert args.insert_run == [Path("i1"), Path("i2")]


class TestTheChain:
    def test_the_population_is_written_with_its_counts(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        population = [json.loads(x) for x in (run / "POPULATION.jsonl").read_text().splitlines()]
        assert [p["site_id"] for p in population] == [A, B, C]
        assert population[0]["qid"] == "Q9" and population[1]["qid"] is None

    def test_the_search_ran_every_route_the_sites_have(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        rows = {
            json.loads(x)["site_id"]: json.loads(x)
            for x in (run / CS.CANDIDATES).read_text().splitlines()
        }
        # the lead image is also in the category: the first route that names a file keeps it
        assert {c["route"] for c in rows[A]["candidates"]} == {"p373"}
        assert [c["file"] for c in rows[B]["candidates"]] == ["B-map.jpg"]

    def test_the_pictures_are_fetched_and_recorded_with_their_paths(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        client = Client()
        summary = FL.pictures(run, client)
        assert summary == {"sites": 3, "pictures": 5, "refused": 0}
        sites = [json.loads(x) for x in (run / FL.PICTURES).read_text().splitlines()]
        assert all(Path(c["path"]).is_file() for s in sites for c in s["candidates"])
        with pytest.raises(ST.StateError, match="written once"):
            FL.pictures(run, client)

    def test_from_the_population_to_the_targets(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        FL.pictures(run, Client())
        # ---- the prefilter (Haiku): Beta's only picture is a map
        pre_handoff = tmp_path / "h-pre"
        assert FL.prefilter_export(run, pre_handoff, read=lambda c: jpeg())["questions"] == 1
        plan = dict.fromkeys(
            ("A-front.jpg", "A-back.jpg", "C-good.jpg", "C-better.jpg"), ("site_photo", True)
        )
        plan["B-map.jpg"] = ("map_or_document", True)
        answer(pre_handoff, PF.SPEC, {"pre-0001": kinds(run, plan)})
        SG.import_answers(run, pre_handoff, PF.SPEC)
        # ---- the depicts role (Sonnet): only the survivors are asked, Beta is not
        dep_handoff = tmp_path / "h-dep"
        summary = FL.depicts_export(run, dep_handoff, cache=None, read=lambda c: jpeg())
        assert summary["sites"] == 2 and summary["left_out"] == 0
        assert {label for _, label in SG.load_questions(run, DP.SPEC)} == {A, C}
        verdicts = {
            (A, "A-front.jpg"): ("depicts", 5), (A, "A-back.jpg"): ("region_or_type", None),
            (C, "C-good.jpg"): ("depicts", 3), (C, "C-better.jpg"): ("depicts", 4),
        }  # fmt: skip
        answer(dep_handoff, DP.SPEC, judged(run, DP.SPEC, verdicts))
        done = FL.depicts_import(run, dep_handoff)
        assert (
            done["verdicts"] == {"depicts": 3, "region_or_type": 1}
            and done["sites_with_depicts"] == 2
        )
        rows = [json.loads(x) for x in (run / CJ.VERDICTS).read_text().splitlines()]
        assert {r["file"]: r["width"] for r in rows}["A-front.jpg"] == 3000
        # ---- the hero re-check (Opus), round 1: the best pick of each site
        one = HR.spec_for_round(1)
        h1 = tmp_path / "h-rck-1"
        got = FL.recheck_export(run, h1, read=lambda p: jpeg())
        assert (got["round"], got["picks"]) == (1, 2)
        assert {label for _, label in SG.load_questions(run, one)} == {A, C}
        picked = {q.meta["site_id"]: q.meta["file"] for q in SG.load_questions(run, one).values()}
        assert picked == {A: "A-front.jpg", C: "C-better.jpg"}
        answer(h1, one, recheck_answers(run, one, {A: "depicts", C: "other_site"}))
        SG.import_answers(run, h1, one)
        # ---- round 2: only Gamma waits, with its next candidate
        two = HR.spec_for_round(2)
        h2 = tmp_path / "h-rck-2"
        got = FL.recheck_export(run, h2, read=lambda p: jpeg())
        assert (got["round"], got["picks"]) == (2, 1)
        assert [q.meta["file"] for q in SG.load_questions(run, two).values()] == ["C-good.jpg"]
        # targets are refused while round 2 is unanswered
        with pytest.raises(SG.StageError, match="wait for a re-check round"):
            FL.write_targets(run)
        answer(h2, two, recheck_answers(run, two, {C: "depicts"}))
        SG.import_answers(run, h2, two)
        with pytest.raises(FL.FlowError, match="no site waits"):
            FL.recheck_export(run, tmp_path / "h-rck-3", read=lambda p: jpeg())
        # ---- the targets
        summary = FL.write_targets(run)
        assert summary["sites_to_fetch"] == 2
        targets = {
            t["site_id"]: t for t in map(json.loads, (run / CJ.TARGETS).read_text().splitlines())
        }
        assert targets[A]["commons_file"] == "A-front.jpg" and targets[A]["quality"] == 5
        assert targets[C]["commons_file"] == "C-good.jpg"  # the better one was an other_site
        # ---- the pictures go once the targets stand, their hashes stay
        gone = FL.prune_pictures(run)
        assert gone["pictures"] == 5 and not (run / "pictures").exists()
        sums = [json.loads(x) for x in (run / FL.PICTURES_SHA).read_text().splitlines()]
        assert len(sums) == 5 and all(len(s["sha256"]) == 64 for s in sums)

    def test_pictures_are_not_pruned_while_the_targets_are_unwritten(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        FL.pictures(run, Client())
        with pytest.raises(FL.FlowError, match="targets are not written yet"):
            FL.prune_pictures(run)
        assert (run / "pictures").is_dir()

    def test_the_depicts_role_needs_the_prefilter_first(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        FL.pictures(run, Client())
        with pytest.raises(SG.StageError, match="import the stage first"):
            FL.depicts_export(run, tmp_path / "h", cache=None, read=lambda c: jpeg())

    def test_a_fetched_site_the_population_does_not_hold_stops_the_depicts_export(
        self, tmp_path: Path
    ) -> None:
        run = search_run(tmp_path)
        FL.pictures(run, Client())
        pre_handoff = tmp_path / "h-pre"
        FL.prefilter_export(run, pre_handoff, read=lambda c: jpeg())
        plan = dict.fromkeys(
            ("A-front.jpg", "A-back.jpg", "C-good.jpg", "C-better.jpg", "B-map.jpg"),
            ("site_photo", True),
        )
        answer(pre_handoff, PF.SPEC, {"pre-0001": kinds(run, plan)})
        SG.import_answers(run, pre_handoff, PF.SPEC)
        kept = [x for x in (run / "POPULATION.jsonl").read_text().splitlines() if A not in x]
        (run / "POPULATION.jsonl").write_text("\n".join(kept) + "\n", encoding="utf-8")
        with pytest.raises(FL.FlowError, match="no site record in the population"):
            FL.depicts_export(run, tmp_path / "h-dep", cache=None, read=lambda c: jpeg())

    def test_a_third_stage_downloads_nothing_while_two_hold_their_pictures(
        self, tmp_path: Path
    ) -> None:
        for name in ("d17-2026-12-22-s01", "d17-2026-12-22-s02", "candidates-2026-10-06"):
            (tmp_path / name / "pictures").mkdir(parents=True)
        run = search_run(tmp_path).rename(tmp_path / "d17-2026-12-22-s03")
        client = Client()
        with pytest.raises(FL.FlowError, match="2 stages still hold .*s01, d17-2026-12-22-s02"):
            FL.pictures(run, client)
        assert client.urls == []
        (tmp_path / "d17-2026-12-22-s01" / "pictures").rmdir()  # stage 01 is pruned
        assert FL.pictures(run, client)["pictures"] == 5

    def test_a_run_that_is_no_stage_is_not_counted_against_the_stages(self, tmp_path: Path) -> None:
        for number in (1, 2):
            (tmp_path / f"d17-2026-12-22-s0{number}" / "pictures").mkdir(parents=True)
        assert FL.pictures(search_run(tmp_path), Client())["pictures"] == 5

    def test_every_picture_handoff_is_pruned_once_its_stage_is_imported(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from image_roles import run as CLI

        run = depicted_run(tmp_path)
        recheck_round(tmp_path, run, {A: "depicts", C: "other_site"})
        FL.recheck_export(run, tmp_path / "h-rck-2", read=lambda p: jpeg())
        argv = ["prune-handoff", "--run-dir", str(run), "--handoff"]
        done = [str(tmp_path / name) for name in ("h-pre", "h-dep", "h-rck-1")]
        assert CLI.main([*argv, *done]) == 0
        printed = json.loads(capsys.readouterr().out)
        assert [p["stage"] for p in printed] == [
            "image-prefilter",
            "image-depicts",
            "image-recheck",
        ]
        assert [p["pictures"] for p in printed] == [5, 4, 2]
        assert not any((Path(h) / "images").exists() for h in done)
        # round 2 is not answered: its pictures stay, and the run's own pictures are untouched
        assert CLI.main([*argv, str(tmp_path / "h-rck-2")]) == 1
        assert "import the stage first" in capsys.readouterr().err
        assert (tmp_path / "h-rck-2" / "images").is_dir() and (run / "pictures").is_dir()

    def test_the_last_round_is_pruned_like_the_others_and_a_refusal_deletes_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from image_roles import run as CLI

        run = depicted_run(tmp_path)
        recheck_round(tmp_path, run, {A: "depicts", C: "other_site"})
        recheck_round(tmp_path, run, {C: "depicts"})  # no further round is exported
        argv = ["prune-handoff", "--run-dir", str(run), "--handoff"]
        done = [tmp_path / name for name in ("h-dep", "h-rck-1", "h-rck-2")]
        assert CLI.main([*argv, *map(str, done), str(tmp_path / "h-elsewhere")]) == 1
        assert "the handoff of no stage" in capsys.readouterr().err
        assert all((handoff / "images").is_dir() for handoff in done)
        assert CLI.main([*argv, *map(str, done)]) == 0
        assert [p["pictures"] for p in json.loads(capsys.readouterr().out)] == [4, 2, 1]
        assert not any((handoff / "images").exists() for handoff in done)

    def test_a_run_step_without_its_input_names_the_step_before(self, tmp_path: Path) -> None:
        with pytest.raises(FL.FlowError, match="run the step before it"):
            FL.pictures(tmp_path, Client())


class TestThePicksOfTheRecheck:
    def test_a_pick_carries_the_site_its_picture_and_its_cached_wikipedia_page(
        self, tmp_path: Path
    ) -> None:
        run = search_run(tmp_path)
        FL.pictures(run, Client())

        class Cache:
            def file_of(self, site_id: str) -> Path | None:
                return Path(f"C:/cache/{site_id}.json") if site_id == A else None

        rows = [
            {
                "site_id": A,
                "file": "A-front.jpg",
                "note": "the tomb",
                "answered_by": "image_depicts:dep-0001",
            },
            {
                "site_id": C,
                "file": "C-good.jpg",
                "note": "the wall",
                "answered_by": "image_depicts:dep-0001",
            },
        ]
        picks = FL._picks_for(run, rows, Cache())
        assert [p["site_id"] for p in picks] == [A, C]
        assert picks[0]["wikipedia_cache_file"] == "C:/cache/" + A + ".json"
        assert picks[1]["wikipedia_cache_file"] is None
        assert Path(picks[0]["path"]).is_file() and picks[0]["name"] == "Tomb Alpha"

    def test_picks_from_a_file_are_told_the_cached_page_of_their_site(self, tmp_path: Path) -> None:
        """The old targets (`pool-picks`) come without a cache file; the export adds the site's."""
        run = tmp_path / "pool"
        FL.write_population(run, [read_line(A, "Tomb Alpha")])

        class Cache:
            def file_of(self, site_id: str) -> Path | None:
                return Path(f"C:/cache/{site_id}.json")

        pick = {
            "site_id": A, "name": "Tomb Alpha", "lat": 40.0, "lon": 9.0, "file": "A-front.jpg",
            "path": "unused", "picture_url": "https://example.org/a.jpg", "note": "the tomb",
            "answered_by": "mcode-judge-1",
        }  # fmt: skip
        FL.recheck_export(
            run, tmp_path / "h", cache=Cache(), picks=[pick], read=lambda _pick: jpeg()
        )
        (question,) = SG.load_questions(run, HR.spec_for_round(1)).values()
        assert f"C:/cache/{A}.json" in question.prompt

    def test_a_pick_without_a_site_or_a_picture_is_refused(self, tmp_path: Path) -> None:
        run = search_run(tmp_path)
        FL.pictures(run, Client())
        with pytest.raises(FL.FlowError, match="no site record or no picture"):
            FL._picks_for(
                run, [{"site_id": A, "file": "Nope.jpg", "note": "n", "answered_by": "x"}], None
            )


class TestTheIdentityStep:
    def _run(self, tmp_path: Path) -> Path:
        run = tmp_path / "c"
        FL.write_population(
            run,
            [
                read_line(A, "Pukara de Quitor", qids=["Q1"], enwiki_titles=["Pukara de Quitor"]),
                read_line(B, "Nameless"),
                read_line(C, "Fine Site", qids=["Q2"], enwiki_titles=["Fine Site"]),
            ],
        )
        return run

    def _store(self) -> Store:
        def entity(label: str, lat: float) -> dict[str, Any]:
            return {
                "id": "Q", "labels": {"en": {"value": label}}, "aliases": {},
                "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": lat, "longitude": 9.0}}}, "rank": "normal"}]},
            }  # fmt: skip

        return Store({"Q1": entity("Pukara de Quitor", 45.0), "Q2": entity("Fine Site", 40.0)})

    def test_verify_asks_the_flagged_sites_and_research_the_nameless(self, tmp_path: Path) -> None:
        run = self._run(tmp_path)
        verify = FL.identity_export(
            run, tmp_path / "h-v", "verify", entities=self._store(), cache=None
        )
        assert verify["sites"] == 1 and verify["role"] == "web_verifier"
        research = FL.identity_export(
            run, tmp_path / "h-r", "research", entities=self._store(), cache=None
        )
        assert research["sites"] == 1
        assert [
            q.meta["sites"][0]["site_id"] for q in SG.load_questions(run, ID.RESEARCH_SPEC).values()
        ] == [B]

    def test_a_mode_with_no_site_to_ask_is_refused_by_name(self, tmp_path: Path) -> None:
        run = tmp_path / "c"
        FL.write_population(
            run, [read_line(A, "Fine Site", qids=["Q2"], enwiki_titles=["Fine Site"])]
        )
        with pytest.raises(FL.FlowError, match="no site to verify"):
            FL.identity_export(run, tmp_path / "h", "verify", entities=self._store(), cache=None)
        with pytest.raises(FL.FlowError, match="no site to research"):
            FL.identity_export(run, tmp_path / "h2", "research", entities=self._store(), cache=None)

    def test_a_site_a_first_search_found_nothing_for_is_researched_too(
        self, tmp_path: Path
    ) -> None:
        run = self._run(tmp_path)
        got = FL.identity_export(
            run, tmp_path / "h-r", "research", entities=self._store(), cache=None, found_nothing=[C]
        )
        assert got["sites"] == 2

    def test_a_site_the_verify_stage_asks_about_is_not_researched_as_well(
        self, tmp_path: Path
    ) -> None:
        """A (flagged) is in the verify export; a first search that found nothing for it must not
        put it into the research export too: `identity_apply` would refuse the double answer."""
        run = self._run(tmp_path)
        FL.identity_export(run, tmp_path / "h-v", "verify", entities=self._store(), cache=None)
        got = FL.identity_export(
            run,
            tmp_path / "h-r",
            "research",
            entities=self._store(),
            cache=None,
            found_nothing=[A, C],
        )
        researched = {
            s["site_id"]
            for q in SG.load_questions(run, ID.RESEARCH_SPEC).values()
            for s in q.meta["sites"]
        }
        assert got["sites"] == 2 and A not in researched and researched == {B, C}

    def test_an_item_nobody_holds_stops_the_verify_export(self, tmp_path: Path) -> None:
        run = self._run(tmp_path)
        with pytest.raises(FL.FlowError, match="in neither the harvest nor its delta"):
            FL.identity_export(run, tmp_path / "h", "verify", entities=Store({}), cache=None)

    def test_the_answers_are_merged_into_a_second_population(self, tmp_path: Path) -> None:
        run = self._run(tmp_path)
        FL.identity_export(run, tmp_path / "h-v", "verify", entities=self._store(), cache=None)
        text = json.dumps(
            {
                "sites": {
                    A: {
                        "qid": "Q77", "qid_status": "wrong", "enwiki_title": "Pukara de Quitor",
                        "enwiki_status": "confirmed", "commons_category": "Pukara de Quitor",
                        "local_names": ["Pukara"], "evidence": ["https://www.wikidata.org/wiki/Q77"],
                        "note": "the item is the town",
                    }
                }
            }
        )  # fmt: skip
        answer(tmp_path / "h-v", ID.VERIFY_SPEC, {"idv-0001": text})
        SG.import_answers(run, tmp_path / "h-v", ID.VERIFY_SPEC)
        got = FL.identity_apply(run, SG.read_results(run, ID.VERIFY_SPEC))
        assert got["answered"] == 1 and got["changed"] == 1 and got["with_commons_category"] == 1
        merged = {
            json.loads(x)["site_id"]: json.loads(x)
            for x in (run / FL.POPULATION_2).read_text().splitlines()
        }
        assert merged[A]["qid"] == "Q77" and merged[A]["local_names"] == ["Pukara"]
        assert FL._population(run)[0]["qid"] == "Q77"  # the later steps read the merged population

    def test_an_answer_for_a_site_outside_the_population_is_refused(self, tmp_path: Path) -> None:
        run = self._run(tmp_path)
        row = {"sites": {"zzz": {}}, "answered_by": "x", "model": "m"}
        with pytest.raises(FL.FlowError, match="outside the population"):
            FL.identity_apply(run, [row])

    def test_a_claude_pass_excludes_a_file_a_minimax_pass_never_does(self, tmp_path: Path) -> None:
        verdicts = tmp_path / "VERDICTS.jsonl"
        rows = [
            {
                "site_id": "a",
                "file": "claude-no.jpg",
                "verdict": "other_site",
                "model": OH.SONNET_MODEL,
            },
            {
                "site_id": "a",
                "file": "minimax-no.jpg",
                "verdict": "other_site",
                "model": OH.MINIMAX_MODEL,
            },
            {
                "site_id": "a",
                "file": "claude-yes.jpg",
                "verdict": "depicts",
                "model": OH.SONNET_MODEL,
            },
        ]
        verdicts.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        assert FL.judged_not_depicts([verdicts]) == {"a": ["claude-no.jpg"]}


def served_state(tmp_path: Path, heroes: dict[str, list[tuple[int, str]]]) -> ST.State:
    """A fresh read whose sites serve the given hero rows: `{site: [(image id, Commons file)]}`."""
    run = tmp_path / "served"
    run.mkdir()
    data = {
        "read_at": NOW,
        "sites": [
            {"id": sid, "name": f"Site {sid}", "country": "Italy", "site_type": "Tomb", "lat": 41.5, "lon": 12.5, "thumbnail_url": None}
            for sid in heroes
        ],
        "images": [
            {"id": image_id, "site_id": sid, "filename": f"{image_id}.webp", "title": file, "original_url": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{file}", "commons_page_url": None, "is_hero": True, "is_lead": False, "is_excluded": False, "sort_order": 0, "file_size_bytes": 1}
            for sid, rows in heroes.items()
            for image_id, file in rows
        ],
        "retired": [],
    }  # fmt: skip
    ST.write_read(run / "READ.json", data)
    return ST.load_read(run / "READ.json")


class TestThePoolStep:
    def test_the_old_pictures_are_the_input_of_the_same_steps(self, tmp_path: Path) -> None:
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        run = tmp_path / "pool"
        FL.write_population(run, [read_line("a", "Site a"), read_line("b", "Site b")])
        got = FL.pool(run, old)
        assert got == {"sites": 1, "pictures": 1, "pictures_gone": 2}
        sites = [json.loads(x) for x in (run / FL.PICTURES).read_text().splitlines()]
        assert [s["site_id"] for s in sites] == ["a"]
        picks, left_out = FL.pool_picks(run, old, served_state(tmp_path, {"b": []}), {})
        assert [p["file"] for p in picks] == ["Here.jpg"] and left_out == []

    def test_a_written_hero_is_re_checked_with_the_site_record_of_the_read(
        self, tmp_path: Path
    ) -> None:
        """The old target of site a was written as a live hero, so a is not in the population (b is):
        the pick comes from the read - name, point - and not from `POPULATION.jsonl`."""
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        run = tmp_path / "pool"
        FL.write_population(run, [read_line("b", "Site b")])
        state = served_state(tmp_path, {"a": [(5, "Here.jpg")], "b": []})
        ((pick,), left_out) = FL.pool_picks(run, old, state, {})
        assert left_out == []
        assert (pick["site_id"], pick["file"], pick["name"], pick["lat"]) == (
            "a",
            "Here.jpg",
            "Site a",
            41.5,
        )

    def test_a_target_that_is_neither_pooled_nor_a_live_hero_is_no_pick(
        self, tmp_path: Path
    ) -> None:
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        run = tmp_path / "pool"
        FL.write_population(run, [read_line("b", "Site b")])
        state = served_state(tmp_path, {"a": [(5, "Other.jpg")], "b": []})
        assert FL.pool_picks(run, old, state, {}) == ([], [])

    GIVEN_UP = {("a", "Here.jpg"): "refused: names another width than the lane's 1280 px"}

    def _without_pictures(self, tmp_path: Path) -> Path:
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        for picture in (old / "pictures").iterdir():
            picture.unlink()
        return old

    def test_a_target_no_page_serves_and_no_rendering_exists_for_is_left_out_by_name(
        self, tmp_path: Path
    ) -> None:
        """Qasr Qaroun (3ac3c796): the site shows nothing, its old target is stored at a width the
        lane does not show, and the re-download recorded that. The step names it and goes on."""
        old = self._without_pictures(tmp_path)
        run = tmp_path / "stage"
        FL.write_population(run, [read_line("a", "Site a")])
        picks, left_out = FL.pool_picks(run, old, served_state(tmp_path, {"a": []}), self.GIVEN_UP)
        assert picks == []
        assert left_out == [
            {"site_id": "a", "file": "Here.jpg", "reason": self.GIVEN_UP[("a", "Here.jpg")]}
        ]

    def test_a_missing_rendering_the_re_download_has_not_given_up_on_stops_the_step(
        self, tmp_path: Path
    ) -> None:
        old = self._without_pictures(tmp_path)
        run = tmp_path / "stage"
        FL.write_population(run, [read_line("a", "Site a")])
        with pytest.raises(FL.PL.PoolError, match="repicture.py --need recheck"):
            FL.pool_picks(run, old, served_state(tmp_path, {"a": []}), {})

    def test_a_live_hero_without_a_rendering_is_never_left_out(self, tmp_path: Path) -> None:
        """A written hero must be judged: its missing picture stops the step even where the
        re-download gave it up."""
        old = self._without_pictures(tmp_path)
        run = tmp_path / "stage"
        FL.write_population(run, [read_line("b", "Site b")])
        state = served_state(tmp_path, {"a": [(5, "Here.jpg")], "b": []})
        with pytest.raises(FL.PL.PoolError, match="the picture of target 'Here.jpg' is gone"):
            FL.pool_picks(run, old, state, self.GIVEN_UP)

    def test_a_rendering_on_disk_is_a_pick_whatever_an_old_manifest_says(
        self, tmp_path: Path
    ) -> None:
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        run = tmp_path / "stage"
        FL.write_population(run, [read_line("a", "Site a")])
        picks, left_out = FL.pool_picks(run, old, served_state(tmp_path, {"a": []}), self.GIVEN_UP)
        assert [p["file"] for p in picks] == ["Here.jpg"] and left_out == []

    def test_a_stage_site_s_old_depicts_the_fresh_search_did_not_find_blocks_no_denial(
        self, tmp_path: Path
    ) -> None:
        """Part F in a D17 stage run: site a is in the stage, MiniMax called `Here.jpg` depicts in
        the old pool, the stage's own search never judged that file. It is no page's picture, so
        the denial list is made (and is empty)."""
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        run = tmp_path / "stage"
        FL.write_population(run, [read_line("a", "Site a")])
        for name in (PF.SPEC.result_file, FL.VERDICTS):
            (run / name).write_text("", encoding="utf-8")
        assert FL.denied(run, old, served_state(tmp_path, {"a": []})) == []

    def _denial_run(self, tmp_path: Path, verdict: str | None) -> tuple[Path, Path, ST.State]:
        from tests.remediation.test_candidate_routes import _pool_run

        old = _pool_run(tmp_path)
        run = tmp_path / "pool"
        FL.write_population(run, [read_line("b", "Site b")])
        for name in (PF.SPEC.result_file, FL.VERDICTS):
            (run / name).write_text("", encoding="utf-8")
        if verdict is not None:
            row = {
                "verdict": verdict,
                "shows": "a coin of another town",
                "basis": "https://commons.wikimedia.org/wiki/File:Here.jpg",
                "answered_by": "adversarial:rck-01-001",
                "model": OH.OPUS_MODEL,
                "meta": {"site_id": "a", "file": "Here.jpg", "round": 1},
            }
            (run / "RECHECK_01.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        return old, run, served_state(tmp_path, {"a": [(5, "Here.jpg")], "b": []})

    def test_a_written_hero_the_recheck_rejects_is_denied(self, tmp_path: Path) -> None:
        old, run, state = self._denial_run(tmp_path, "other_site")
        got = FL.denied(run, old, state)
        assert [(h["image_id"], h["site_id"], h["verdict"]) for h in got] == [
            (5, "a", "rejected by the re-check")
        ]
        assert got[0]["shows"] == "a coin of another town"

    def test_a_written_hero_the_recheck_confirms_is_not_denied(self, tmp_path: Path) -> None:
        old, run, state = self._denial_run(tmp_path, "depicts")
        assert FL.denied(run, old, state) == []

    def test_a_written_hero_nobody_re_checked_is_refused_by_name(self, tmp_path: Path) -> None:
        old, run, state = self._denial_run(tmp_path, None)
        with pytest.raises(FL.FlowError, match="no Claude re-check judged"):
            FL.denied(run, old, state)

    def test_a_target_the_run_re_checked_already_is_not_asked_a_second_time(
        self, tmp_path: Path
    ) -> None:
        """One candidate judged twice with two verdicts stops every later step, so a target this
        run's re-check holds a row for is named with that verdict and is no pick - a hero as well
        as the old target a stage re-checked as its own pick before part F."""
        old, run, state = self._denial_run(tmp_path, "other_site")
        picks, left_out = FL.pool_picks(run, old, state, {})
        assert picks == []
        assert left_out == [
            {
                "site_id": "a",
                "file": "Here.jpg",
                "reason": "re-checked in this run already: other_site",
            }
        ]
        # the row that exists is the one the denial reads
        assert [h["image_id"] for h in FL.denied(run, old, state)] == [5]
