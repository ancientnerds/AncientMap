"""Owner decision D170 (2026-12-25): the values the owner approved from the owner list, written.

## The decision

After the campaign of 2026-12-21 the owner list (`output/remediation/OWNER_LIST_2026-12-21.md`, built
from `final-2026-12-21/drivers/owner_list/DECIDE.md`) held values a lane had no right to write: a point
read from a map or a table, a start its source gives only as an epoch or "about", a name without an
English page, a country, an entry that is no single site. D170: "ich will dass du all deine
empfehlungen umsetzt und finalisierst". A second reader (a model) held every value against pages again
before the write. Where the reader's page gives a better value than the row of the list, that value is
written and `by` says so: the journal's rule is `d170-second-reader`, not `d170-owner-value`. (Waves
2026-12-25a to c were written before `by` existed: all their rows carry `d170-owner-value`, and the
evidence of a corrected one says `verdict write_better`.)

## What it takes

`plan --wave W --values FILE` reads a JSON line per site:

    {"site_id": "<uuid>", "name": "<the name the owner saw>", "by": "owner" | "second reader",
     "set": {"name": ..., "country": ..., "lat": ..., "lon": ..., "period_start": <year or null>,
             "site_type": ..., "scope_status": ..., "scope_reason": ...},        # what changes, no more
     "stored": {<the same keys>: <what the page held when the values were read>},
     "evidence": [{"source": ..., "url": ..., "quote": ...}, ...],               # the row of the list, the reader
     "accept": {"country": "<why>", "start": "<why>"}}                           # only where a check below is overruled

A point is `lat` and `lon` together; `geom`, `period_name` and the match key follow from what is set.

## How a site is decided (`classify`, the first failure refuses the whole site)

1. curated, still named as the owner saw it, not retired - unless the row itself says what happens to a
   retired one (`scope_status` in `stored`);
2. every stored value is the one the file was built on (`moved`), and its journal ends there;
3. a new point lies in the country the site ends with (`bcases.classify.country_after_move`: in its
   polygon, or in the sea within 2.5 km of it) - `accept.country` names why where the boundary file
   cannot know;
4. the start the site ends with stays in the time window at the point and country it ends with
   (`fields.dating.scope_problem`), or `accept.start` says why;
5. a retirement as a duplicate names a shown curated site the file does not retire too; no D50 site is
   retired; only a staged D57 insert that holds a description is shown again;
6. a new name's key is carried by no other shown curated site, nor given to another site of the file.

## The write

`owner-values-<wave>` (`identity_lanes.owner_values_lane`): guard 3 holds every old value, guard 4 the
country, type and band vocabularies, guard 5 the record's own key and the description the plan read;
inside the transaction `geom` is the point, `period_name` the band of the start, the key the name's.
What only the plan checks (name, scope, country, survivors) can move until the apply: plan and apply
follow each other. The premise also guards the reversal, so ROLLBACK.sql refuses once a planned site got
a new description: undo that text first.

    M=scripts/remediation/mechanical
    $M/owner_values.py plan   --wave W --values FILE         (read-only; PLAN.jsonl, ROLLBACK.sql)
    $M/apply.py --lane owner-values-W --emit | --rehearse | --probe-guards | --apply | --verify | --rehearse-rollback
    $M/owner_values.py verify --wave W                       (read-only; 0 deviations)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from fields.dating import scope_problem  # noqa: E402
from fields.plan import _point_text, ewkt  # noqa: E402
from identity import plan_files as PF  # noqa: E402
from identity import verify  # noqa: E402
from l5.plan import keys_sql  # noqa: E402

from mechanical import plan as P  # noqa: E402
from mechanical.apply import lane_dir  # noqa: E402
from mechanical.identity_lanes import IN_SCOPE, owner_values_lane  # noqa: E402
from mechanical.lane import D50_DISPUTED_SITES, Lane, sql_literal  # noqa: E402
from pipeline.utils.public_sites import RETIRED, duplicate_survivor_id, not_retired  # noqa: E402
from pipeline.utils.text import UNDATED, categorize_period  # noqa: E402

DECISION = "D170"
#: What a row may set, and the columns whose journal must end at the stored value.
SETTABLE = (
    "name", "country", "lat", "lon", "period_start", "site_type", "scope_status", "scope_reason",
)  # fmt: skip
ACCEPTABLE = frozenset({"country", "start"})
#: Whose value it is -> the journal's rule.
RULES = {"owner": "d170-owner-value", "second reader": "d170-second-reader"}
#: The reason of a D57 insert that waits hidden: the only retired rows this lane shows again.
STAGED = "D57 staged: "
Reader = Callable[[str], list[dict[str, Any]]]
#: `(country, lat, lon) -> why the point does not lie there`, None where it does.
Outside = Callable[[str, float, float], str | None]


def boundary_check() -> Outside:
    """The project's boundary file, loaded once."""
    from bcases.classify import CC, country_after_move  # noqa: PLC0415 - loads the boundary tools

    atlas = CC.load_countries()

    def outside(country: str, lat: float, lon: float) -> str | None:
        found = country_after_move(country, lat, lon, atlas)
        return None if found["agrees"] else f"the point lies in {found['polygon'] or 'no polygon'}"

    return outside


def text_of(column: str, value: Any) -> str | None:
    """The cell's text as Postgres prints it: the form the journal and guard 3 compare."""
    if value is None:
        return None
    if column in ("lat", "lon"):
        return _point_text(value).removesuffix(".0")  # Postgres prints a whole degree as `51`
    return str(value)


def check_rows(rows: Sequence[Mapping[str, Any]]) -> None:
    """The file's own shape: every mistake in it stops the plan before a read."""
    seen: set[str] = set()
    for row in rows:
        sid = row["site_id"]
        if sid in seen:
            raise P.PlanError(f"{sid} stands twice in the values")
        seen.add(sid)
        new, stored = row["set"], row["stored"]
        unknown = set(new) - set(SETTABLE)
        if not new or unknown or set(new) != set(stored):
            raise P.PlanError(f"{sid}: `set` and `stored` name the same known columns, not {new}")
        if ("lat" in new) != ("lon" in new):
            raise P.PlanError(f"{sid}: a point is lat and lon together")
        if ("scope_status" in new) != ("scope_reason" in new):
            raise P.PlanError(f"{sid}: a scope decision is a status and its reason together")
        accept = row.get("accept", {})
        if set(accept) - ACCEPTABLE or not all(str(why or "").strip() for why in accept.values()):
            raise P.PlanError(f"{sid}: `accept` overrules only {sorted(ACCEPTABLE)}, with a reason")
        if row.get("by") not in RULES:
            raise P.PlanError(f"{sid}: `by` says whose value it is: {sorted(RULES)}")
        if len(row["evidence"]) < 2 or not all(
            str(e.get("quote") or "").strip() and e.get("source") for e in row["evidence"]
        ):
            raise P.PlanError(f"{sid}: a value needs the owner's row and the second reader's quote")


def live_sql(site_ids: Sequence[str], lane: Lane) -> str:
    return (
        "SELECT u.id::text AS site_id, u.name, u.name_normalized, u.source_id, u.country, "
        "u.lat::text AS lat, u.lon::text AS lon, u.geom::text AS geom, "
        "(u.geom IS NOT DISTINCT FROM ST_SetSRID(ST_MakePoint(u.lon, u.lat), 4326)) AS geom_is_point, "
        "u.period_start::text AS period_start, u.period_end, u.period_name, u.site_type, "
        "coalesce(btrim(u.description), '') <> '' AS has_text, "
        f"u.scope_status, u.scope_reason, {lane.premise_sql} AS premise "
        f"FROM unified_sites u WHERE u.id::text IN ({P.sql_ids(site_ids)}) ORDER BY u.id"
    )


def journal_sql(site_ids: Sequence[str]) -> str:
    columns = ", ".join(sql_literal(c) for c in SETTABLE)
    return (
        "SELECT id, row_pk, column_name, run_stamp, coalesce(test_id, '') AS test_id, old_value, "
        "new_value FROM remediation_change_log WHERE table_name = 'unified_sites' "
        f"AND column_name IN ({columns}) AND row_pk IN ({P.sql_ids(site_ids)}) ORDER BY id"
    )


def holders_sql(names: Sequence[str]) -> str:
    """The shown curated sites that carry the key of a new name already."""
    return (
        f"SELECT v.name, u.id::text AS site_id FROM ({keys_sql(names)}) v JOIN unified_sites u "
        f"ON u.name_normalized = v.key WHERE u.source_id = 'ancient_nerds' AND {not_retired('u')}"
    )


def shown_sql(site_ids: Sequence[str]) -> str:
    return (
        f"SELECT u.id::text AS site_id FROM unified_sites u WHERE u.id::text IN ({P.sql_ids(site_ids)}) "
        f"AND u.source_id = 'ancient_nerds' AND {not_retired('u')}"
    )


def classify(
    row: Mapping[str, Any],
    now: Mapping[str, Any] | None,
    journals: Mapping[str, Sequence[P.JournalLink]],
    *,
    keys: Mapping[str, str],
    holders: Mapping[str, Sequence[str]],
    shown: frozenset[str],
    outside: Outside,
) -> tuple[str, str] | dict[str, str | None]:
    """The cells of one site, or `(reason, note)` of its refusal: whole or not at all. Pure."""
    sid, new, stored, accept = row["site_id"], row["set"], row["stored"], row.get("accept", {})
    if now is None:
        return "gone", "the site is not in unified_sites"
    if now["source_id"] != P.CURATED_SOURCE:
        return "not-curated", f"a {now['source_id']} row"
    if now["name"] != row["name"]:
        return "renamed", f"the owner saw {row['name']!r}, production holds {now['name']!r}"
    if now["scope_status"] == RETIRED and stored.get("scope_status") != RETIRED:
        return "retired", f"retired: {now['scope_reason']!r}"
    for column in new:
        old = text_of(column, stored[column])
        if now[column] != old:
            return "moved", f"{column}: the owner saw {old!r}, production holds {now[column]!r}"
        broken = P.journal_break(journals.get(column, ()), now[column])
        if broken is not None:
            return broken[0], f"{column}: {broken[1]}"
    cells: dict[str, str | None] = {c: text_of(c, v) for c, v in new.items()}
    if "name" in new:
        others = [h for h in holders.get(new["name"], ()) if h != sid]
        if others:
            return "name-taken", f"{new['name']!r} is the name of {others}"
        cells["name_normalized"] = keys[new["name"]]
    country = new.get("country", now["country"])
    point = (float(new.get("lat", now["lat"])), float(new.get("lon", now["lon"])))
    if "lat" in new:
        if not now["geom_is_point"]:
            return "geom-not-point", "the live geom is not the live point"
        cells["geom"] = ewkt(*point)
    if ("lat" in new or "country" in new) and "country" not in accept:
        problem = outside(country, *point)
        if problem is not None:
            return "country-changes", f"{country!r}: {problem}"
    if "period_start" in new:
        start = new["period_start"]
        if now["period_end"] is not None:
            return "period-end-stored", f"the row holds period_end {now['period_end']}"
        cells["period_name"] = UNDATED if start is None else categorize_period(start)
    start = new.get("period_start", now["period_start"])
    if {"period_start", "lat", "country"} & set(new) and start is not None:
        site = {"lat": point[0], "lon": point[1], "country": country}
        problem = scope_problem(site, int(start))
        if problem is not None and "start" not in accept:
            return "d58-window", problem
    if new.get("scope_status") == IN_SCOPE:
        if sid in D50_DISPUTED_SITES or not str(now["scope_reason"] or "").startswith(STAGED):
            return (
                "not-staged",
                f"only a staged D57 insert is shown here, not {now['scope_reason']!r}",
            )
        if not now["has_text"]:
            return "no-text", "a staged insert is shown once it holds a description"
    if new.get("scope_status") == RETIRED:
        if sid in D50_DISPUTED_SITES:
            return "d50-disputed", "D50 shows it as a disputed site"
        survivor = duplicate_survivor_id(new["scope_reason"])
        if new["scope_reason"].startswith("duplicate_of:") and (
            survivor is None or survivor == sid or survivor not in shown
        ):
            return "no-survivor", f"{new['scope_reason']!r} names no other shown curated site"
    unchanged = {c for c in cells if c != "geom" and cells[c] == now[c]}
    cells = {c: v for c, v in cells.items() if c not in unchanged}
    return cells or ("already-written", "the row holds every value")


def build(
    rows: Sequence[Mapping[str, Any]],
    live: Mapping[str, Mapping[str, Any]],
    journals: Mapping[str, Mapping[str, Sequence[P.JournalLink]]],
    lane: Lane,
    **known: Any,
) -> tuple[list[P.Verdict], list[dict[str, Any]]]:
    """Every site's cells, and the refused sites with their reason. Pure."""
    changes: list[P.Verdict] = []
    skipped: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: r["site_id"]):
        sid = row["site_id"]
        now = live.get(sid)
        cells = classify(row, now, journals.get(sid, {}), **known)
        if isinstance(cells, tuple):
            reason, note = cells
            skipped.append({"site_id": sid, "name": row["name"], "reason": reason, "note": note})
            continue
        assert now is not None  # `classify` refused it
        for column in (c.name for c in lane.cells if c.name in cells):
            changes.append(
                P.Verdict(
                    site_id=sid,
                    site_name=row["name"],
                    ok=True,
                    old_value=now[column],
                    new_value=cells[column],
                    rule=RULES[row["by"]],
                    reason="",
                    note=f"{column} {now[column]!r} -> {cells[column]!r}"
                    + "".join(f"; {k} accepted: {v}" for k, v in row.get("accept", {}).items()),
                    phase3=False,
                    finding_test_id=lane.test_id,
                    evidence=tuple(row["evidence"]),
                    premise=str(now["premise"]),
                    column=column,
                )
            )
    return changes, skipped


def plan(
    wave: str, values: Path, *, read: Reader | None = None, outside: Outside | None = None
) -> dict[str, Any]:
    lane = owner_values_lane(wave)
    rows = [json.loads(line) for line in values.read_text(encoding="utf-8").splitlines() if line]
    check_rows(rows)
    reader = read or P.psql_json_reader(read_only=True)
    ids = [r["site_id"] for r in rows]
    stamps = ", ".join(sql_literal(s) for s in (lane.run_stamp, lane.rollback_run_stamp))
    if reader(f"SELECT 1 AS n FROM remediation_change_log WHERE run_stamp IN ({stamps}) LIMIT 1"):
        raise P.PlanError(f"{lane.name} has written: plan what is left under the next label")
    live = {str(r["site_id"]): r for r in reader(live_sql(ids, lane))}
    journals: dict[str, dict[str, list[P.JournalLink]]] = {}
    for r in reader(journal_sql(ids)):
        journals.setdefault(str(r["row_pk"]), {}).setdefault(str(r["column_name"]), []).append(
            P.JournalLink(
                int(r["id"]), str(r["run_stamp"]), str(r["test_id"]), r["old_value"], r["new_value"]
            )
        )
    names = [r["set"]["name"] for r in rows if "name" in r["set"]]
    holders: dict[str, list[str]] = {}
    for r in reader(holders_sql(names)) if names else ():
        holders.setdefault(str(r["name"]), []).append(str(r["site_id"]))
    keys = {str(r["name"]): str(r["key"]) for r in reader(keys_sql(names))} if names else {}
    given = [(r["site_id"], r["set"]["name"]) for r in rows if "name" in r["set"]]
    for sid, name in given:
        holders.setdefault(name, []).extend(
            s for s, other in given if s != sid and keys[other] == keys[name]
        )
    retiring = {r["site_id"] for r in rows if r["set"].get("scope_status") == RETIRED}
    survivors = [s for r in rows if (s := duplicate_survivor_id(r["set"].get("scope_reason")))]
    changes, skipped = build(
        rows,
        live,
        journals,
        lane,
        keys=keys,
        holders=holders,
        shown=frozenset(str(r["site_id"]) for r in reader(shown_sql(survivors))) - retiring
        if survivors
        else frozenset(),
        outside=outside or boundary_check(),
    )
    counters = {
        "sites": len({c.site_id for c in changes}),
        "cells": len(changes),
        "skipped": len(skipped),
    }
    mech = P.Plan(
        tuple(changes), (), built_at=datetime.now(UTC).isoformat(), counters=counters, lane=lane
    )
    lines = [
        *PF.header_lines(
            mech, f"{DECISION} owner values", "scripts/remediation/mechanical/owner_values.py"
        ),
        *[f"* **{c.site_name}** (`{c.site_id}`): {c.note}" for c in changes],
        *PF.skipped_lines(skipped),
        "",
    ]
    out = lane_dir(lane)
    PF.write_cell_plan(mech, skipped, out, "\n".join(lines))
    return {**counters, "lane": lane.name, "dir": str(out), "refused": skipped}


def verify_wave(wave: str, *, read: Reader | None = None) -> dict[str, Any]:
    """The planned cells against production now (read-only)."""
    cells = verify.planned_cells(lane_dir(owner_values_lane(wave)) / "PLAN.jsonl")
    # `geom` prints as hex, the plan holds EWKT: the lane's invariant has held it to the point
    cells = [c for c in cells if c["column"] != "geom"]
    reader = read or P.psql_json_reader(read_only=True)
    columns = sorted({c["column"] for c in cells})
    rows = reader(verify.live_cells_sql([c["site_id"] for c in cells], columns))
    deviations = verify.cell_deviations(cells, {str(r["site_id"]): r for r in rows})
    return verify.wave_report(deviations, len(cells))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("plan", "verify"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--wave", required=True, help="the wave's date label (2026-12-25a)")
        if name == "plan":
            cmd.add_argument("--values", type=Path, required=True, help="the approved values")
    args = ap.parse_args(argv)
    try:
        report = plan(args.wave, args.values) if args.command == "plan" else verify_wave(args.wave)
    except P.PlanError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(verify.dump(report))
    return 0 if args.command == "plan" or report["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
