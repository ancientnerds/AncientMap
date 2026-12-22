"""The identity package's command line: D13 re-targets, D20 scope window, D23 names, missing links.

Four lanes (`--lane`), each with question stages answered by Claude agents through
`opus_handoff.py` and a write chain run through the shared writers. Everything here reads the
discovery's files (`output/remediation/final-2026-10-08/identity/`, gitignored) and writes beside them;
nothing writes to production - the writes are `mechanical/apply.py --lane ...`, the link step's
`step` command and the chunk writer, each with the gates in the order emit, check, verify, rehearse,
probe-guards, apply, read-back, rehearse-rollback.

    PY=./.venv/Scripts/python.exe; I=scripts/remediation/identity; H=scripts/remediation/opus_handoff.py

`--lane` (and `--kind` of lane names) come before the subcommand; `--stage`, `--stage-dir`,
`--as-role` and the other options belong to the subcommand and come after it
(`tests/remediation/test_identity_b_run.py` parses every command line below).

    # a question stage (--lane retarget --stage retarget-web | retarget-recheck,
    #                   --lane scope-window --stage scope-window-web | scope-window-recheck,
    #                   --lane names --stage name-clean-web | name-clean-recheck | spoken-model,
    #                   --lane ids --stage ids-web | ids-confirm | ids-settle)
    $PY $I/run.py --lane L export --stage S --handoff DIR [--pilot N | --sites-file F]
    #   retarget-web: `--leads FILE` puts the site review's identity findings into the questions
    #   (site_review/run.py findings --aspect identity --out FILE; its --ids file is funnel.py --extra)
    $PY $I/run.py --lane retarget export --stage retarget-web --handoff DIR --leads FILE
    $PY $I/run.py --lane L brief --stage S --round r1 --batch-id r1-b01       # the agent's brief
    $PY $I/run.py --lane L check-answer --stage S --round r1 --batch-id B --label SITE --text-file F
    $PY $H validate --dir DIR                        # every question answered, in shape, by the role
    $PY $I/run.py --lane L import --stage S --round r1 --calibration ID       # needs a passed verdict
    #   (no --calibration for a role standing by owner decision D159/D154: every role on Opus 5.6)
    $PY $I/run.py --lane L export-reask --stage S --handoff DIR2              # the held sites, r2/r3
    $PY $I/run.py --lane L status --stage S
    # D20 only: the decided sites a wave's plan skipped `entry-moved`, asked again on their entry as
    # a discovery read after that plan holds it (export.py, scope_window.py first); then, for the
    # re-check stage, the retirements whose re-check was answered before that new web answer
    $PY $I/run.py --lane scope-window export-moved --stage scope-window-web --handoff DIR3
    $PY $I/run.py --lane scope-window export-moved --stage scope-window-recheck --handoff DIR4

    # a pilot is a first round; once it is imported, `export` again asks the sites never asked (a
    # follow-on round); a held site is asked again at most twice (`export-reask`)
    # names: pass --exclude-retarget to both name-clean stages (D13 first: `--lane retarget result`)
    $PY $I/run.py --lane names export --stage name-clean-web --handoff DIR --exclude-retarget
    $PY $I/run.py --lane names export --stage name-clean-recheck --handoff DIR --exclude-retarget

    # names: --hard asks no comma-only name and none that is already its item's English form; --hold
    # leaves out the sites whose identity is open (one id per line, may be given more than once)
    $PY $I/run.py --lane names export --stage name-clean-web --handoff DIR --hard --hold OPEN.txt

    # ids: the leads first (Wikimedia, serial, resumable), then the three stages; --findings is what
    # `site_review/run.py findings --aspect identity --out FILE` wrote, the same file for all of them
    $PY $I/run.py --lane ids candidates --findings FILE
    # --exclude-retarget leaves out the records of D13's funnel until D13 is through with them
    $PY $I/run.py --lane ids export --stage ids-web --handoff DIR --findings FILE --exclude-retarget
    $PY $I/run.py --lane ids result --findings FILE   # RESULT, DUPLICATES, UNPLACED, OPEN_IDENTITY, CLOSING
    # a site the review flagged again after its answer (also --lane names, with the name findings), or
    # one another lane changed after its answer; on an export read after that:
    $PY $I/run.py --lane ids export-moved --stage ids-web --handoff DIR --findings FILE
    $PY $I/run.py --lane ids export-moved --stage ids-confirm --handoff DIR   # then ids-settle
    $PY $I/run.py --lane ids wave --wave W [--limit 100]
    $PY $I/run.py --lane ids plan-links --wave W
    $PY $I/run.py --lane ids step check|rehearse|probe-guards|apply|verify|rehearse-rollback --wave W
    $PY $I/run.py --lane ids verify --wave W            # read-only: every site as planned; run result again

    # the result and the lists the other lanes read; every wave's skips are in WAVE_SKIPS.jsonl
    $PY $I/run.py --lane retarget result  # RESULT, RETIRE_LIST, MERGE_LIST, OWNER_LIST, MODERN_TEXT
    $PY $I/run.py --lane scope-window result
    $PY $I/run.py --lane names --kind clean result --findings FILE   # and CLOSING for the goal status

    # one wave: select, plan against a read-only live read, then the lane's own gates
    $PY $I/run.py --lane retarget wave --wave W [--limit 100]
    $PY $I/run.py --lane retarget plan-links --wave W        # the link step (links + source_url)
    $PY $I/run.py --lane retarget step check|rehearse|probe-guards|apply|verify|rehearse-rollback --wave W
    $PY $I/run.py --lane retarget plan-names --wave W        # after the link step landed
    $PY scripts/remediation/mechanical/apply.py --lane retarget-name-W --emit ...   # the name lane
    $PY scripts/remediation/gallery_audit/chunk_writer.py DIR/alias/chunk-001 --check ...  # the alias
    $PY $I/run.py --lane retarget verify --wave W            # read-only: plan = data, 0 deviations
    # a stage is recorded done only when production reads back as landed for it (never a skipped site)
    $PY $I/run.py --lane retarget chain-done --wave W --stage-name links --stamp STAMP [--sites ID ...]
    $PY $I/run.py --lane retarget handoffs --wave W          # the landed sites, for wd5, W/WN, images, card
    $PY $I/run.py --lane scope-window wave|plan|verify --wave W       # apply.py --lane scope-window-W
    $PY $I/run.py --lane names --kind clean wave|plan --wave W --hold OPEN.txt   # refused without
    $PY $I/run.py --lane names --kind clean verify --wave W
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(_HERE.parents[1]), str(REPO / "output" / "remediation" / "tools")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import calibrate_claude as CC  # noqa: E402
import opus_handoff as OH  # noqa: E402
from fields import harvest as H  # noqa: E402
from gallery_audit import chunk_writer as CW  # noqa: E402
from l5.links import StepError  # noqa: E402
from mechanical import apply as A  # noqa: E402
from mechanical import plan as MP  # noqa: E402
from mechanical.identity_lanes import WAVE, name_lane, spoken_lane  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from identity import (  # noqa: E402
    calibration as CAL,
)
from identity import (
    common,
    export,
    funnel,
    ids_plan,
    name_write,
    names_judge,
    plan_files,
    retarget,
    retarget_plan,
    scope_judge,
    verify,
    waves,
)
from identity import ids as IDS  # noqa: E402
from identity import rounds as R  # noqa: E402
from identity.findings import Finding, current, fresh_after, read_findings  # noqa: E402
from identity.rounds import Question, StageSpec  # noqa: E402

Reader = Callable[[str], list[dict[str, Any]]]


@dataclass(frozen=True)
class StageDef:
    """A stage: its spec and the function that builds its population."""

    spec: StageSpec
    population: Callable[[], list[Question]]


class UsageError(ValueError):
    """The command cannot be taken as asked. Nothing was written."""


def _print(payload: Any) -> None:
    print(verify.dump(payload))


def read_only_reader() -> Reader:
    return MP.psql_json_reader(read_only=True)


# ------------------------------------------------------------------------------------ the stages
def stage_def(args: argparse.Namespace, run: Path) -> StageDef:
    """The stage `--lane/--stage` names, its population built from the discovery's files."""
    root = args.root
    lane, stage = args.lane, args.stage
    if (lane, stage) == (retarget.LANE, retarget.WEB):
        exported = export.load_export(run / common.EXPORT_FILE)
        found = getattr(args, "leads", None)
        return StageDef(
            retarget.web_spec(retarget.holders_of(exported)),
            lambda: retarget.web_questions(
                run, root=root, leads=None if found is None else retarget.load_leads(found)
            ),
        )
    if getattr(args, "leads", None) is not None:
        raise UsageError(f"--leads belongs to {retarget.WEB}: {stage} asks without it")
    if (lane, stage) == (retarget.LANE, retarget.RECHECK):
        spec = retarget.recheck_spec()
        web = R.stage_dir(run, retarget.web_spec({}))
        return StageDef(
            spec,
            lambda: retarget.recheck_questions(_asked(web), R.decisions_by_site(web)),
        )
    if (lane, stage) == (scope_judge.LANE, scope_judge.WEB):
        return StageDef(scope_judge.web_spec(), lambda: scope_judge.questions(run, root=root))
    if (lane, stage) == (scope_judge.LANE, scope_judge.RECHECK):
        web = R.stage_dir(run, scope_judge.web_spec())
        return StageDef(
            scope_judge.recheck_spec(),
            lambda: scope_judge.recheck_questions(_asked(web), R.decisions_by_site(web)),
        )
    if (lane, stage) == (names_judge.LANE, names_judge.CLEAN_WEB):
        skip = _exclusions(args, run, retarget_exclusions)
        hard = getattr(args, "hard", False)
        return StageDef(
            names_judge.clean_spec(),
            lambda: names_judge.clean_questions(run, root=root, exclude=skip, hard=hard),
        )
    if (lane, stage) == (names_judge.LANE, names_judge.CLEAN_RECHECK):
        web = R.stage_dir(run, names_judge.clean_spec())
        skip = _exclusions(args, run, retarget_exclusions)
        hard = getattr(args, "hard", False)
        return StageDef(
            names_judge.recheck_spec(),
            lambda: names_judge.recheck_questions(
                _asked(web),
                R.decisions_by_site(web),
                names_judge.clean_questions(
                    run, root=root, exclude=skip, rule_made=True, hard=hard
                ),
            ),
        )
    if (lane, stage) == (names_judge.LANE, names_judge.SPOKEN):
        return StageDef(
            names_judge.spoken_spec(),
            lambda: names_judge.spoken_questions(
                run, root=root, exclude=spoken_exclusions(run, root)
            ),
        )
    if lane == IDS.LANE and stage in (IDS.WEB, IDS.CONFIRM, IDS.SETTLE):
        web, confirm = _ids_dir(run, IDS.WEB), _ids_dir(run, IDS.CONFIRM)
        ask = {
            IDS.WEB: lambda: IDS.web_questions(
                run, root=root, found=_findings(args), again=_ids_moved(args, run)
            ),
            IDS.CONFIRM: lambda: IDS.confirm_questions(
                _judged(web), R.decisions_by_site(web), _ids_settled(web, _findings(args))
            ),
            IDS.SETTLE: lambda: IDS.settle_questions(
                _judged(web), R.decisions_by_site(web), R.decisions_by_site(confirm)
            ),
        }[stage]
        left = _exclusions(args, run, retarget_open)
        return StageDef(IDS.spec(stage), lambda: [q for q in ask() if q.site_id not in left])
    raise UsageError(f"no stage {stage!r} in lane {lane!r}")


def _ids_dir(run: Path, stage: str) -> Path:
    return R.stage_dir(run, IDS.spec(stage))


def _judged(stage_dir: Path) -> list[Question]:
    """The questions a stage's decisions judged. A moved round that is out and not imported has stored
    a newer context for its sites; what stands is still the answer on the earlier one."""
    return [Question(sid, ctx) for sid, ctx in sorted(R.judged_contexts(stage_dir).items())]


def _findings(args: argparse.Namespace) -> dict[str, Finding]:
    """The site review's findings of the lane's aspect (`--findings`)."""
    return read_findings(args.findings, "identity" if args.lane == IDS.LANE else "name")


def held_identities(args: argparse.Namespace) -> set[str]:
    """The sites of every `--hold` file. For a name: their identity is open, so none of theirs is asked
    or written (campaign of 2026-12-21: a name is judged against the item and the article). For the
    ids: sites another lane has first."""
    return {sid for path in args.hold for sid in common.read_ids(path)}


def _exclusions(
    args: argparse.Namespace, run: Path, retarget_sites: Callable[[Path], Collection[str]]
) -> list[str]:
    """The sites an export of the name-clean or the ids stages leaves out: D13's
    (`--exclude-retarget`) and those of a `--hold` file (a moved round's too). The other commands of a
    stage read the questions already asked."""
    if args.command not in ("export", "export-moved"):
        return []
    leave = args.command == "export" and args.exclude_retarget
    skip = set(retarget_sites(run)) if leave else set()
    return sorted(skip | held_identities(args))


def retarget_exclusions(run: Path) -> list[str]:
    """The sites the D13 re-targets have not left alone: a record that is to be re-targeted, retired
    or merged (or whose verdict is still open) takes its name from that lane, not from D23."""
    path = retarget_plan.lane_dir(run) / "RESULT.jsonl"
    if not path.exists():
        raise UsageError(f"{path} does not exist: run `--lane retarget result` first")
    return [r["site_id"] for r in common.read_jsonl(path) if r["state"] != retarget.FINAL_KEEP]


def retarget_open(run: Path) -> set[str]:
    """The sites D13 is not through with, for the ids lane, which asks for the links of the place a
    record designates: every site of its funnel or its result, asked or not, but a KEEP and one whose
    chain has written the links, the name and the point (the ids gate measures from it)."""
    path = run / funnel.OUTPUT
    if not path.exists():
        raise UsageError(f"{path} does not exist: run funnel.py first")
    result = retarget_plan.lane_dir(run) / "RESULT.jsonl"
    rows = common.read_jsonl(result) if result.exists() else []
    through = {r["site_id"] for r in rows if r["state"] == retarget.FINAL_KEEP}
    chain = retarget_plan.chain_state(run)
    through |= {sid for sid, done in chain.items() if "point_type" in done}
    listed = {r["id"] for r in common.read_jsonl(path)} | {r["site_id"] for r in rows}
    return listed - through


def spoken_exclusions(run: Path, root: Path | None) -> list[str]:
    """The sites whose name another lane still changes, so a spoken name made from the stored name
    would go stale: a record D13 re-targets, retires or merges (or has not settled), and a record
    with a D23 name defect whose rename is not settled as a KEEP or a rejection. Their spoken names
    are derived again from a fresh discovery once the name has landed."""
    web = R.decisions_by_site(R.stage_dir(run, names_judge.clean_spec()))
    second = R.decisions_by_site(R.stage_dir(run, names_judge.recheck_spec()))
    rule_sites = sorted(
        q.site_id for q in names_judge.clean_questions(run, root=root, rule_made=True)
    )
    settled = {
        r["site_id"]
        for r in names_judge.final_state(web, second, rule_sites)
        if r["state"] in ("keep", "rejected")
    }
    defective = {t["id"] for t in common.read_jsonl(run / names_judge.TRIAGE_FILE)}
    return sorted({*retarget_exclusions(run), *(defective - settled)})


def _asked(stage_dir: Path) -> list[Question]:
    """The questions a stage asked, from its stored contexts (empty before round 1)."""
    if not R.load_rounds(stage_dir):
        return []
    return [Question(sid, ctx) for sid, ctx in sorted(R.load_contexts(stage_dir).items())]


def _scope_skip_files(wave: str) -> list[Path]:
    """The file a scope-window wave's plan lists its skips in."""
    return [A.lane_dir(scope_judge.scope_window_lane(wave)) / "SKIPPED.jsonl"]


def moved_round(
    args: argparse.Namespace, run: Path, out: Path, population: Callable[[], list[Question]]
) -> tuple[list[Question], dict[str, str], list[str]]:
    """The questions of a moved round of the scope window, why each site is asked again, and the
    skipped sites that left the population. The web stage asks the sites a wave's plan skipped
    `entry-moved` (`scope_judge.moved_questions`); the re-check stage asks the retirements whose
    re-check has not read the web answer that stands now (`scope_judge.stale_rechecks`). The ids and
    the names lane: `_flagged_again`."""
    if args.lane == retarget.LANE:
        raise UsageError("lane retarget asks no decided site again")
    fresh = {q.site_id: q for q in population()}
    if args.lane != scope_judge.LANE:
        return _flagged_again(args, run, out, fresh)
    if args.stage == scope_judge.WEB:
        skips = waves.wave_skips(run / scope_judge.LANE, _scope_skip_files)
        return scope_judge.moved_questions(skips, R.asked_again(out), fresh)
    web = R.decisions_by_site(R.stage_dir(run, scope_judge.web_spec()))
    stale = scope_judge.stale_rechecks(web, R.decisions_by_site(out))
    return [fresh[sid] for sid in stale], stale, []


def _flagged_again(
    args: argparse.Namespace, run: Path, out: Path, fresh: Mapping[str, Question]
) -> tuple[list[Question], dict[str, str], list[str]]:
    """A moved round of the ids lane or of the name-clean stages (`moved_round`). The first stage asks
    the settled sites the review flagged after their last answer; a later stage asks the ones it
    answered before the answer of the stage ahead that stands now, on that answer's context."""
    if args.stage in (IDS.WEB, names_judge.CLEAN_WEB) and args.findings is None:
        raise UsageError(
            f"export-moved of {args.stage} needs --findings FILE, the latest round of the site review"
        )
    decided = R.decisions_by_site(out)
    if args.stage in (IDS.CONFIRM, IDS.SETTLE):
        ahead = [R.decisions_by_site(_ids_dir(run, IDS.WEB))]
        if args.stage == IDS.SETTLE:
            ahead.append(current(R.decisions_by_site(_ids_dir(run, IDS.CONFIRM)), *ahead))
        again = _stale(decided, ahead)
    elif args.stage == IDS.WEB:
        again = _ids_again(run, _ids_state(run, _findings(args)), _findings(args))
    elif args.stage in (names_judge.CLEAN_WEB, names_judge.CLEAN_RECHECK):
        web = R.decisions_by_site(R.stage_dir(run, names_judge.clean_spec()))
        again = _names_again(args, run)
        if args.stage == names_judge.CLEAN_RECHECK:
            # a rename the triage made by rule has no web answer: the re-check is its first stage
            by_rule = {s: w for s, w in again.items() if s not in web}
            again = {**_stale(decided, [web], among=web), **by_rule}
        else:
            again = {s: w for s, w in again.items() if s in web}
    else:
        raise UsageError(f"stage {args.stage} asks no decided site again")
    left = sorted(set(again) - set(fresh))
    questions = [q for sid, q in sorted(fresh.items()) if sid in again]
    for q in questions:
        if args.stage in (IDS.WEB, names_judge.CLEAN_WEB):
            fresh_after(q.context, again[q.site_id][1])
    return questions, {q.site_id: again[q.site_id][0] for q in questions}, left


def _stale(
    decided: Mapping[str, Mapping[str, Any]],
    ahead: Sequence[Mapping[str, Mapping[str, Any]]],
    among: Collection[str] | None = None,
) -> dict[str, tuple[str, str]]:
    """`site -> (the first stage's round it has not read, its time)` over a later stage's decisions."""
    standing = current(decided, *ahead)
    return {
        sid: (f"answer {ahead[0][sid]['round']}", ahead[0][sid]["answered_at"])
        for sid in sorted(set(decided) - set(standing))
        if among is None or sid in among
    }


def _pick(questions: list[Question], args: argparse.Namespace) -> list[Question]:
    if args.sites_file:
        wanted = [
            line.strip()
            for line in Path(args.sites_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        known = {q.site_id: q for q in questions}
        unknown = [s for s in wanted if s not in known]
        if unknown:
            raise UsageError(
                f"{len(unknown)} site(s) of {args.sites_file} are not in the population still to "
                f"ask: {unknown[:3]}"
            )
        return [known[s] for s in wanted]
    if args.pilot:
        chosen = set(retarget.pilot_sites(questions, args.pilot))
        return [q for q in questions if q.site_id in chosen]
    return questions


def cmd_stage(args: argparse.Namespace, run: Path) -> int:
    definition = stage_def(args, run)
    spec = definition.spec
    if args.as_role:
        # a gold labelling answers the stage's prompts as another role (the pilot judge): the
        # brief names that role and its model, and the answers are recorded under it
        spec = dataclasses.replace(spec, role=args.as_role)
    out = args.stage_dir or R.stage_dir(run, spec)
    command = args.command
    if command == "export":
        # a first round (a pilot, or all), then follow-on rounds for the sites never asked
        asked = {q.site_id for q in _asked(out)}
        todo = [q for q in definition.population() if q.site_id not in asked]
        record = R.export_round(out, spec, Path(args.handoff).resolve(), _pick(todo, args))
    elif command == "export-reask":
        held = R.reask_sites(out)
        stored = R.load_contexts(out)
        record = R.export_round(
            out,
            spec,
            Path(args.handoff).resolve(),
            [Question(sid, stored[sid]) for sid in sorted(held)],
            earlier=held,
        )
    elif command == "export-moved":
        R.latest_imported(out, "a moved round")
        questions, moved, left = moved_round(args, run, out, definition.population)
        if not questions:
            raise UsageError(
                "no decided site is to be asked again"
                + (f" ({len(left)} left the population: {left[:3]})" if left else "")
            )
        record = R.export_round(out, spec, Path(args.handoff).resolve(), questions, moved=moved)
        _print(
            {
                "round": record.name,
                "sites": len(record.sites),
                "batches": len(record.batches),
                "left_population": left,
            }
        )
        return 0
    elif command == "brief":
        print(R.brief(out, spec, args.round, args.batch_id))
        return 0
    elif command == "check-answer":
        text = Path(args.text_file).read_bytes().decode("utf-8")
        problem = R.check_answer(out, spec, args.round, args.batch_id, args.label, text)
        _print({"ok": problem is None, "problem": problem})
        return 0 if problem is None else 1
    elif command == "import":
        verdict = R.require_calibration(
            Path(args.calibration_root), args.calibration, spec.role, CAL.spec_of(spec.lane).stage
        )
        summary = R.import_round(out, spec, args.round, decided_at=verdict["decided_at"])
        # how the role stands: by its passed calibration, or by the owner's decision (D159/D154),
        # which has no calibration id and no agreement to print
        standing = verdict["standing"] if "owner_decision" in verdict else CC.PASSED
        _print(
            {
                **summary,
                "calibration": verdict["calibration_id"],
                "agreement": verdict["agreement"],
                "standing": standing,
            }
        )
        return 0
    elif command == "agreement":
        _print(R.agreement(out, args.other_stage_dir))
        return 0
    else:  # status
        decisions = R.load_decisions(out)
        _print(
            {
                "stage": spec.stage,
                "role": spec.role,
                "model": spec.model,
                "rounds": [r.name for r in R.load_rounds(out)],
                "decided": sum(d["status"] == R.DECIDED for d in decisions),
                "held": sum(d["status"] == R.HELD for d in decisions),
            }
        )
        return 0
    _print({"round": record.name, "sites": len(record.sites), "batches": len(record.batches)})
    return 0


# ------------------------------------------------------------------------------------ the results
def _now() -> str:
    return R.now_utc()


def _decisions(run: Path, spec: StageSpec) -> dict[str, dict[str, Any]]:
    return R.decisions_by_site(R.stage_dir(run, spec))


def cmd_retarget(args: argparse.Namespace, run: Path) -> int:
    web_dir = R.stage_dir(run, retarget.web_spec({}))
    web, second = _decisions(run, retarget.web_spec({})), _decisions(run, retarget.recheck_spec())
    command = args.command
    lane_dir = retarget_plan.lane_dir(run)
    if command == "result":
        asked = R.load_contexts(web_dir)
        final = retarget.final_state(web, second)
        common.write_jsonl(lane_dir / "RESULT.jsonl", final)
        merge, owner = [], []
        for row in final:
            sid, ctx = row["site_id"], asked[row["site_id"]]
            data = web[sid]["data"] if row["verdict"] else None
            if row["state"] == retarget.FINAL_CONFIRMED and row["verdict"] == retarget.MERGE:
                merge.append({"site_id": sid, "name": ctx["name"], "merge_with": data["merge_with"],
                              "why": data["why"], "quotes": data["quotes"], "ask": "D14: a duplicate"})  # fmt: skip
            elif row["state"] in (
                retarget.FINAL_REJECTED,
                retarget.FINAL_WAITING,
                retarget.FINAL_HELD,
            ):
                reason = (web.get(sid) or {}).get("reason", "")
                owner.append({"site_id": sid, "name": ctx["name"], "state": row["state"],
                              "verdict": row["verdict"], "reason": reason})  # fmt: skip
        skips = _write_wave_skips(lane_dir, lambda w: _retarget_skip_files(run, w))
        owner += _skip_owner_rows(skips, retarget.RETARGET)
        recheck = retarget.recheck_spec()
        retire = retarget.retirements(
            web,
            second,
            (
                lambda d: R.answer_file(web_dir, retarget.web_spec({}), d),
                lambda d: R.answer_file(R.stage_dir(run, recheck), recheck, d),
            ),
        )
        modern = retarget.modern_texts(final, web, {s: c["name"] for s, c in asked.items()})
        common.write_jsonl(lane_dir / "RETIRE_LIST.jsonl", retire)
        common.write_jsonl(lane_dir / "MODERN_TEXT.jsonl", modern)
        common.write_jsonl(lane_dir / "MERGE_LIST.jsonl", merge)
        common.write_jsonl(lane_dir / "OWNER_LIST.jsonl", owner)
        states: dict[str, int] = {}
        for row in final:
            key = f"{row['verdict']}:{row['state']}"
            states[key] = states.get(key, 0) + 1
        _print({"asked": len(final), "by_verdict_and_state": dict(sorted(states.items())),
                "retire_list": len(retire), "merge_list": len(merge), "owner_list": len(owner),
                "modern_text": len(modern), "wave_skips": len(skips)})  # fmt: skip
        return 0
    if command == "wave":
        _print(
            retarget_plan.select_wave(
                run,
                args.wave,
                retarget_plan.confirmed(web, second),
                limit=args.limit,
                built_at=_now(),
            )
        )
        return 0
    if command in ("chain-ready", "chain-status"):
        if command == "chain-ready":
            _print(retarget_plan.chain_ready(run, args.stage_name))
        else:
            _print(retarget_plan.chain_table(run))
        return 0
    wave_record = retarget_plan.load_wave(run, args.wave)
    ids = wave_record["sites"]
    every = retarget_plan.confirmed(web, second)
    decisions = {s: every[s] for s in ids}
    rechecks = {s: second[s] for s in ids}
    asked = R.load_contexts(web_dir)
    items = sorted({q for d in decisions.values() if (q := d["data"]["target"]["qid"]["value"])})
    names = sorted({d["data"]["target"]["name"]["value"] for d in decisions.values()})
    if command == "step":
        commands = retarget_plan.link_commands(args.wave)
        return commands[args.step_command](args.step)
    live = retarget_plan.read_live(ids, items, names, read_only_reader(), names=True)
    if command == "plan-links":
        plan = retarget_plan.build_links(decisions, rechecks, asked, live)
        out = retarget_plan.write_links(run, args.wave, plan)
        _print({"links": len(plan.links), "sites": len({c.site_id for c in plan.links}),
                "skipped": len(plan.skipped), "step": None if out is None else str(out)})  # fmt: skip
        return 0
    if command == "chain-done":
        unfinished = None
        if args.stage_name in retarget_plan.READ_BACK_STAGES:
            unfinished = retarget_plan.unfinished(
                args.stage_name, decisions, asked, live, _skipped_sites(run, args.wave)
            )
        done = retarget_plan.chain_done(
            run, args.wave, args.stage_name, args.stamp, args.sites or None, unfinished=unfinished
        )
        _print({"stage": args.stage_name, "sites": len(done)})
        return 0
    if command == "plan-names":
        plan = retarget_plan.build_names(decisions, rechecks, live, args.wave)
        out = A.lane_dir(plan.lane)
        mech = name_write.write_name_plan(plan, _now(), out)
        chunks = name_write.write_alias_chunk(plan, "retarget-name", args.wave, out / "alias")
        _print(
            {
                **mech.counters,
                "lane": plan.lane.name,
                "dir": str(out),
                "alias_chunks": [str(c) for c in chunks],
            }
        )
        return 0
    if command == "verify":
        skipped = _skipped_sites(run, args.wave)
        report = retarget_plan.verify_wave(decisions, asked, live, skipped)
        deviating = [r for r in report if r["deviations"]]
        _print({"sites": len(report), "landed": sum(r["state"] == "landed" for r in report),
                "skipped": sum(r["state"] == "skipped" for r in report),
                "deviations": len(deviating), "detail": deviating[:10]})  # fmt: skip
        return 0 if not deviating else 1
    if command == "handoffs":
        ready = [s for s in retarget_plan.chain_ready(run, "point_type") if s in decisions]
        if not ready:
            raise UsageError("no site of this wave has finished links, name and alias yet")
        report = retarget_plan.verify_wave(decisions, asked, live, _skipped_sites(run, args.wave))
        state = {r["site_id"]: r for r in report}
        landed = [s for s in ready if state[s]["state"] == "landed"]
        if not landed:
            raise UsageError(
                "no site that finished the chain reads back as landed from production: "
                f"{[(s, state[s]['state']) for s in ready[:3]]}"
            )
        records = retarget_plan.handoff_records(decisions, asked, landed, args.wave)
        counts = retarget_plan.write_handoffs(run, args.wave, records)
        _print({**counts, "withheld": len(ready) - len(landed)})
        return 0
    raise UsageError(f"no command {command!r} in lane retarget")


def _retarget_skip_files(run: Path, wave: str) -> list[Path]:
    """The files a re-target wave's plans list their skips in: the link plan's and the name plan's."""
    return [
        retarget_plan.wave_dir(run, wave) / "LINKS_SKIPPED.jsonl",
        A.lane_dir(name_lane("retarget-name", wave)) / "SKIPPED.jsonl",
    ]


def _write_wave_skips(
    lane_dir: Path, plan_skip_files: Callable[[str], Sequence[Path]]
) -> list[dict[str, Any]]:
    """`WAVE_SKIPS.jsonl`: the sites the plans of every wave left out, so none is dropped with the
    wave that skipped it (a site is in one wave only and a skip is not selected again)."""
    skips = waves.wave_skips(lane_dir, plan_skip_files)
    common.write_jsonl(lane_dir / waves.SKIPS_FILE, skips)
    return skips


def _skip_owner_rows(skips: Sequence[dict[str, Any]], verdict: str) -> list[dict[str, Any]]:
    return [
        {"site_id": s["site_id"], "name": s["name"], "state": "skipped-in-wave", "verdict": verdict,
         "reason": f"wave {s['wave']}: {s['reason']}: {s['note']}"}
        for s in skips
    ]  # fmt: skip


def _skipped_sites(run: Path, wave: str) -> dict[str, str]:
    """The sites a wave's plans left out, with why: the link plan's and the name plan's. A skip that
    leaves nothing to write (`waves.NOTHING_LEFT`: the name already is the planned one) left nothing
    out - its site goes through the chain and is read back like the others."""
    skipped: dict[str, str] = {}
    for path in _retarget_skip_files(run, wave):
        if path.exists():
            for row in common.read_jsonl(path):
                if row["reason"] in waves.NOTHING_LEFT:
                    continue
                skipped.setdefault(row["site_id"], f"{row['reason']}: {row['note']}")
    return skipped


def cmd_scope(args: argparse.Namespace, run: Path) -> int:
    web_spec = scope_judge.web_spec()
    web_dir = R.stage_dir(run, web_spec)
    web, second = _decisions(run, web_spec), _decisions(run, scope_judge.recheck_spec())
    lane_dir = run / scope_judge.LANE
    command = args.command
    final = scope_judge.final_state(web, second)
    # a site a wave's plan skipped because its entry moved and that a moved round asked again: the
    # wave no longer holds it, and its state is the new answer's
    released = R.asked_again(web_dir)
    if command == "result":
        asked = R.load_contexts(web_dir)
        common.write_jsonl(lane_dir / "RESULT.jsonl", final)
        owner = [
            {"site_id": r["site_id"], "name": asked[r["site_id"]]["name"], "state": r["state"],
             "verdict": r["verdict"], "reason": (web.get(r["site_id"]) or {}).get("reason", "")}
            for r in final if r["state"] in ("rejected", "held", "waiting-for-recheck")
        ]  # fmt: skip
        skips = _write_wave_skips(lane_dir, _scope_skip_files)
        owner += _skip_owner_rows(
            [s for s in skips if (s["site_id"], s["wave"]) not in released], ""
        )
        common.write_jsonl(lane_dir / "OWNER_LIST.jsonl", owner)
        counts: dict[str, int] = {}
        for r in final:
            key = f"{r['verdict']}:{r['state']}"
            counts[key] = counts.get(key, 0) + 1
        _print(
            {
                "asked": len(final),
                "by_verdict_and_state": dict(sorted(counts.items())),
                "owner_list": len(owner),
                "wave_skips": len(skips),
            }
        )
        return 0
    writable = {r["site_id"] for r in final if r["state"] in ("kept", "confirmed")}
    if command == "wave":
        _print(
            waves.select_wave(
                lane_dir,
                args.wave,
                writable,
                limit=args.limit,
                built_at=_now(),
                released=released,
            )
        )
        return 0
    # a site this wave released belongs to the wave that takes it next: a plan of this wave made
    # again (no APPLY.sql yet) would otherwise plan it a second time, on its new answer
    taken = waves.load_wave(lane_dir, args.wave)["sites"]
    ids = [s for s in taken if (s, args.wave) not in released]
    lane = scope_judge.scope_window_lane(args.wave)
    out = A.lane_dir(lane)
    if command == "plan":
        if not ids:
            raise UsageError(
                f"wave {args.wave} holds no site any more: every one of its {len(taken)} was "
                "asked again after its entry moved and belongs to a later wave"
            )
        # the entry each decision judged: a moved round that is exported and not imported has
        # stored the site's new entry already, and the answer that stands is not about that one
        asked = R.judged_contexts(web_dir)
        live = {str(r["site_id"]): r for r in read_only_reader()(scope_judge.live_sql(ids))}
        built = scope_judge.build({s: web[s] for s in ids}, second, asked, live, args.wave)
        mech = scope_judge.to_plan(built, _now())
        lines = [
            *plan_files.header_lines(mech, "D20 scope window", "scripts/remediation/identity/"),
            *[
                f"* **{c.site_name}** (`{c.site_id}`): {c.old_value!r} -> {c.new_value!r}"
                for c in built.changes
                if c.column == "scope_reason"
            ],
            *plan_files.skipped_lines(built.skipped),
            "",
        ]
        plan_files.write_cell_plan(mech, built.skipped, out, "\n".join(lines))
        wave_out = waves.wave_dir(lane_dir, args.wave)
        wave_out.mkdir(parents=True, exist_ok=True)
        common.write_jsonl(wave_out / scope_judge.PERIOD_WRONG_FILE, built.period_wrong)
        _print({**mech.counters, "lane": lane.name, "dir": str(out)})
        return 0
    if command == "verify":
        return _verify_cells(out)
    raise UsageError(f"no command {command!r} in lane scope-window")


def _verify_cells(out: Path) -> int:
    """The planned cells of a lane against production now (read-only): 0 deviations or exit 1."""
    cells = verify.planned_cells(out / "PLAN.jsonl")
    columns = sorted({c["column"] for c in cells})
    rows = read_only_reader()(verify.live_cells_sql([c["site_id"] for c in cells], columns))
    deviations = verify.cell_deviations(cells, {str(r["site_id"]): r for r in rows})
    report = verify.wave_report(deviations, len(cells))
    _print(report)
    return 0 if report["accepted"] else 1


def cmd_names(args: argparse.Namespace, run: Path) -> int:
    kind, command = args.kind, args.command
    if kind == "clean":
        web_spec = names_judge.clean_spec()
        lane_dir = run / names_judge.LANE / "clean"
        web_dir = R.stage_dir(run, web_spec)
        recheck_dir = R.stage_dir(run, names_judge.recheck_spec())
        web, second = R.decisions_by_site(web_dir), R.decisions_by_site(recheck_dir)
        rule_asked = {
            q.site_id: q.context
            for q in names_judge.clean_questions(run, root=args.root, rule_made=True)
        }
        final = names_judge.final_state(web, second, sorted(rule_asked))
        written = waves.landed_sites(lane_dir)
        if command == "result":
            common.write_jsonl(lane_dir / "RESULT.jsonl", final)
            counts: dict[str, int] = {}
            for r in final:
                key = f"{r['source']}:{r['state']}"
                counts[key] = counts.get(key, 0) + 1
            skips = _write_wave_skips(lane_dir, _name_skip_files)
            closing = names_judge.closing_rows(
                final,
                web,
                second,
                written,
                _findings(args),
                (web_dir / R.DECISIONS_FILE).as_posix(),
            )
            common.write_jsonl(lane_dir / "CLOSING.jsonl", closing)
            _print(
                {
                    "asked": len(final),
                    "by_source_and_state": dict(sorted(counts.items())),
                    "wave_skips": len(skips),
                    "review_findings_closed": len(closing),
                }
            )
            return 0
        renames = names_judge.confirmed_renames({}, web, rule_asked, second)
        if command in ("wave", "plan") and not args.hold:
            raise UsageError(
                f"a name {command} needs --hold FILE, the sites whose identity is open (an empty "
                "file when there is none): no name changes while its site's identity is open"
            )
        held = held_identities(args) if command in ("wave", "plan") else set()
        if command == "wave":
            # a site an earlier plan skipped because its identity was open, and is not any more
            released = {
                (s["site_id"], s["wave"])
                for s in waves.wave_skips(lane_dir, _name_skip_files)
                if s["reason"] == IDENTITY_OPEN and s["site_id"] not in held
            }
            # a rule-made rename has no web answer: its re-check is the answer it stands on
            answered = {s: d["answered_at"] for s, d in {**second, **web}.items()}
            released |= waves.asked_since(lane_dir, answered)
            _print(
                waves.select_wave(
                    lane_dir,
                    args.wave,
                    {s: r for s, r in renames.items() if s not in held},
                    limit=args.limit,
                    built_at=_now(),
                    released=released,
                )
            )
            return 0
        taken = waves.load_wave(lane_dir, args.wave)
        later = waves.taken_later(lane_dir, taken)
        sites = [s for s in taken["sites"] if s not in later]
        lane = name_lane("name-clean", args.wave)
        out = A.lane_dir(lane)
        if command == "plan":
            asked = {**R.judged_contexts(web_dir), **rule_asked}
            ids_open = [s for s in sites if s in held]
            unsettled = [s for s in sites if s not in held and s not in renames]
            sites = [s for s in sites if s not in held and s in renames]
            if not sites:
                raise UsageError(
                    f"wave {args.wave} has no site to plan: {len(ids_open)} with an open identity "
                    f"(plan it again once that is closed), {len(later)} taken by a later wave, "
                    f"{len(unsettled)} asked again and not confirmed now"
                )
            picked = {s: renames[s] for s in sites}
            live = retarget_plan.read_live(
                sites,
                [],
                sorted({r["new_name"] for r in picked.values()}),
                read_only_reader(),
                names=True,
            )
            plan = names_judge.build_clean(
                picked, asked, live.sites, live.keys, live.key_holders, live.name_rows, args.wave
            )
            plan.skipped += [
                {
                    "site_id": s,
                    "name": asked[s]["name"],
                    "reason": IDENTITY_OPEN,
                    "note": "a --hold file names the site: the wave after its identity closes takes it",
                }
                for s in ids_open
            ] + [
                {
                    "site_id": s,
                    "name": asked[s]["name"],
                    "reason": "not-settled",
                    "note": "asked again after the wave was chosen: no rename is confirmed now",
                }
                for s in unsettled
            ]
            mech = name_write.write_name_plan(plan, _now(), out)
            chunks = name_write.write_alias_chunk(plan, "name-clean", args.wave, out / "alias")
            _print(
                {
                    **mech.counters,
                    "lane": lane.name,
                    "dir": str(out),
                    "alias_chunks": [str(c) for c in chunks],
                }
            )
            return 0
        if command == "verify":
            code = _verify_cells(out)
            if code == 0:
                planned = {c["site_id"] for c in verify.planned_cells(out / "PLAN.jsonl")}
                at = verify.written_at(planned, lane.run_stamp, read_only_reader())
                waves.write_landed(lane_dir, args.wave, at, lane.run_stamp)
            return code
    elif kind == "spoken":
        lane_dir = run / names_judge.LANE / "spoken"
        model = R.decisions_by_site(R.stage_dir(run, names_judge.spoken_spec()))
        asked = R.load_contexts(R.stage_dir(run, names_judge.spoken_spec()))
        left_out = set(spoken_exclusions(run, args.root))
        rows = {
            s: r
            for s, r in names_judge.spoken_rows(names_judge.rule_spoken(run), model, asked).items()
            if s not in left_out
        }
        if command == "result":
            counts = dict(Counter(row["source"].split(":")[0] for row in rows.values()))
            none = sum(
                d["status"] == R.DECIDED and d["data"]["verdict"] == names_judge.NONE
                for d in model.values()
            )
            skips = _write_wave_skips(
                lane_dir, lambda w: [A.lane_dir(spoken_lane(w)) / "SKIPPED.jsonl"]
            )
            _print({"to_write": len(rows), "by_source": counts, "model_none": none,
                    "model_held": sum(d["status"] == R.HELD for d in model.values()),
                    "left_out": len(left_out), "wave_skips": len(skips)})  # fmt: skip
            return 0
        if command == "wave":
            _print(waves.select_wave(lane_dir, args.wave, rows, limit=args.limit, built_at=_now()))
            return 0
        ids = waves.load_wave(lane_dir, args.wave)["sites"]
        lane = spoken_lane(args.wave)
        out = A.lane_dir(lane)
        if command == "plan":
            live = {
                str(r["site_id"]): r for r in read_only_reader()(names_judge.spoken_live_sql(ids))
            }
            plan = names_judge.build_spoken({s: rows[s] for s in ids}, live)
            mech = names_judge.spoken_plan(plan, args.wave, _now())
            lines = [
                *plan_files.header_lines(mech, "D23 spoken name", "scripts/remediation/identity/"),
                *[
                    f"* **{c.site_name}** (`{c.site_id}`): -> {c.new_value!r} ({c.note})"
                    for c in plan.changes
                ],
                *plan_files.skipped_lines(plan.skipped),
                "",
            ]
            plan_files.write_cell_plan(mech, plan.skipped, out, "\n".join(lines))
            _print({**mech.counters, "lane": lane.name, "dir": str(out)})
            return 0
        if command == "verify":
            return _verify_cells(out)
    raise UsageError(f"no command {command!r} for --kind {kind}")


#: The skip of a name whose site's identity is open; released once no `--hold` file names it.
IDENTITY_OPEN = "identity-open"


def _names_again(args: argparse.Namespace, run: Path) -> dict[str, tuple[str, str]]:
    """`names_judge.ask_again` over the lane's files."""
    lane_dir = run / names_judge.LANE / "clean"
    web = R.decisions_by_site(R.stage_dir(run, names_judge.clean_spec()))
    second = R.decisions_by_site(R.stage_dir(run, names_judge.recheck_spec()))
    rule = [q.site_id for q in names_judge.clean_questions(run, root=args.root, rule_made=True)]
    skips = waves.wave_skips(lane_dir, _name_skip_files)
    return names_judge.ask_again(
        names_judge.final_state(web, second, sorted(rule)),
        web,
        second,
        waves.landed_sites(lane_dir),
        _findings(args),
        {s["site_id"] for s in skips},
    )


def _name_skip_files(wave: str) -> list[Path]:
    return [A.lane_dir(name_lane("name-clean", wave)) / "SKIPPED.jsonl"]


@dataclass(frozen=True)
class IdsState:
    """Where the ids lane stands: its answers against the export of the day and its waves."""

    exported: export.Export
    asked: Mapping[str, Mapping[str, Any]]
    web: Mapping[str, Mapping[str, Any]]
    final: Sequence[Mapping[str, Any]]


def _ids_settled(web_dir: Path, found: Mapping[str, Finding]) -> dict[str, Finding]:
    """The sites the review and one answer settle; none without `--findings`."""
    return IDS.settled_by_review(R.decisions_by_site(web_dir), R.judged_contexts(web_dir), found)


def _ids_placed(run: Path) -> dict[str, dict[str, Any]]:
    """The items the orchestrator placed by hand; none before the first (`ids.place`)."""
    path = ids_plan.lane_dir(run) / ids_plan.PLACED_FILE
    return {r["site_id"]: r for r in common.read_jsonl(path)} if path.exists() else {}


def _ids_state(run: Path, found: Mapping[str, Finding]) -> IdsState:
    web_dir = _ids_dir(run, IDS.WEB)
    exported = export.load_export(run / common.EXPORT_FILE)
    web = R.decisions_by_site(web_dir)
    final = IDS.final_state(
        web,
        R.decisions_by_site(_ids_dir(run, IDS.CONFIRM)),
        R.decisions_by_site(_ids_dir(run, IDS.SETTLE)),
        exported,
        _ids_settled(web_dir, found),
        _ids_placed(run),
    )
    return IdsState(exported, R.judged_contexts(web_dir), web, final)


def _ids_rows(run: Path, state: IdsState, found: Mapping[str, Finding]) -> list[dict[str, Any]]:
    lane_dir = ids_plan.lane_dir(run)
    return ids_plan.result_rows(
        state.final,
        state.asked,
        waves.landed_sites(lane_dir),
        IDS.own_findings(found),
        (lane_dir / ids_plan.RESULT_FILE).as_posix(),
    )


def _ids_skips(run: Path) -> list[dict[str, Any]]:
    return waves.wave_skips(ids_plan.lane_dir(run), lambda w: [_ids_skip_file(run, w)])


def _ids_moved(args: argparse.Namespace, run: Path) -> Collection[str]:
    """The sites a moved round of `ids-web` asks: its questions hold them whatever the export says."""
    return (
        ()
        if args.command != "export-moved"
        else _ids_again(run, _ids_state(run, _findings(args)), _findings(args))
    )


def _ids_again(
    run: Path, state: IdsState, found: Mapping[str, Finding]
) -> dict[str, tuple[str, str]]:
    """`ids_plan.ask_again` over the lane's files."""
    return ids_plan.ask_again(
        _ids_rows(run, state, found),
        state.asked,
        IDS.own_findings(found),
        _ids_skips(run),
        IDS.shown_links(state.exported),
    )


def cmd_ids(args: argparse.Namespace, run: Path) -> int:
    command, lane_dir = args.command, ids_plan.lane_dir(run)
    if command == "candidates":
        exported, why = IDS.load_population(run, _findings(args))
        by_id = common.rows_by_id(exported.shown)
        with H.open_fetcher(lane_dir) as net:
            summary = IDS.collect_candidates(
                lane_dir / IDS.CANDIDATES_FILE, net, [by_id[s] for s in why]
            )
        _print(summary)
        return 0
    if command == "step":
        return ids_plan.link_commands(args.wave)[args.step_command](args.step)
    if command == "verify":
        return _ids_verified(run, args.wave)
    if command not in ("result", "wave", "plan-links"):
        raise UsageError(f"no command {command!r} in lane ids")
    if command == "plan-links":
        ids_plan.require_unplanned(args.wave)
    state = _ids_state(run, _findings(args))
    if command == "result":
        return _ids_result(run, state, _findings(args))
    if command == "wave":
        rows = ids_plan.writable(state.final, state.asked)
        goals = {s: ids_plan.target(state.asked[s], r["agreed"]) for s, r in rows.items()}
        skips = _ids_skips(run)
        released = waves.asked_since(lane_dir, {s: d["answered_at"] for s, d in state.web.items()})
        if stopped := ids_plan.blocked(skips, goals):
            sites = sorted({s["site_id"] for s in stopped})
            live = _ids_live(sites, [goals[s] for s in sites])
            released |= ids_plan.released(stopped, goals, live.item_holders)
        _print(
            waves.select_wave(
                lane_dir, args.wave, rows, limit=args.limit, built_at=_now(), released=released
            )
        )
        return 0
    by_site = {r["site_id"]: r for r in state.final}
    taken = _ids_wave_sites(run, args.wave)
    if not taken:
        raise UsageError(f"every site of wave {args.wave} was taken by a later wave")
    rows = {s: by_site[s] for s in taken}
    goals = {
        s: ids_plan.target(state.asked[s], r["agreed"])
        for s, r in rows.items()
        if r["state"] in IDS.SETTLED
    }
    live, read_at = _ids_live(list(rows), list(goals.values())), _now()
    plan = ids_plan.build_links(rows, state.asked, live)
    out = ids_plan.write_links(run, args.wave, plan, read_at)
    _print({"links": len(plan.links), "sites": len({c.site_id for c in plan.links}),
            "skipped": len(plan.skipped), "step": None if out is None else str(out)})  # fmt: skip
    return 0


def _ids_live(
    sites: Sequence[str], goals: Sequence[Mapping[str, str | None]]
) -> retarget_plan.Live:
    items = sorted({g["wikidata_qid"] for g in goals if g["wikidata_qid"] is not None})
    return retarget_plan.read_live(sites, items, [], read_only_reader(), names=False)


def _ids_wave_sites(run: Path, wave: str) -> list[str]:
    """The sites a wave still holds: one it gave back may be a later wave's."""
    lane_dir = ids_plan.lane_dir(run)
    record = waves.load_wave(lane_dir, wave)
    later = waves.taken_later(lane_dir, record)
    return [s for s in record["sites"] if s not in later]


def _ids_result(run: Path, state: IdsState, found: Mapping[str, Finding]) -> int:
    lane_dir = ids_plan.lane_dir(run)
    _, why = IDS.load_population(run, found)
    rows = _ids_rows(run, state, found)
    common.write_jsonl(lane_dir / ids_plan.RESULT_FILE, rows)
    duplicates = [
        {"site_id": r["site_id"], "name": r["name"], "why": r["reason"], "quotes": r["quotes"],
         "ask": "D14: one site under two records, or the other record's item is wrong"}
        for r in rows if r["state"] == IDS.S_DUPLICATE
    ]  # fmt: skip
    common.write_jsonl(lane_dir / ids_plan.DUPLICATES_FILE, duplicates)
    unplaced = ids_plan.unplaced_rows(rows, state.asked)
    common.write_jsonl(lane_dir / ids_plan.UNPLACED_FILE, unplaced)
    still_open = ids_plan.open_identities(rows, why)
    (lane_dir / ids_plan.OPEN_FILE).write_text(
        "".join(f"{s}\n" for s in still_open), encoding="utf-8", newline="\n"
    )
    closing = [r["closing"] for r in rows if r["closing"] is not None]
    common.write_jsonl(lane_dir / ids_plan.CLOSING_FILE, closing)
    skips = _write_wave_skips(lane_dir, lambda w: [_ids_skip_file(run, w)])
    _print({"asked": len(rows), "by_state": dict(sorted(Counter(r["state"] for r in rows).items())),
            "to_write": sum(r["to_write"] for r in rows), "open": len(still_open),
            "duplicates": len(duplicates), "unplaced": len(unplaced),
            "review_findings_closed": len(closing), "ask_again": len(_ids_again(run, state, found)),
            "wave_skips": len(skips)})  # fmt: skip
    return 0


def _ids_skip_file(run: Path, wave: str) -> Path:
    return waves.wave_dir(ids_plan.lane_dir(run), wave) / ids_plan.SKIPPED_FILE


def _ids_verified(run: Path, wave: str) -> int:
    """Read the wave's plan back and record the sites that landed (`LANDED.jsonl`: `result` closes
    them), none while one deviates. What was planned is the step's own `PLAN.jsonl`."""
    rows = ids_plan.planned_rows(wave)
    skip_file = _ids_skip_file(run, wave)
    skipped = common.read_jsonl(skip_file) if skip_file.exists() else []
    lost = set(_ids_wave_sites(run, wave)) - {c.site_id for c in rows}
    lost -= {s["site_id"] for s in skipped}
    if lost:
        raise UsageError(
            f"{len(lost)} site(s) of wave {wave} are neither planned nor skipped: run plan-links first"
        )
    report = ids_plan.landed(rows, _ids_live(sorted({c.site_id for c in rows}), [])) if rows else []
    deviating = [r for r in report if r["state"] == "deviates"]
    if rows and not deviating:
        stamp = ids_plan.step_wave(wave)(ids_plan.LINK_STEP).run_stamp
        at = verify.written_at([r["site_id"] for r in report], stamp, read_only_reader())
        waves.write_landed(ids_plan.lane_dir(run), wave, at, stamp)
    _print({"sites": len(report) + len(skipped), "landed": len(report) - len(deviating),
            "skipped": len(skipped), "deviations": len(deviating), "detail": deviating[:10]})  # fmt: skip
    return 0 if not deviating else 1


# ------------------------------------------------------------------------------------ the parser
def wave_label(text: str) -> str:
    """`--wave`: a label every lane of the package resolves (`2026-10-12`, `2026-10-12b`)."""
    if re.fullmatch(WAVE, text) is None:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a wave label like 2026-10-12 or 2026-10-12b"
        )
    return text


def hold_option(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--hold",
        type=Path,
        action="append",
        default=[],
        help="lane names, kind clean: the sites whose identity is open, one id per line; may be "
        "repeated, and is required for wave and plan. The ids exports: the sites to leave out",
    )


def findings_option(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--findings",
        type=Path,
        default=None,
        help="lanes ids and names: the site review's findings of the lane's aspect, as "
        "`site_review/run.py findings --aspect identity|name --out FILE` writes them",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--lane",
        required=True,
        choices=[retarget.LANE, scope_judge.LANE, names_judge.LANE, IDS.LANE],
    )
    parser.add_argument("--kind", choices=["clean", "spoken"], help="lane names: which write")
    parser.add_argument("--run-dir", type=Path, default=None, help="the discovery's directory")
    parser.add_argument(
        "--root", type=Path, default=None, help="the main checkout (the wiki cache)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def stage_command(name: str, help_: str) -> argparse.ArgumentParser:
        cmd = sub.add_parser(name, help=help_)
        cmd.add_argument("--stage", required=True)
        cmd.add_argument(
            "--stage-dir",
            type=Path,
            default=None,
            help="where the stage keeps its rounds (default: <run dir>/<lane>/<stage>; a "
            "calibration run keeps its own)",
        )
        cmd.add_argument(
            "--as-role",
            default=None,
            help="answer as this role instead of the stage's (the pilot judge's gold labelling)",
        )
        return cmd

    for name in ("export", "export-reask", "export-moved"):
        cmd = stage_command(name, "a round of questions into a new handoff directory")
        cmd.add_argument("--handoff", required=True, type=Path)
        if name == "export":
            cmd.add_argument("--pilot", type=int, default=0)
            cmd.add_argument("--sites-file", type=Path, default=None)
            cmd.add_argument(
                "--leads",
                type=Path,
                default=None,
                help="retarget-web: the site review's identity findings, one JSON line each",
            )
            cmd.add_argument(
                "--exclude-retarget",
                action="store_true",
                help="name-clean-web and name-clean-recheck: leave out the records D13 re-targets, "
                "retires, merges or holds (pass it to both stages); the ids stages: every record of its "
                "funnel it is not through with",
            )
            cmd.add_argument(
                "--hard",
                action="store_true",
                help="name-clean-web and name-clean-recheck: leave out the names with nothing but a "
                "comma qualifier and those already an English form of their item, except the ones "
                "the site review flagged (pass it to both stages)",
            )
        if name in ("export", "export-moved"):
            hold_option(cmd)
            findings_option(cmd)
    for name in ("brief", "check-answer"):
        cmd = stage_command(name, "the agent's brief / the shape of one answer")
        cmd.add_argument("--round", required=True)
        cmd.add_argument("--batch-id", required=True)
    sub.choices["check-answer"].add_argument("--label", required=True)
    sub.choices["check-answer"].add_argument("--text-file", required=True, type=Path)
    importer = stage_command(
        "import", "fetch, quote-check, decide; needs a passed calibration verdict"
    )
    importer.add_argument("--round", required=True)
    importer.add_argument(
        "--calibration",
        help="the calibration id of the stage's role; not named for a role that stands by owner "
        "decision D159/D154 (roles.owner_standing), required for any other",
    )
    importer.add_argument("--calibration-root", type=Path, default=CC.CALIBRATION_ROOT)
    stage_command("status", "rounds and decisions of a stage")
    agree = stage_command("agreement", "the verdicts of two imports of the same questions")
    agree.add_argument("--other-stage-dir", required=True, type=Path)

    findings_option(
        sub.add_parser("result", help="the stage results and the lists the other lanes read")
    )
    findings_option(
        sub.add_parser("candidates", help="lane ids: read the leads of every site from Wikidata")
    )
    for name in ("wave", "plan", "plan-links", "plan-names", "verify", "handoffs", "step"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--wave", required=True, type=wave_label)
        if name == "wave":
            cmd.add_argument("--limit", type=int, default=waves.SITES_PER_WAVE)
        if name in ("wave", "plan"):
            hold_option(cmd)
        if name in ("wave", "plan-links"):
            findings_option(cmd)
    sub.choices["step"].add_argument(
        "step_command",
        choices=["check", "rehearse", "probe-guards", "apply", "verify", "rehearse-rollback"],
    )
    sub.choices["step"].add_argument("--step", type=int, default=retarget_plan.LINK_STEP)
    chain = sub.add_parser("chain-done", help="record that a stage landed for the wave's sites")
    chain.add_argument("--wave", required=True, type=wave_label)
    chain.add_argument("--stage-name", required=True, choices=list(retarget_plan.CHAIN))
    chain.add_argument("--stamp", required=True)
    chain.add_argument("--sites", nargs="*", default=[])
    ready = sub.add_parser("chain-ready", help="the sites a stage may start on")
    ready.add_argument("--stage-name", required=True, choices=list(retarget_plan.CHAIN))
    sub.add_parser("chain-status", help="every site of every wave and where its chain stands")
    return parser


STAGE_COMMANDS = {
    "export",
    "export-reask",
    "export-moved",
    "brief",
    "check-answer",
    "import",
    "status",
    "agreement",
}


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    run = args.run_dir or common.run_dir()
    try:
        if getattr(args, "findings", None) is not None and not (
            args.lane == IDS.LANE
            or (args.lane == names_judge.LANE and args.command in ("export-moved", "result"))
        ):
            raise UsageError(
                "--findings belongs to lane ids and to `export-moved` and `result` of lane names (the "
                "questions of a name take them from names_triage.py --findings)"
            )
        if args.command in STAGE_COMMANDS:
            return cmd_stage(args, run)
        if args.lane == retarget.LANE:
            return cmd_retarget(args, run)
        if args.lane == scope_judge.LANE:
            return cmd_scope(args, run)
        if args.lane == IDS.LANE:
            return cmd_ids(args, run)
        if not args.kind:
            raise UsageError("lane names needs --kind clean or --kind spoken")
        return cmd_names(args, run)
    except (
        UsageError,
        R.RoundError,
        waves.WaveError,
        OH.HandoffError,
        Q.AuditError,
        MP.PlanError,
        CW.ChunkError,
        StepError,
        common.IdentityError,
        CC.CalibrationError,
    ) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
