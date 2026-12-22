"""Retirements on two agreeing, sourced answers through the scope-window lane (D162, 2026-12-21).

## The decision it carries out

D162 (owner, 2026-12-21): a non-site is retired without asking when two independent checks agree, each
with a source and a quote; a split verdict goes on the owner list. `identity/run.py --lane
scope-window` already works that way for its own population. This module takes the pairs of answers
other lanes hold: the re-target lane's confirmed `RETIRE` (`identity/retarget.py`), or the answers of
the re-target and the scope-window question about one record.

## The input

`--file` holds one JSON line per site:

    {"site_id": ..., "verdict": ..., "reason": <one or two sentences>,
     "first":  {"answer_path": <file>, "url": ..., "quote": ...},
     "second": {"answer_path": <file>, "url": ..., "quote": ...}}

`answer_path` is a recorded handoff answer (`<handoff>/<batch>/<stage>/<label>.answer.json`), relative
to the main checkout or absolute. The verdicts and the reason each writes:

* `RETIRE`           - nothing ancient is designated at the point: `E3: not an archaeological site
                       (modern): <reason>`;
* `NOT_A_SITE`       - `E3: not an archaeological site (<the first answer's kind>): <reason>`;
* `OUT_OF_WINDOW`    - `E3: period_start <the first answer's found_start> is past the cutoff; <quote>`;
* `MEDIEVAL_SUBJECT` - `D58: a medieval Old World subject (<kind>): <reason>; <quote>`.

**The file is not believed.** Each answer is read as the answer to its own prompt
(`opus_handoff.read_answer`), it is the answer about this site, and it carries the URL and the quote.
A row that breaks one of these stops the plan.

**What two answers are.** The first answers a web question (`QUESTIONS`: `retarget-web` or
`scope-window-web`). The second is the adversarial re-check of that same question, or the answer to
the *other* web question. Two rounds of one web question are one check, not two: the second round
exists because the first was not counted. Such a pair stops the plan. An answer from a second round
may still be one of the two: what the round before it said is among the other answers below.

**When they agree.** The first gives the row's verdict. The second gives the same one (`RETIRE` and
`NOT_A_SITE` are the two questions' words for one verdict), or CONFIRMs it: its prompt shows that very
proposal, and it was answered after the first. And **no other recorded answer about the site** to one of
the four questions says anything else (`other_answers`: every handoff directory, earlier rounds,
answers that were held and calibrations included). One REJECT, KEEP or other verdict is a split.
Then each quote of both answers is looked for on its page (`opus_audit/quotes.py`, pages kept in the
lane's directory), not only the two the row names.

**What is left open goes to the owner.** A split, a quote that is not there, an entry that moved and a
start inside the window are skipped with their reason and written to `OWNER_LIST.jsonl` beside the
plan, which `owner_list_final.py` reads.

## The write

`scope-window-<wave>` (`identity_lanes.scope_window_lane`), as `scope_owner.py` writes it: two cells per
site in one transaction, premise the entry, both quotes in the journal's evidence, the rollback beside
the plan. Give it a wave label no other scope plan uses.

    M=scripts/remediation/mechanical
    $M/scope_agree.py plan   --wave W --file RETIRE_LIST.jsonl   (read-only; fetches the cited pages)
    $M/apply.py --lane scope-window-W --emit | --rehearse | --probe-guards | --apply | --rehearse-rollback
    $M/scope_owner.py verify --wave W                            (read-only; 0 deviations)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import opus_handoff as OH  # noqa: E402
from identity import answers as A  # noqa: E402
from identity import common, plan_files, retarget, rounds, scope_judge, waves  # noqa: E402
from l5 import web  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from mechanical import plan as MP  # noqa: E402
from mechanical.apply import lane_dir  # noqa: E402
from mechanical.identity_lanes import scope_window_lane  # noqa: E402
from mechanical.lane import D50_DISPUTED_SITES, Lane  # noqa: E402
from pipeline.utils.public_sites import RETIRED  # noqa: E402

RETIRE = retarget.RETIRE
VERDICTS = (RETIRE, *scope_judge.RETIRING)
#: The web questions, each with its own adversarial re-check.
QUESTIONS = {retarget.WEB: retarget.RECHECK, scope_judge.WEB: scope_judge.RECHECK}
#: The two questions' words for "no ancient site".
NO_SITE = frozenset({RETIRE, scope_judge.NOT_A_SITE})
KEYS = frozenset({"site_id", "verdict", "reason", "first", "second"})
WITNESS_KEYS = frozenset({"answer_path", "url", "quote"})
RULE = "d162-two-answers"
#: The input rows as they were planned, beside the plan; also the mark that the plan is this module's.
AGREED_FILE = "AGREED.jsonl"
PAGES_DIR = "pages"
#: The skips the owner decides, and the file that carries them (`owner_list_final.RUN_LISTS`).
OWNER_FILE = "OWNER_LIST.jsonl"
SPLIT = "split"
OPEN_SKIPS = frozenset({SPLIT, "quote-not-found", "entry-moved", "in-window"})
#: Where every lane keeps its handoff directories.
HANDOFFS = Path("output") / "remediation" / "handoff"
D162 = {
    "source": "owner decision D162 (2026-12-21): retire a non-site when two independent, sourced checks agree",
    "url": "output/remediation/OWNER_DECISIONS_2026-10-08.md",
    "quote": "Ja, bei zwei gleichen Urteilen",
}


@dataclass(frozen=True)
class Witness:
    """One recorded answer about the site, and the quote the row takes from it."""

    path: Path
    stage: str
    prompt: str
    answer: OH.Answer
    data: Mapping[str, Any]
    url: str
    quote: str

    def evidence(self) -> dict[str, str]:
        source = (
            f"{self.answer.answered_by} ({self.answer.model}, {self.answer.answered_at}): "
            f"{self.data['verdict']} ({'/'.join(self.path.parts[-4:])})"
        )
        return {"source": source, "url": self.url, "quote": self.quote}


@dataclass(frozen=True)
class Pair:
    site_id: str
    verdict: str
    reason: str
    first: Witness
    second: Witness


def read_witness(row: Mapping[str, Any], site_id: str, where: str, root: Path) -> Witness:
    """The recorded answer of one side of a row, proved to be about the site and to carry the quote."""
    A.exact(row, WITNESS_KEYS, where)
    path = root / row["answer_path"]
    if not path.is_file():
        raise MP.PlanError(f"{where}: no answer at {path}")
    handoff, batch, stage = path.parents[2], path.parents[1].name, path.parent.name
    asked = [
        line
        for line in OH.read_manifest(handoff, batch).values()
        if line["stage"] == stage and handoff / line["answer_path"] == path
    ]
    if len(asked) != 1:
        raise MP.PlanError(f"{where}: {path} answers no question of its batch's manifest")
    prompt = (handoff / asked[0]["prompt_path"]).read_bytes().decode("utf-8")
    answer = OH.read_answer(
        handoff, batch_id=batch, stage=stage, label=asked[0]["label"], prompt=prompt
    )
    data = json.loads(answer.text)
    if missing := {"site_id", "verdict", "quotes"} - set(data):
        raise MP.PlanError(f"{where}: {path} carries no {', '.join(sorted(missing))}")
    if not data["site_id"] == asked[0]["label"] == site_id:
        raise MP.PlanError(f"{where}: {path} is about {data['site_id']}, not {site_id}")
    if {"url": row["url"], "quote": row["quote"]} not in data["quotes"]:
        raise MP.PlanError(f"{where}: the quote is not in {path} under {row['url']}")
    return Witness(path, stage, prompt, answer, data, row["url"], row["quote"])


def load_pairs(rows: Sequence[Mapping[str, Any]], root: Path) -> list[Pair]:
    """The rows with their answers read. A row that is not the input format, or that says what its
    answers do not carry, stops the plan: nothing of a file like that is written."""
    if not rows:
        raise MP.PlanError("the file holds no row")
    pairs: dict[str, Pair] = {}
    for number, row in enumerate(rows, start=1):
        where = f"row {number}"
        A.exact(row, KEYS, where)
        sid, verdict = str(row["site_id"]), row["verdict"]
        if MP.UUID_RE.fullmatch(sid) is None:
            raise MP.PlanError(f"{where}: {sid!r} is not a site id")
        if verdict not in VERDICTS:
            raise MP.PlanError(f"{where}: verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
        if sid in pairs:
            raise MP.PlanError(f"{where}: {sid} is listed twice")
        first, second = (
            read_witness(row[side], sid, f"{where} {side}", root) for side in ("first", "second")
        )
        if first.path == second.path:
            raise MP.PlanError(f"{where}: first and second are the same answer {first.path}")
        if first.stage not in QUESTIONS:
            raise MP.PlanError(f"{where}: the first answer is of {first.stage}, no web question")
        if second.stage not in {QUESTIONS[first.stage], *QUESTIONS} - {first.stage}:
            raise MP.PlanError(
                f"{where}: an answer to {second.stage} is no second check of {first.stage}: that is "
                f"{QUESTIONS[first.stage]} or the other web question"
            )
        if first.answer.answered_by == second.answer.answered_by:
            raise MP.PlanError(
                f"{where}: both answers were answered by the same {first.answer.answered_by}: "
                "they are not independent"
            )
        pairs[sid] = Pair(sid, verdict, A.text_of(row["reason"], where), first, second)
    return list(pairs.values())


def same(verdict: str) -> frozenset[str]:
    """The words an answer may use for `verdict`."""
    return NO_SITE if verdict in NO_SITE else frozenset({verdict})


def other_answers(pairs: Sequence[Pair], root: Path) -> dict[str, list[str]]:
    """By site, every recorded answer to one of the four questions that is not the row's own and does
    not say its verdict, in words: from the handoff directory of `root` and from those the row's
    answers lie in."""
    stages = [stage for question in QUESTIONS.items() for stage in question]
    known = root / HANDOFFS
    if not known.is_dir():
        raise MP.PlanError(f"{known} is missing: an answer that disagrees could not be seen")
    folders = {known.resolve()} | {
        w.path.resolve().parents[3] for p in pairs for w in (p.first, p.second)
    }
    asked = [d for folder in sorted(folders) for s in stages for d in folder.glob(f"*/*/{s}")]
    out: dict[str, list[str]] = {}
    for pair in pairs:
        own = {pair.first.path.resolve(), pair.second.path.resolve()}
        for directory in asked:
            path = directory / f"{pair.site_id}.answer.json"
            if path.resolve() in own or not path.is_file():
                continue
            answer = json.loads(path.read_text(encoding="utf-8"))
            said = json.loads(answer["text"])["verdict"]
            if said == scope_judge.CONFIRM:
                prompt = path.with_name(f"{pair.site_id}.prompt.txt").read_text(encoding="utf-8")
                agrees = any(f"(verdict {v})" in prompt for v in same(pair.verdict))
            else:
                agrees = said in same(pair.verdict)
            if not agrees:
                out.setdefault(pair.site_id, []).append(
                    f"{answer['answered_by']} says {said} ({'/'.join(path.parts[-4:])})"
                )
    return out


def disagreement(pair: Pair) -> str:
    """Why the two answers do not agree on the row's verdict; empty when they do."""
    first, second = pair.first.data["verdict"], pair.second.data["verdict"]
    if first != pair.verdict:
        return f"the first answer says {first}, not {pair.verdict}"
    if second in same(pair.verdict):
        return ""
    if second != scope_judge.CONFIRM:
        return f"the second answer says {second}, not {pair.verdict} or {scope_judge.CONFIRM}"
    if f"(verdict {pair.verdict})" not in pair.second.prompt:
        return f"the second answer confirms another proposal than {pair.verdict}"
    if datetime.fromisoformat(pair.second.answer.answered_at) < datetime.fromisoformat(
        pair.first.answer.answered_at
    ):
        return "the second answer was given before the first: it confirms an earlier proposal"
    return ""


def moved(pair: Pair, now: Mapping[str, Any]) -> str:
    """What the entry holds now that one of the two prompts did not show; empty when nothing."""
    shown = {"name": str(now["name"]), "point": f"{now['lat']}, {now['lon']}"}
    return "; ".join(
        f"{what} {text!r} is not in the {side} answer's question"
        for side, witness in (("first", pair.first), ("second", pair.second))
        for what, text in shown.items()
        if text not in witness.prompt
    )


def reason_of(pair: Pair, cutoff: int) -> str | None:
    """The `scope_reason` of the pair, in the texts the lane's read-back counts; `None` when the
    start the first answer found lies inside the window."""
    if pair.verdict in NO_SITE:
        # the re-target question asks for no kind: its RETIRE is "the modern place only"
        said = [w.data for w in (pair.first, pair.second)]
        kinds = [d["kind"] for d in said if d["verdict"] == scope_judge.NOT_A_SITE]
        verdict, kind, start = scope_judge.NOT_A_SITE, kinds[0] if kinds else "modern", None
    else:
        verdict = pair.verdict
        kind, start = pair.first.data["kind"], pair.first.data["found_start"]
    if verdict == scope_judge.OUT_OF_WINDOW and start <= cutoff:
        return None
    if verdict == scope_judge.NOT_A_SITE and kind not in scope_judge.KINDS:
        raise MP.PlanError(f"{pair.site_id}: kind {kind!r} is not one of {scope_judge.KINDS}")
    if verdict == scope_judge.MEDIEVAL_SUBJECT and kind not in scope_judge.MEDIEVAL_KINDS:
        raise MP.PlanError(
            f"{pair.site_id}: kind {kind!r} is not one of {scope_judge.MEDIEVAL_KINDS}"
        )
    data = {
        "kind": kind,
        "found_start": start,
        "why": pair.reason,
        "quotes": [{"quote": pair.first.quote, "outcome": Q.FOUND}],
    }
    return scope_judge.reason_of(verdict, data, {})


def _quotes(pair: Pair) -> list[dict[str, str]]:
    return [
        {"url": q["url"], "quote": q["quote"]}
        for w in (pair.first, pair.second)
        for q in w.data["quotes"]
    ]


def owner_rows(
    pairs: Sequence[Pair],
    skipped: Sequence[Mapping[str, Any]],
    live: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The skips that stay open (`OPEN_SKIPS`), as an owner list carries them. `scope_status` is the
    site's now: once it is another one, a later decision has answered the row."""
    verdicts = {p.site_id: p.verdict for p in pairs}
    return [
        {
            "site_id": s["site_id"],
            "name": s["name"],
            "state": s["reason"],
            "verdict": verdicts[s["site_id"]],
            "reason": s["note"],
            "scope_status": live[s["site_id"]]["scope_status"],
        }
        for s in skipped
        if s["reason"] in OPEN_SKIPS
    ]


def build(
    pairs: Sequence[Pair],
    live: Mapping[str, Mapping[str, Any]],
    library: Q.Library,
    lane: Lane,
    others: Mapping[str, Sequence[str]],
) -> tuple[list[MP.Verdict], list[dict[str, Any]]]:
    """The cells of every site both answers retire, and the skips with their reasons; `others` is
    what the other recorded answers object (`other_answers`)."""
    changes: list[MP.Verdict] = []
    skipped: list[dict[str, Any]] = []
    for pair in sorted(pairs, key=lambda p: p.site_id):
        sid, now = pair.site_id, live.get(pair.site_id)

        def skip(reason: str, note: str, sid: str = sid, now: Any = now) -> None:
            name = now["name"] if now else None
            skipped.append({"site_id": sid, "name": name, "reason": reason, "note": note})

        if now is None:
            skip("gone", "the site is no longer in unified_sites")
            continue
        if now["source_id"] != MP.CURATED_SOURCE:
            skip("not-curated", f"a {now['source_id']} row")
            continue
        if now["scope_status"] == RETIRED:
            skip("already-retired", f"retired: {now['scope_reason']!r}")
            continue
        if sid in D50_DISPUTED_SITES:
            skip("d50-disputed", "D50 shows it as a disputed site (`lane.D50_NOT_RETIRED`)")
            continue
        if differs := disagreement(pair) or "; ".join(others.get(sid, ())):
            skip(SPLIT, f"{differs}: for the owner list (D162)")
            continue
        if changed := moved(pair, now):
            skip("entry-moved", f"the entry is not the one both answers judged: {changed}")
            continue
        found, _, why = A.check_quotes(_quotes(pair), sid, library)
        if not found:
            skip("quote-not-found", why)
            continue
        region, cutoff = scope_judge.cutoff_of({**now, "id": sid})
        reason = reason_of(pair, cutoff)
        if reason is None:
            start = pair.first.data["found_start"]
            skip("in-window", f"a start of {start} is not past {cutoff} ({region})")
            continue
        evidence = (pair.first.evidence(), pair.second.evidence(), D162)
        for column, value in (("scope_status", RETIRED), ("scope_reason", reason)):
            changes.append(
                MP.Verdict(
                    site_id=sid,
                    site_name=str(now["name"]),
                    ok=True,
                    old_value=now[column],
                    new_value=value,
                    rule=RULE,
                    reason="",
                    note=f"{column} {now[column]!r} -> {value!r}",
                    phase3=False,
                    finding_test_id=lane.test_id,
                    evidence=evidence,
                    premise=str(now["premise"]),
                    column=column,
                )
            )
    return changes, skipped


def plan(
    wave: str,
    file: Path,
    *,
    root: Path | None = None,
    read: Callable[[str], list[dict[str, Any]]] | None = None,
    http: Callable[[], AbstractContextManager[Any]] = web.client,
) -> dict[str, Any]:
    lane = scope_window_lane(wave)
    out = lane_dir(lane)
    if (out / "PLAN.jsonl").exists() and not (out / AGREED_FILE).exists():
        raise MP.PlanError(f"{out} holds another module's scope plan: take another wave label")
    rows = common.read_jsonl(file)
    root = root or common.main_checkout()
    pairs = load_pairs(rows, root)
    if len(pairs) > waves.SITES_PER_WAVE:
        raise MP.PlanError(f"{len(pairs)} sites exceed one wave of {waves.SITES_PER_WAVE}")
    reader = read or MP.psql_json_reader(read_only=True)
    live = {str(r["site_id"]): r for r in reader(scope_judge.live_sql([p.site_id for p in pairs]))}
    others = other_answers(pairs, root)
    pages = out / PAGES_DIR
    with http() as client:
        Q.collect({q["url"] for p in pairs for q in _quotes(p)}, pages, client, now=rounds.now_utc)
    changes, skipped = build(pairs, live, Q.Library(REPO, pages), lane, others)
    owner = owner_rows(pairs, skipped, live)
    counters = {
        "sites": len({c.site_id for c in changes}),
        "cells": len(changes),
        "skipped": len(skipped),
        "owner_list": len(owner),
    }
    mech = MP.Plan(tuple(changes), (), built_at=rounds.now_utc(), counters=counters, lane=lane)
    lines = [
        *plan_files.header_lines(
            mech,
            "D162 retirements on two agreeing answers",
            "scripts/remediation/mechanical/scope_agree.py",
        ),
        *[
            f"* **{c.site_name}** (`{c.site_id}`): {c.old_value!r} -> {c.new_value!r}"
            for c in changes
            if c.column == "scope_reason"
        ],
        *plan_files.skipped_lines(skipped),
        "",
    ]
    plan_files.write_cell_plan(mech, skipped, out, "\n".join(lines))
    common.write_jsonl(out / AGREED_FILE, rows)
    common.write_jsonl(out / OWNER_FILE, owner)
    return {**counters, "lane": lane.name, "dir": str(out)}


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--wave", required=True)
    p.add_argument("--file", type=Path, required=True, help="the JSON lines of the agreeing pairs")
    p.add_argument("--root", type=Path, default=None, help="main checkout (default: found)")
    args = ap.parse_args(argv)
    try:
        print(json.dumps(plan(args.wave, args.file, root=args.root), indent=1, sort_keys=True))
        return 0
    except (MP.PlanError, OH.HandoffError, common.IdentityError, ValueError, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
