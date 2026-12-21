"""Lane wd5s: every open and every flagged field of a list of sites, one question per site.

Owner decision D160 (2026-12-20) re-opened everything that is missing, unclear or wrong. The older
runs ask one kind of field each and never a value a source stands behind; this run (`rule.OPEN_FIELDS`)
takes a list of sites and asks each of them, in one question, every field that is

* `referent-changed` - D13 moved the record to another place (`HANDOFF_POINT_TYPE.jsonl` of its
  waves): the point, the type and the start may still be the old place's, sourced or not. The point
  D13 quoted is shown as a lead;
* `empty` - `period_start`, `site_type` or `source_url` holds nothing (a point is never empty);
* `review-wrong` / `review-unclear` - the site review (`site_review/run.py`, `REVIEW.jsonl`, the
  latest round of each site) calls the stored value wrong or unclear. A sourced value is asked and
  may be replaced then: the finding and its quote are the reason on record, in the question, in the
  re-check and in the journal. A wrong location asks the country too. A finding about a value that was
  written after the review read the site is stale and is not used (counted);
* `unsourced-point` - no lane sourced the point and the last pass that asked it kept none.

The name is not asked, and nothing is asked twice: a field an earlier run of this lane decided for
the same reason (and the same finding) is left out - but an answer the re-check rejected is asked once
more, because the reject often names the better value and cannot write it. Quotes that earlier passes found for a field are
shown with what became of them; for a record that was moved they are the old place's and are not.

**A point that is no point.** A road, a wall, an aqueduct, a canal or a region has no one point: it is
not asked, it stays, and `LEFT_POINTS.jsonl` of the run carries it to the owner list.

    open_fields.py export --out RUN
        what `population.py export` writes, NAMES.jsonl (the names on record) and WRITTEN.jsonl (when
        each column was last written): read-only SELECTs
    open_fields.py list --out RUN --to SITES.jsonl [--review REVIEW.jsonl] [--referent FILE ...]
                   [--sample N --seed S]
        every shown site with something to ask, one line {"site_id", "reason"} each
    open_fields.py build --out RUN --root HARVEST --sites SITES.jsonl [--review ...] [--referent ...]
        RUN.json, CLASSIFIED.jsonl, COUNTS.json and LEFT_POINTS.jsonl, from files only

`--out` is `<fields>/wd5s/<label>`: the final owner list reads the runs it finds there, by label, so a
label starts with its date. After `build` the run goes the way of a wd5 run (`handoff.py`,
`adversarial.py`, `plan.py`, `wd5_wave.sh W RUN wd5s`); the write lanes are `fields-wd5s-<wave>-sNNN`.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from bcases.classify import is_linear_or_areal_class  # noqa: E402
from mechanical.plan import psql_json_reader  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from fields import adversarial as AD  # noqa: E402
from fields import answers as A  # noqa: E402
from fields import classify as C  # noqa: E402
from fields import handoff as HO  # noqa: E402
from fields import harvest as H  # noqa: E402
from fields import owner_list as OL  # noqa: E402
from fields import population as POP  # noqa: E402
from fields import rule as R  # noqa: E402

RULE = R.OPEN_FIELDS
NAMES_FILE, WRITTEN_FILE = "NAMES.jsonl", "WRITTEN.jsonl"
#: The runs whose answers are shown and whose last word on a point counts, oldest first; the
#: listed-point runs and the earlier runs of this lane follow them (`history_runs`).
HISTORY_RUNS = (
    *POP.WD1_RUN_NAMES, *POP.REASK_HISTORY_RUNS,
    "wd5-reask", "wd5r/pilot", "wd5r/pilot2", "d121/d124",
)  # fmt: skip
#: The review's aspect of each field it can flag.
ASPECTS = {
    "coordinates": "location",
    "period_start": "period",
    "site_type": "site_type",
    "source_url": "source_url",
}
WRONG, UNCLEAR, MISSING = "wrong", "unclear", "missing"
#: What D13 leaves to this lane (`identity/retarget_plan.py` writes the links, the source_url and the
#: name itself).
REFERENT_FIELDS = ("coordinates", "period_start", "site_type")
#: Site types that are lines on a map.
LINEAR_TYPES = frozenset({"Road", "Road/avenue/trackway", "Aqueduct", "Wall", "Megalithic walls"})
#: The one type that holds both: a cistern has a point, a canal has none. The name says which.
MIXED_TYPE = "Reservoir/aqueduct/canal"
#: Classes of an item that is an area, beside `bcases.classify.LINEAR_OR_AREAL_WORDS`.
AREA = re.compile(r"\b(region|valley|defen[cs]e line|geographic(al)? area)\b")
#: Classes that frame a site and say nothing of its shape: a ruined city that is a park has a point.
FRAMES = re.compile(r"\b(world heritage site|(archaeological|historical) park|grave field)\b")
EARLIER_SHOWN, EARLIER_CHARS = 5, 400
#: How often a question is asked when the re-check rejects its answer.
ASKED_AT_MOST = 2

NAMES_SQL = """\
SELECT n.site_id::text AS site_id, json_agg(DISTINCT n.name ORDER BY n.name) AS names
  FROM unified_site_names n
  JOIN unified_sites u ON u.id = n.site_id
 WHERE u.source_id = 'ancient_nerds'
 GROUP BY n.site_id
 ORDER BY 1"""
WRITTEN_SQL = """\
SELECT c.row_pk AS site_id, c.column_name,
       to_char(max(c.applied_at) AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"+00:00"') AS written_at
  FROM remediation_change_log c
  JOIN unified_sites u ON u.id::text = c.row_pk
 WHERE c.table_name = 'unified_sites' AND u.source_id = 'ancient_nerds'
   AND c.column_name IN ('lat', 'lon', 'period_start', 'site_type', 'source_url', 'country')
 GROUP BY c.row_pk, c.column_name
 ORDER BY 1, 2"""


class OpenFieldsError(RuntimeError):
    """The run cannot be built from these inputs. Nothing is written."""


# ------------------------------------------------------------------------------ the inputs
def export(out: Path, *, reader: Callable[[str], list[dict[str, Any]]]) -> dict[str, Any]:
    counts = POP.export(out, reader=reader)
    for name, sql in ((NAMES_FILE, NAMES_SQL), (WRITTEN_FILE, WRITTEN_SQL)):
        rows = reader(sql)
        HO._write_jsonl(out / name, rows)
        counts[name.removesuffix(".jsonl").lower()] = len(rows)
    return counts


def read_review(path: Path | None) -> dict[str, dict[str, Any]]:
    """Each site's row of its latest review round."""
    latest: dict[str, dict[str, Any]] = {}
    for row in [] if path is None else POP._read_jsonl(path):
        known = latest.get(row["site_id"])
        if known is None or row["round"] > known["round"]:
            latest[row["site_id"]] = row
    return latest


def read_referents(paths: Sequence[Path]) -> dict[str, dict[str, Any]]:
    """Each re-targeted site's hand-off row; the last wave that names a site is the one that holds."""
    return {row["site_id"]: row for path in paths for row in POP._read_jsonl(path)}


def history_runs(fields_dir: Path, mine: Path) -> list[str]:
    """`HISTORY_RUNS`, then the decided listed-point and wd5s runs by label, without `mine`."""
    later = [
        f"{parent}/{path.parent.name}"
        for parent in (POP.POINT_RUNS, RULE.stage)
        for path in sorted((fields_dir / parent).glob(f"*/{HO.DECISIONS_FILE}"))
        if path.parent.resolve() != mine.resolve()
    ]
    return [*HISTORY_RUNS, *later]


@dataclass(frozen=True)
class Inputs:
    """Everything the fields of a site are opened from."""

    stored: Mapping[str, Mapping[str, Any]]
    made: Mapping[tuple[str, str], Mapping[str, Any]]
    names: Mapping[str, Sequence[str]]
    written: Mapping[tuple[str, str], str]
    review: Mapping[str, Mapping[str, Any]]
    review_file: str
    referents: Mapping[str, Mapping[str, Any]]
    #: (site, field) -> its last decision over `history_runs`
    decided: Mapping[tuple[str, str], Mapping[str, Any]]
    #: (site, field) -> the quotes found for it, newest first
    quotes: Mapping[tuple[str, str], Sequence[Mapping[str, str]]]
    #: (site, field, why, finding) an earlier run of this lane settled (`_settled`)
    asked: frozenset[tuple[str, str, str, str | None]]


def _became(attempt: Mapping[str, Any], decision: Mapping[str, Any] | None) -> str:
    """What an earlier answer came to, in words for the question."""
    answer = attempt["answer"]
    said = f"answered {answer['decision']} {answer.get('period_name') or answer['value']!r}"
    if not attempt["counted"]:
        return f"{said}, not counted: {attempt['reason']}"
    check = (decision or {}).get("adversarial")
    if check and "original" in check and check["original"]["round"] == attempt["round"]:
        return f"{said}, not confirmed by the re-check: {check['reason']}"
    return said


def _found_quotes(
    run: Path, decisions: Mapping[tuple[str, str], Mapping[str, Any]]
) -> Iterable[tuple[tuple[str, str], dict[str, str]]]:
    for attempt in reversed(POP._read_jsonl(run / HO.ATTEMPTS_FILE)):
        cell = (attempt["site_id"], attempt["field"])
        for quote in attempt["quotes"]:
            if quote["outcome"] == Q.FOUND:
                yield (
                    cell,
                    {
                        "url": quote["source"],
                        "quote": quote["quote"][:EARLIER_CHARS],
                        "became": _became(attempt, decisions.get(cell))[:EARLIER_CHARS],
                    },
                )


def _settled(
    asked: Mapping[tuple[str, str, str, str | None], Sequence[Mapping[str, Any]]],
) -> frozenset[tuple[str, str, str, str | None]]:
    """The questions the runs of this lane need not ask again: each one's decisions, less a question
    whose only answer the re-check rejected."""
    return frozenset(
        question
        for question, decisions in asked.items()
        if len(decisions) >= ASKED_AT_MOST or not _rejected(decisions[-1])
    )


def _rejected(decision: Mapping[str, Any]) -> bool:
    return (decision.get("adversarial") or {}).get("verdict") == AD.REJECT


def read_inputs(
    out: Path, *, review: Path | None, referents: Sequence[Path], fields_dir: Path
) -> Inputs:
    decided: dict[tuple[str, str], Mapping[str, Any]] = {}
    quotes: dict[tuple[str, str], list[dict[str, str]]] = {}
    asked: dict[tuple[str, str, str, str | None], list[Mapping[str, Any]]] = {}
    runs = history_runs(fields_dir, out)
    for name in runs:
        run = fields_dir / name
        rows = {(d["site_id"], d["field"]): d for d in POP._read_jsonl(run / HO.DECISIONS_FILE)}
        decided.update(rows)
        mine: dict[tuple[str, str], list[dict[str, str]]] = {}
        for cell, quote in _found_quotes(run, rows):
            mine.setdefault(cell, []).append(quote)
        for cell, found in mine.items():
            quotes[cell] = [*found, *quotes.get(cell, [])]
        if name.startswith(f"{RULE.stage}/"):
            for site, line in HO.read_classified(run).items():
                for field, opened in line["open"].items():
                    if (site, field) in rows:
                        question = _question(site, field, opened)
                        asked.setdefault(question, []).append(rows[(site, field)])
    return Inputs(
        stored=C.read_stored(out),
        made=POP.read_made(out),
        names={r["site_id"]: r["names"] for r in POP._read_jsonl(out / NAMES_FILE)},
        written={
            (r["site_id"], r["column_name"]): r["written_at"]
            for r in POP._read_jsonl(out / WRITTEN_FILE)
        },
        review=read_review(review),
        review_file="" if review is None else POP._shown(review),
        referents=read_referents(referents),
        decided=decided,
        quotes={cell: _distinct(found) for cell, found in quotes.items()},
        asked=_settled(asked),
    )


def _distinct(quotes: Sequence[Mapping[str, str]]) -> list[Mapping[str, str]]:
    seen: dict[tuple[str, str], Mapping[str, str]] = {}
    for quote in quotes:
        seen.setdefault((quote["url"], Q.normalise(quote["quote"])), quote)
    return list(seen.values())[:EARLIER_SHOWN]


# ------------------------------------------------------------------------------ the open fields
def _question(site: str, field: str, opened: Mapping[str, Any]) -> tuple[str, str, str, str | None]:
    """What makes two questions the same: the field, its reason and the finding that has a quote."""
    finding = opened["finding"]
    return site, field, opened["why"], finding["source"] if finding and finding["quotes"] else None


def _written_since(site: str, field: str, inputs: Inputs, read_at: str) -> bool:
    """Whether the field was written after the review read it: its finding is of the old value."""
    columns = POP.FIELD_COLUMNS.get(field, (field,))
    times = [inputs.written[(site, c)] for c in columns if (site, c) in inputs.written]
    read = datetime.fromisoformat(read_at)
    return any(datetime.fromisoformat(at) > read for at in times)


def review_finding(
    site: str, field: str, inputs: Inputs, skipped: Counter[str]
) -> tuple[str, dict[str, Any]] | None:
    """The latest review's `(status, finding)` on `field`, or None when it has none that holds."""
    row = inputs.review.get(site)
    if row is None:
        return None
    found = row["aspects"].get(ASPECTS.get(field, "location"))
    if found is None or found["status"] not in (WRONG, UNCLEAR, MISSING):
        return None
    if field == "country" and found["status"] != WRONG:
        return None
    if _written_since(site, field, inputs, row["read_at"]):
        skipped[f"stale-finding:{field}"] += 1
        return None
    text = f"{found['status']}: {found.get('detail') or 'no detail'}"
    if found.get("proposed") is not None:
        text += f" (proposed: {found['proposed']})"
    quote = found.get("quote")
    finding = {
        "source": f"site review, round {row['round']}, read {row['read_at'][:10]}",
        "text": text,
        "quotes": [{"url": inputs.review_file, "quote": quote}] if quote else [],
    }
    return found["status"], finding


def referent_finding(row: Mapping[str, Any]) -> dict[str, Any]:
    """D13's hand-off as the finding of a question: which place the record names now, with the point
    D13 quoted for it."""
    item = "no Wikidata item"
    if row["qid"] is not None:
        item = f"{row['qid']}: {row['item_label']}, {row['item_description']}"
    return {
        "source": f"D13 re-target, wave {row['wave']}",
        "text": (
            f"the record was {row['old_name']!r} ({', '.join(row['old_qids']) or 'no item'}) and is "
            f"{row['name']!r} now ({item}); the new place's point, quoted then: {row['lat']}, "
            f"{row['lon']}, {row['moved_m']} m from the stored one"
        ),
        "quotes": [{"url": q["url"], "quote": q["quote"]} for q in row["quotes"]],
    }


def _unsourced_point(site: str, inputs: Inputs) -> bool:
    kinds = POP.made_kinds(inputs.stored[site], inputs.made, site)
    decision = inputs.decided.get((site, "coordinates"))
    return (
        POP.field_kind(kinds, "coordinates") != POP.SOURCED
        and decision is not None
        and decision["decision"] != A.KEEP
    )


def opened_fields(site: str, inputs: Inputs, skipped: Counter[str]) -> dict[str, dict[str, Any]]:
    """`{field: {"why", "wd1", "made", "finding", "earlier"}}` of one site, in the order asked."""
    stored = inputs.stored[site]
    moved = inputs.referents.get(site)
    out: dict[str, dict[str, Any]] = {}
    for field in C.ASKED_FIELDS:
        reviewed = review_finding(site, field, inputs, skipped)
        status, finding = reviewed or (None, None)
        if moved is not None and field in REFERENT_FIELDS:
            why, finding = POP.WHY_REFERENT, referent_finding(moved)
        elif field in C.FIELDS and POP.is_empty(field, stored):
            why = POP.WHY_EMPTY
        elif status in (WRONG, UNCLEAR):
            why = POP.WHY_REVIEW_WRONG if status == WRONG else POP.WHY_REVIEW_UNCLEAR
        elif field == "coordinates" and _unsourced_point(site, inputs):
            why, finding = POP.WHY_UNSOURCED_POINT, None
        else:
            continue
        earlier = [] if moved is not None else list(inputs.quotes.get((site, field), ()))
        opened = {"why": why, "wd1": None, "made": None, "finding": finding, "earlier": earlier}
        if _question(site, field, opened) in inputs.asked:
            skipped[f"asked-before:{field}"] += 1
            continue
        out[field] = opened
    return out


def no_one_point(line: Mapping[str, Any]) -> str | None:
    """Why the site has no one point - a line or an area on the map -, or None."""
    site_type = line["fields"]["site_type"]["stored"]
    if site_type in LINEAR_TYPES or (
        site_type == MIXED_TYPE and is_linear_or_areal_class(str(line["name"]))
    ):
        return f"the site type is {site_type}"
    labels = [str(c["label"]) for c in line["fields"]["site_type"]["evidence"].get("classes", [])]
    shapes = [label for label in labels if not FRAMES.search(label.lower())]
    if shapes and all(is_linear_or_areal_class(x) or AREA.search(x.lower()) for x in shapes):
        return f"its Wikidata item is a {', '.join(labels)}"
    return None


# ------------------------------------------------------------------------------ the list
def list_sites(inputs: Inputs, *, sample: tuple[int, int] | None = None) -> tuple[Any, Any]:
    """The lines of SITES.jsonl - every shown site with something to ask, or a seeded sample of them -
    and the counts."""
    skipped: Counter[str] = Counter()
    fields: Counter[str] = Counter()
    rows = []
    for site, stored in sorted(inputs.stored.items()):
        if stored["scope_status"] == "retired":
            continue
        opened = opened_fields(site, inputs, skipped)
        if opened:
            reason = "; ".join(f"{field}: {entry['why']}" for field, entry in opened.items())
            rows.append({"site_id": site, "reason": reason})
            fields.update(f"{field}:{entry['why']}" for field, entry in opened.items())
    listed = len(rows)
    if sample is not None:
        # a seeded draw that must repeat, not a secret
        rows = sorted(random.Random(sample[1]).sample(rows, sample[0]), key=lambda r: r["site_id"])  # noqa: S311
    return rows, {
        "sites": listed,
        "written": len(rows),
        "fields": dict(sorted(fields.items())),
        "skipped": dict(sorted(skipped.items())),
    }


# ------------------------------------------------------------------------------ the run
def build(
    root: Path,
    out: Path,
    *,
    listed: Mapping[str, str],
    inputs: Inputs,
    table: Mapping[str, C.ClassEntry],
    fields_dir: Path,
    facts: Mapping[str, Any],
) -> dict[str, Any]:
    """The run of the listed sites. A site that is unknown, retired or has nothing to ask is refused
    by name: a list that drifted from production would otherwise ask less than it says, silently."""
    if out.resolve().parent != (fields_dir / RULE.stage).resolve() or out.name == "write":
        raise OpenFieldsError(f"--out is {fields_dir / RULE.stage}/<label>, not {out}")
    if (out / HO.ROUNDS_FILE).exists():
        raise OpenFieldsError(f"{out} was asked already (ROUNDS.jsonl): a run is built once")
    skipped: Counter[str] = Counter()
    bad, opened = [], {}
    for site in sorted(listed):
        if site not in inputs.stored:
            bad.append(f"{site}: not a curated site of {C.STORED_FILE}")
        elif inputs.stored[site]["scope_status"] == "retired":
            bad.append(f"{site}: retired")
        else:
            opened[site] = opened_fields(site, inputs, skipped)
            if not opened[site]:
                bad.append(f"{site}: nothing open and nothing flagged")
    if bad:
        raise OpenFieldsError("the listed site(s) cannot be asked: " + "; ".join(bad))
    spellings = sorted({str(site["country"]) for site in H.read_sites(root) if site["country"]})
    links = POP.read_links(out)
    left: list[dict[str, Any]] = []

    def refine(line: Mapping[str, Any], _stored: Mapping[str, Any]) -> dict[str, Any] | None:
        site = str(line["site_id"])
        mine = dict(opened[site])
        moved = inputs.referents.get(site)
        reason = no_one_point(line) if "coordinates" in mine else None
        if reason is not None:
            point = mine.pop("coordinates")
            finding = point["finding"]
            left.append(
                {
                    "site_id": site,
                    "name": line["name"],
                    "country": line["country"],
                    "why": point["why"],
                    "stored": line["fields"]["coordinates"]["stored"],
                    "reason": f"{reason}: no one point is its place, the stored one stays"
                    + (f" ({finding['source']}: {finding['text']})" if finding else ""),
                }
            )
        if not mine:
            return None
        old = {line["name"], moved["old_name"] if moved else line["name"]}
        return {
            "asked": [field for field in C.ASKED_FIELDS if field in mine],
            "open": mine,
            # the links on record of a moved record are the old place's
            "links": [] if moved else links[site],
            "aliases": [name for name in inputs.names.get(site, ()) if name not in old],
            "fields": {
                **line["fields"],
                "country": {
                    "stored": line["country"],
                    "status": "STORED",
                    "reason": "the country on record",
                    "flags": [],
                    "evidence": {"spellings": spellings},
                },
            },
        }

    R.write_run(
        out,
        RULE,
        built_from={"harvest": POP._shown(root), **facts},
        listed=dict(sorted(listed.items())),
        **{R.PERIOD_RULE_KEY: R.D136},
    )
    counts = C.classify_all(root, out, table=table, part="all", refine=refine, only=set(listed))
    HO._write_jsonl(out / OL.LEFT_FILE, sorted(left, key=lambda row: row["site_id"]))
    counts["population"] = {
        "listed": len(listed),
        **POP._tally(out),
        "left_points": len(left),
        "skipped": dict(sorted(skipped.items())),
    }
    HO._write_json(out / C.COUNTS_FILE, counts)
    return counts


# ------------------------------------------------------------------------------ the CLI
def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {name: sub.add_parser(name) for name in ("export", "list", "build")}
    for command in commands.values():
        command.add_argument("--out", type=Path, required=True, help="<fields>/wd5s/<label>")
    for name in ("list", "build"):
        commands[name].add_argument("--review", type=Path, help="REVIEW.jsonl of the site review")
        commands[name].add_argument(
            "--referent", type=Path, nargs="+", default=[], help="HANDOFF_POINT_TYPE.jsonl of D13"
        )
        commands[name].add_argument(
            "--fields-dir", type=Path, default=POP.FIELDS_DIR, help="where the earlier runs live"
        )
    commands["list"].add_argument("--to", type=Path, required=True, help="the SITES.jsonl to write")
    commands["list"].add_argument("--sample", type=int, help="a pilot: this many of the sites")
    commands["list"].add_argument("--seed", type=int, help="the sample's draw (with --sample)")
    commands["build"].add_argument("--root", type=Path, required=True, help="the refreshed harvest")
    commands["build"].add_argument("--sites", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            result: Any = export(args.out, reader=psql_json_reader())
        else:
            inputs = read_inputs(
                args.out, review=args.review, referents=args.referent, fields_dir=args.fields_dir
            )
            if args.command == "list":
                if (args.sample is None) != (args.seed is None):
                    parser.error("--sample and --seed go together")
                sample = None if args.sample is None else (args.sample, args.seed)
                rows, result = list_sites(inputs, sample=sample)
                HO._write_jsonl(args.to, rows)
            else:
                result = build(
                    args.root,
                    args.out,
                    listed=POP.read_listed(args.sites),
                    inputs=inputs,
                    table=C.load_table(),
                    fields_dir=args.fields_dir,
                    facts={
                        "sites": POP._shown(args.sites),
                        "review": inputs.review_file or None,
                        "referents": [POP._shown(path) for path in args.referent],
                    },
                )["population"]
    except (
        OpenFieldsError, POP.PopulationError, R.RuleError, C.ClassifyError, H.HarvestError,
    ) as exc:  # fmt: skip
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
