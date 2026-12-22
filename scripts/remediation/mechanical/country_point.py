"""Flevum and Narona: the confirmed point, and for Flevum the country - a `country-point-<wave>` lane.

The wd5 run found a sourced point for both sites, its adversarial check confirmed each, and
`fields/plan.py` refused both as `country-changes` (a country is the country lanes' question):

* **Flevum** (`edfde098`) is the early Roman fort at Velsen in the Netherlands. The row holds a point
  in East Frisia (Ptolemy's Phleum) and the country Germany, so country, lat, lon and geom move
  together, in one transaction.
* **Narona** (`4f616866`) lies at Vid near Metkovic, Croatia. The country is right and stays; the
  boundary file's generalised line draws Vid 2.2 km inside Bosnia and Herzegovina. That is the
  pinned exception (`identity_lanes.PinnedPoint.outside_km`), and it covers this one point only.

Both are pinned in `identity_lanes.COUNTRY_POINT_SITES`. A pin is no evidence: the plan reads the
evidence where it lies and refuses the site when it does not carry the pin (`evidence_for`):

1. `fields/wd5/DECISIONS.jsonl` holds a coordinates `replace` of the stored point by the pinned
   point, with a quote found on its page, and the adversarial verdict `confirm`;
2. the harvested Wikidata item (`fields/wd5/harvest/entities/<QID>.json`) names the pinned country
   (P17, not deprecated);
3. the point lies in the country's polygon, or outside it by no more than the pinned exception.

The live row then has to be the row the evidence is about (`classify`): curated, still named so,
shown, holding the country and the point the pin names, its geom that point, and its country, lat and
lon journals ending at those values.

`--write --wave <label>` reads production (read-only, one snapshot) and writes `READ.jsonl`,
`PLAN.jsonl`, `SKIPPED.jsonl`, `PLAN.md` and `ROLLBACK.sql` into
`output/remediation/mechanical_country_point/<label>/` for `apply.py --lane country-point-<label>`.
Nothing is written to production here. `card_stats.civilization` follows with the next card_stats
wave. Run it from the main checkout: the wd5 run is gitignored data there.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[3]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from fields.plan import _point_text, ewkt  # noqa: E402
from identity import plan_files as PF  # noqa: E402
from identity.common import main_checkout  # noqa: E402

from mechanical import plan as P  # noqa: E402
from mechanical.country_d84 import read_production  # noqa: E402
from mechanical.identity_lanes import (  # noqa: E402
    COUNTRY_POINT_LANE,
    COUNTRY_POINT_ROOT,
    COUNTRY_POINT_SITES,
    PinnedPoint,
    country_point_lane,
)
from mechanical.lane import Lane, sql_literal  # noqa: E402
from pipeline.utils.public_sites import RETIRED  # noqa: E402

DEFAULT_OUT = REPO / "output" / "remediation" / COUNTRY_POINT_ROOT
WD5 = Path("output") / "remediation" / "fields" / "wd5"
RULE = "confirmed-point"
#: `(country, lat, lon) -> km outside the country's polygons`, 0 inside.
Outside = Callable[[str, float, float], float]


def boundary_distance() -> Outside:
    """The distance to a country's polygons in the project's boundary file, loaded once."""
    from bcases.classify import CC, km_to_country  # noqa: PLC0415 - loads the boundary tools

    names, geoms, _tree = CC.load_countries()

    def outside(country: str, lat: float, lon: float) -> float:
        own = [g for n, g in zip(names, geoms, strict=True) if CC.canonical(n) == CC.fold(country)]
        if not own:
            raise P.PlanError(f"the boundary file knows no country {country!r}")
        return km_to_country(lat, lon, own)

    return outside


# ------------------------------------------------------------------------------ the evidence
def evidence_for(
    site_id: str,
    pin: PinnedPoint,
    decisions: Sequence[Mapping[str, Any]],
    entity: Mapping[str, Any],
    outside: Outside,
) -> tuple[dict[str, Any], ...]:
    """What carries the pin, or `PlanError` naming the part that does not."""

    def refuse(why: str) -> P.PlanError:
        return P.PlanError(f"{pin.name} ({site_id}): {why}")

    mine = [d for d in decisions if d["site_id"] == site_id and d["field"] == "coordinates"]
    if len(mine) != 1:
        raise refuse(f"the wd5 run holds {len(mine)} coordinates decision(s), not one")
    (decision,) = mine
    if decision["decision"] != "replace" or decision["adversarial"]["verdict"] != "confirm":
        raise refuse(
            f"the decision is {decision['decision']!r} with the adversarial verdict "
            f"{decision['adversarial']['verdict']!r}, not a confirmed replacement"
        )
    for what, text, point in (
        ("replaces", decision["stored"], pin.point_from),
        ("finds", decision["value"], pin.point),
    ):
        if tuple(float(x) for x in str(text).split(",")) != point:
            raise refuse(f"the decision {what} {text}, the pin says {point}")
    quotes = [q for q in decision["quotes"] if q["outcome"] == "found"]
    if not quotes:
        raise refuse("no quote of the decision was found on its page")
    countries = {
        claim["mainsnak"]["datavalue"]["value"]["id"]
        for claim in entity["claims"].get("P17", ())
        if claim["rank"] != "deprecated" and claim["mainsnak"]["snaktype"] == "value"
    }
    if entity["id"] != pin.qid or pin.country_qid not in countries:
        raise refuse(
            f"the item {entity['id']} names {sorted(countries)}, not {pin.country_qid} "
            f"({pin.country})"
        )
    km = outside(pin.country, *pin.point)
    if km > (pin.outside_km or 0):
        raise refuse(f"the point lies {km:.2f} km outside {pin.country} in the boundary file")
    evidence: list[dict[str, Any]] = [
        {
            "source": f"wd5 point ({decision['answered_by']})",
            "model": decision["model"],
            "url": q["source"],
            "quote": q["quote"],
            "outcome": q["outcome"],  # what `field_prov` reads for the point's marker
        }
        for q in quotes
    ]
    evidence += [
        {
            "source": f"wd5 adversarial check ({decision['adversarial']['answered_by']}): confirm",
            "url": (WD5 / "DECISIONS.jsonl").as_posix(),
            "quote": decision["adversarial"]["reason"],
        },
        {
            "source": f"Wikidata P17 of {pin.qid}",
            "url": f"https://www.wikidata.org/wiki/{pin.qid}#P17",
            "quote": f"{pin.country_qid} ({pin.country})",
        },
        {
            "source": "boundary file",
            "url": "data/boundaries/countries.geojson",
            "quote": f"inside {pin.country}"
            if km == 0
            else f"{km:.2f} km outside {pin.country}: pinned exception up to {pin.outside_km} km, "
            "the generalised border, not the site, is off",
        },
    ]
    return tuple(evidence)


# ------------------------------------------------------------------------------ the read
def read_parts(lane: Lane) -> tuple[tuple[str, str], ...]:
    """One read-only snapshot: the pinned rows, the journals of their written columns, and the
    journal rows this wave's stamps hold."""
    ids = P.sql_ids(COUNTRY_POINT_SITES)
    site = (
        "SELECT u.id::text AS id, u.name, u.country, u.source_id, u.scope_status, "
        "u.lat::text AS lat, u.lon::text AS lon, u.geom::text AS geom, "
        "(u.geom IS NOT DISTINCT FROM ST_SetSRID(ST_MakePoint(u.lon, u.lat), 4326)) "
        f"AS geom_is_point, {lane.premise_sql} AS premise "
        f"FROM unified_sites u WHERE u.id::text IN ({ids}) ORDER BY u.id"
    )
    journal = (
        "SELECT id, row_pk, column_name, run_stamp, coalesce(test_id, '') AS test_id, old_value, "
        "new_value FROM remediation_change_log WHERE table_name = 'unified_sites' "
        f"AND column_name IN ('country', 'lat', 'lon') AND row_pk IN ({ids}) ORDER BY id"
    )
    stamps = (
        "SELECT run_stamp, count(*) AS n FROM remediation_change_log WHERE run_stamp IN ("
        + ", ".join(sql_literal(stamp) for stamp in (lane.run_stamp, lane.rollback_run_stamp))
        + ") GROUP BY run_stamp ORDER BY run_stamp"
    )
    return (("site", site), ("journal", journal), ("stamp", stamps))


# ------------------------------------------------------------------------------ the decision
def classify(
    site_id: str,
    pin: PinnedPoint,
    row: Mapping[str, Any],
    journals: Mapping[str, Sequence[P.JournalLink]],
    evidence: tuple[dict[str, Any], ...],
) -> list[P.Verdict]:
    """The site's cells - or one refusal: country and point are written whole or not at all."""

    def verdict(column: str, old: Any, new: Any, *, reason: str = "", note: str) -> P.Verdict:
        return P.Verdict(
            site_id=site_id,
            site_name=str(row["name"]),
            ok=not reason,
            old_value=old,
            new_value=new,
            rule="" if reason else RULE,
            reason=reason,
            note=note,
            phase3=False,
            finding_test_id="T02",
            evidence=() if reason else evidence,
            premise=None if reason else str(row["premise"]),
            column=column,
        )

    def refuse(reason: str, note: str) -> list[P.Verdict]:
        return [verdict("country", row["country"], pin.country, reason=reason, note=note)]

    if row["source_id"] != P.CURATED_SOURCE:
        return refuse("row-not-in-curated-source", f"source_id={row['source_id']!r}")
    if row["name"] != pin.name:
        return refuse("name-moved", f"the row is named {row['name']!r}, the pin is {pin.name!r}")
    if row["scope_status"] == RETIRED:
        return refuse("row-retired", "the site is not shown")
    live = (float(row["lat"]), float(row["lon"]))
    if (row["country"], live) == (pin.country, pin.point):
        return refuse("already-written", "the row holds the pinned country and point")
    if (row["country"], live) != (pin.country_from, pin.point_from):
        return refuse(
            "stored-value-moved",
            f"the row holds {row['country']!r} at {live}, the evidence is about "
            f"{pin.country_from!r} at {pin.point_from}",
        )
    if not row["geom_is_point"]:
        return refuse("geom-not-point", "the live geom is not the live point")
    for column in ("country", "lat", "lon"):
        broken = P.journal_break(journals.get(column, ()), row[column])
        if broken is not None:
            return refuse(broken[0], f"{column}: {broken[1]}")
    lat, lon = pin.point
    note = f"{pin.country_from} {live} -> {pin.country} {pin.point}"
    new = {
        "country": pin.country,
        "lat": _point_text(lat),
        "lon": _point_text(lon),
        "geom": ewkt(lat, lon),
    }
    return [
        verdict(column, row[column], value, note=note)
        for column, value in new.items()
        if row[column] != value
    ]


def build_plan(
    text: str,
    *,
    evidence: Mapping[str, tuple[dict[str, Any], ...]],
    built_at: str,
    lane: Lane,
) -> P.Plan:
    """The plan of one read for one wave's lane. Pure: no network, no database, no clock."""
    rows, _read_at = P.parse_tagged_export(text, (kind for kind, _sql in read_parts(lane)))
    written = {str(r["run_stamp"]): int(r["n"]) for r in rows["stamp"] if int(r["n"])}
    if written:
        raise P.PlanError(
            f"{written} journal row(s) exist for {lane.name}: a wave that has written is never "
            "re-planned - a write that was undone is planned again under the next wave label"
        )
    sites = {str(r["id"]): r for r in rows["site"]}
    journals: dict[str, dict[str, list[P.JournalLink]]] = {}
    for r in rows["journal"]:
        journals.setdefault(str(r["row_pk"]), {}).setdefault(str(r["column_name"]), []).append(
            P.JournalLink(
                int(r["id"]), str(r["run_stamp"]), str(r["test_id"]), r["old_value"], r["new_value"]
            )
        )
    verdicts: list[P.Verdict] = []
    for site_id, pin in COUNTRY_POINT_SITES.items():
        if site_id not in sites:
            raise P.PlanError(f"{pin.name} ({site_id}) is not in unified_sites")
        verdicts += classify(
            site_id, pin, sites[site_id], journals.get(site_id, {}), evidence[site_id]
        )
    changes = tuple(v for v in verdicts if v.ok)
    skipped = tuple(v for v in verdicts if not v.ok)
    counters = {
        "sites": len({v.site_id for v in changes}),
        "changes": len(changes),
        "skipped": len(skipped),
        **{f"skip:{k}": n for k, n in sorted(Counter(s.reason for s in skipped).items())},
    }
    return P.Plan(changes=changes, skipped=skipped, built_at=built_at, counters=counters, lane=lane)


# ------------------------------------------------------------------------------ the output
def markdown(plan: P.Plan) -> str:
    lines = PF.header_lines(
        plan, "Confirmed country and point", "scripts/remediation/mechanical/country_point.py"
    )
    lines += ["| site | column | stored | written |", "|---|---|---|---|"]
    lines += [
        f"| {c.site_name} (`{c.site_id}`) | {c.column} | `{c.old_value}` | `{c.new_value}` |"
        for c in plan.changes
    ]
    for site_id in dict.fromkeys(c.site_id for c in plan.changes):
        change = next(c for c in plan.changes if c.site_id == site_id)
        lines += ["", f"## {change.site_name}", ""]
        lines += [f"* {e['source']} ({e['url']}): {e['quote']}" for e in change.evidence]
    if plan.skipped:
        lines += ["", "## Refused", ""]
        lines += [f"* {v.site_name}: `{v.reason}` - {v.note}" for v in plan.skipped]
    steps = "check-primitive verify emit rehearse probe-guards apply verify rehearse-rollback"
    lines += ["", "## Run it", "", "```bash", "PY=./.venv/Scripts/python.exe"]
    lines += [
        f"$PY scripts/remediation/mechanical/apply.py --lane {plan.lane.name} --{step}"
        for step in steps.split()
    ]
    return "\n".join([*lines, "```", ""])


def write(
    out: Path,
    wave: str,
    *,
    wd5: Path,
    read: Callable[[str], str],
    outside: Outside,
    built_at: str,
) -> dict[str, Any]:
    """Prove the pins from the wd5 run, read production (read-only) and write the wave's files."""
    lane = country_point_lane(wave)
    out = out / wave
    if (out / "PLAN.jsonl").exists():
        raise P.PlanError(f"{out} holds a plan already - a delivered plan is never replaced")
    decisions = [
        json.loads(line)
        for line in (wd5 / "DECISIONS.jsonl").read_text(encoding="utf-8").split("\n")
        if line
    ]
    evidence = {}
    for site_id, pin in COUNTRY_POINT_SITES.items():
        entity = json.loads(
            (wd5 / "harvest" / "entities" / f"{pin.qid}.json").read_text(encoding="utf-8")
        )
        evidence[site_id] = evidence_for(site_id, pin, decisions, entity, outside)
    text = read(P.tagged_export_script(read_parts(lane)))
    plan = build_plan(text, evidence=evidence, built_at=built_at, lane=lane)
    if not plan.changes:
        raise P.PlanError(
            "the read leaves nothing to write - "
            + "; ".join(f"{v.site_name}: {v.reason} ({v.note})" for v in plan.skipped)
        )
    out.mkdir(parents=True, exist_ok=True)
    (out / "READ.jsonl").write_text(text, encoding="utf-8", newline="\n")
    skipped = [
        {"site_id": v.site_id, "name": v.site_name, "reason": v.reason, "note": v.note}
        for v in plan.skipped
    ]
    PF.write_cell_plan(plan, skipped, out, markdown(plan))
    return dict(plan.counters) | {"lane": lane.name, "dir": str(out)}


def _wave(label: str) -> str:
    if COUNTRY_POINT_LANE.match(f"country-point-{label}") is None:
        raise argparse.ArgumentTypeError(f"{label!r} is not a wave label like 2026-12-21")
    return label


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--wd5", type=Path, help="the wd5 run (default: the main checkout's)")
    ap.add_argument("--write", action="store_true", help="write the wave's plan (reads production)")
    ap.add_argument("--wave", type=_wave, help="the wave's date label (2026-12-21, 2026-12-21b)")
    args = ap.parse_args(argv)
    if not args.write:
        ap.print_help()
        return 0
    if args.wave is None:
        ap.error("--write needs --wave <label>")
    try:
        result = write(
            args.out,
            args.wave,
            wd5=args.wd5 or main_checkout() / WD5,
            read=read_production,
            outside=boundary_distance(),
            built_at=P._now(),
        )
    except P.PlanError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
