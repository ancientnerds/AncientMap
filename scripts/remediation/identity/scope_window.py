"""D20: the sites the scope window may not cover - the population, with where each period came from.

The scope rule is the owner's label rule D58 (2026-10-24, `pipeline/normalizers/dates.py`): a site
is in scope when the date of its last period is not past its region's cutoff - 500 AD for the
medieval Old World (Europe and Byzantium), 1500 AD for every other region. The window is tested in
SQL by `mechanical.lane.outside_label_window` (`export.SHOWN_SQL` carries it as `outside_window`,
and `label_borderline_sql` as `label_borderline`), never re-typed here. The population:

* `outside_window`   - shown sites past the cutoff (127 on 2026-10-08 under the numeric rule E3:
                       110 undecided, 15 museums already `in_scope`, 2 pending);
* `label_borderline` - shown sites dated 500-1500 in the Levant, Egypt, Byzantine Africa, the
                       Caucasus or Greenland, where the label decides (a Byzantine, Crusader or
                       Norse subject is out);
* `pending`          - the five sites a scope review left `pending`, in the window or not;
* `hadrians_wall_path` - a footpath opened in 2003, never decided.

A site of Islamic or Byzantine Europe dated 500-1500 (Spain, Portugal, Malta, Sicily: al-Andalus,
the Emirate of Sicily) is asked like every other European site past 500 AD: orchestrator decision
X13 (2026-10-24, with owner decision D58; O15 builds it in before the first round) reads it as
medieval Europe, outside the label window. The export still carries `label_open_question`; this
module does not read it.

The footpath is pinned by its id prefix and its name. Once a wave has retired it the export shows no
row of that prefix, and the discovery is built without the group.

A museum among them (22: 15 already `in_scope`, 7 undecided) is flagged `museum_question`: scope
rule (d) asks whether its exhibits are ancient, a different question from the period's. A D50 site
(`mechanical.lane.D50_DISPUTED_SITES`, shown again as disputed by the un-retire) is never part of
the population: D50 decided its scope, and the lane's invariant refuses retiring it.

Each site carries its **period provenance** from the change journal: the last write of
`period_start`, `period_end` and `period_name` (stamp, family, confidence, old and new value, the
models the write's evidence names), and `origin`: the family of the last `period_start` write, or
`import` when the journal never touched it. A reversal is a journal row too: when the last write of
a column is a rollback (`journal_chain.is_rollback`) it is reported as that, `reverted: true`, and
its family is the reversal's (`fields-wd3-rollback`), so a reverted write is never named as the
column's origin and is not `recheck_d10`. A period written by the Phase-3 field lanes WD3/WD4
(`fields-wd3`, `fields-wd4`) is `recheck_d10`: those waves were partly answered by MiniMax with no
recorded release, and the owner's D10 re-checks them before any of them decides a retirement.

**A run on the site review's findings** (O31, D162): `--sites FILE` (one site id per line) makes the
population exactly those sites, each with the group `site_review` beside the ones it has anyway: a
record that may be no site, or lie outside the scope, is asked the D20 question and its adversarial
re-check like every other, and the reviewer's finding is not shown to the reader. It gets a run
directory of its own (`--run-dir`, also of `export.py` and `run.py`), whose export read the period
journal of the same sites (`export.py --sites`); without that the origin of a date would be unknown,
and the run is refused. D is `output/remediation/final-2026-12-21/<label>`: `result` writes what its
readers do not agree on to `D/scope-window/OWNER_LIST.jsonl`, which `owner_list_final.py` finds there.

    export.py --run-dir D --sites FILE && scope_window.py --run-dir D --sites FILE
    run.py --lane scope-window --run-dir D export --stage scope-window-web --handoff H   (and so on)

Output `SCOPE_WINDOW.jsonl`, sorted by name.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import journal_chain  # noqa: E402
from mechanical.lane import D50_DISPUTED_SITES  # noqa: E402

from identity import common, export  # noqa: E402

OUTPUT = "SCOPE_WINDOW.jsonl"
HADRIANS_WALL_PATH_NAME = "Hadrian's Wall Path"
ORIGIN_IMPORT = "import"
#: The group of a site the site review could not place in the scope.
SITE_REVIEW = "site_review"
#: The families whose period is re-checked first (D10).
RECHECK_FAMILIES = ("fields-wd3", "fields-wd4")


def stamp_family(run_stamp: str) -> str:
    """The lane a journal stamp belongs to, without its date prefix and its step number:
    `2026-09-26d_fields-wd1-s018` is `fields-wd1`, `phase3:batch-0288:chunk-0001` is `phase3`.
    A reversal keeps its write's family and the suffix: `fields-wd1-rollback`."""
    if journal_chain.is_rollback(run_stamp):
        write = run_stamp.removesuffix(journal_chain.ROLLBACK_SUFFIX)
        return stamp_family(write) + journal_chain.ROLLBACK_SUFFIX
    if run_stamp.startswith("phase3:"):
        return "phase3"
    return re.sub(r"^\d{4}-\d{2}-\d{2}[a-z]?_", "", re.sub(r"-s\d+$", "", run_stamp))


def date_used(row: Mapping[str, Any]) -> int | None:
    """The date the window tests: `period_end` unless it is missing or 0, else `period_start`."""
    return row["period_end"] if row["period_end"] else row["period_start"]


def groups_of(row: Mapping[str, Any]) -> list[str]:
    found: list[str] = []
    if row["outside_window"]:
        found.append("outside_window")
    if row["label_borderline"]:
        found.append("label_borderline")
    if row["scope_status"] == "pending":
        found.append("pending")
    if row["id"].startswith(export.HADRIANS_WALL_PATH_PREFIX):
        found.append("hadrians_wall_path")
    return found


def provenance(journal: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The last journalled write per period column of one site."""
    out: dict[str, dict[str, Any]] = {}
    for entry in journal:
        out[entry["column_name"]] = {
            "run_stamp": entry["run_stamp"],
            "family": stamp_family(entry["run_stamp"]),
            "confidence": entry["confidence"],
            "old": entry["old_value"],
            "new": entry["new_value"],
            "applied_at": entry["applied_at"],
            "models": entry["models"],
            "reverted": journal_chain.is_rollback(entry["run_stamp"]),
        }
    return out


def build(
    exported: export.Export, sites: Collection[str] | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The records and their counts: the standing population, or exactly `sites` (the site review's,
    all shown; a D50 site among them is left out and counted)."""
    if sites is not None:
        hidden = sorted(set(sites) - {r["id"] for r in exported.shown})
        if hidden:
            raise common.IdentityError(
                f"{len(hidden)} listed site(s) are not shown curated sites: {hidden[:3]}"
            )
    journal: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for entry in exported.period_journal:
        journal[entry["site_id"]].append(entry)
    hadrian = [r for r in exported.shown if r["id"].startswith(export.HADRIANS_WALL_PATH_PREFIX)]
    if len(hadrian) > 1 or any(r["name"] != HADRIANS_WALL_PATH_NAME for r in hadrian):
        raise common.IdentityError(
            f"{export.HADRIANS_WALL_PATH_PREFIX} is not the one site named "
            f"{HADRIANS_WALL_PATH_NAME!r} (shown, or retired and no longer exported): "
            f"{[r['name'] for r in hadrian]}"
        )

    records: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for row in exported.shown:
        found = groups_of(row)
        if sites is not None:
            found = [*found, SITE_REVIEW] if row["id"] in sites else []
            counts["d50_left_out"] += bool(found) and row["id"] in D50_DISPUTED_SITES
        if not found or row["id"] in D50_DISPUTED_SITES:
            continue
        written = provenance(journal.get(row["id"], []))
        start = written.get("period_start")
        origin = start["family"] if start else ORIGIN_IMPORT
        for group in found:
            counts["group_" + group] += 1
        counts["origin_" + origin] += 1
        counts["recheck_d10"] += origin in RECHECK_FAMILIES
        counts["museum_question"] += row["site_type"] == "Museum"
        counts["museum_undecided"] += row["site_type"] == "Museum" and row["scope_status"] is None
        records.append(
            {
                "id": row["id"],
                "name": row["name"],
                "country": row["country"],
                "site_type": row["site_type"],
                "lat": row["lat"],
                "lon": row["lon"],
                "groups": found,
                "museum_question": row["site_type"] == "Museum",
                "scope_status": row["scope_status"],
                "scope_reason": row["scope_reason"],
                "period_start": row["period_start"],
                "period_end": row["period_end"],
                "period_name": row["period_name"],
                "date_used": date_used(row),
                "origin": origin,
                "recheck_d10": origin in RECHECK_FAMILIES,
                "period_writes": written,
                "description_lane": row["description_lane"],
                "description": row["description"][:300],
                "source_url": row["source_url"],
                "images": row["images"],
            }
        )
    records.sort(key=lambda r: (r["name"].casefold(), r["id"]))
    counts["population"] = len(records)
    status = Counter(
        (r["scope_status"] or "undecided") for r in records if "outside_window" in r["groups"]
    )
    out: dict[str, Any] = dict(sorted(counts.items()))
    out["outside_window_by_status"] = dict(sorted(status.items()))
    out["shown"] = len(exported.shown)
    return records, out


def check_journal_read(run: Path, sites: Collection[str]) -> None:
    """Refused unless the run's export read the period journal of every listed site."""
    record = json.loads((run / common.COUNTS_FILE).read_text(encoding="utf-8"))["export"]
    unread = sorted(set(sites) - set(record.get(export.JOURNAL_SITES, [])))
    if unread:
        raise common.IdentityError(
            f"the export did not read the period journal of {len(unread)} listed site(s) "
            f"({unread[:3]}): run export.py with the same --run-dir and --sites first"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D20 scope window population.")
    parser.add_argument("--root", type=Path, default=None, help="main checkout (default: found)")
    parser.add_argument("--run-dir", type=Path, default=None, help="the discovery's directory")
    parser.add_argument(
        "--sites", type=Path, default=None, help="ask exactly these sites (one id per line)"
    )
    args = parser.parse_args(argv)
    if args.sites is not None and args.run_dir is None:
        parser.error(
            "--sites needs --run-dir: a run on the site review's findings never replaces the "
            "standing discovery"
        )
    run = args.run_dir or common.run_dir(args.root)
    exported = export.load_export(run / common.EXPORT_FILE)
    sites = None if args.sites is None else common.read_site_ids(args.sites)
    if sites is not None:
        check_journal_read(run, sites)
    records, counts = build(exported, sites)
    common.write_jsonl(run / OUTPUT, records)
    common.record_counts(run, "scope_window", counts)
    print(counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
