"""Take the other names of a wrong Wikidata item off the sites that no longer carry it.

`pipeline.wikidata_name_backfill` filled `unified_site_names` from each site's item on 2026-10-04.
Where a later lane gave a site another item (or none), the names of the old one stayed: Makry Gialos
lists "Archäologische Stätte", "Situs arkeologi" and ten more, the labels of the class it was once
linked to (spot check 1, 2026-12-23). The site page prints them and the search finds the site by them.

    stale_names.py plan   --run R             read names, items and the journal; ask Wikidata; one plan
                                              per 100 sites: R-1/PLAN.json, R-2/PLAN.json, ...
    stale_names.py plan   --run R --listed F  the names of `other_names.py import` instead (two looks call them foreign)
    stale_names.py rehearse|apply|verify|rehearse-rollback --run R

A row leaves only when all of this holds: the backfill wrote it (`wikidata_alias`, `wikipedia_title`),
an item the site **once** had asserts it, the item it has **now** does not, and it is not the site's
own name. Every row asked of Wikidata must be answered: a missing answer stops the plan.
The apply is one transaction: each row is compared with the plan in full, journalled column by column
(old value -> NULL) and removed; the plan keeps the whole rows, so the reversal puts them back.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(REPO), str(REPO / "scripts" / "remediation")]

import prod_write as PW  # noqa: E402

from pipeline import wikidata_name_backfill as B  # noqa: E402

COLUMNS = ("site_id", "name", "name_normalized", "language_code", "name_type")
SITES_PER_STEP = 100
BACKFILLED = (B.NAME_TYPE_WIKIDATA, B.NAME_TYPE_ARTICLE)

ROWS_SQL = """
SELECT json_build_object('id', n.id, 'site_id', n.site_id, 'name', n.name, 'name_normalized', n.name_normalized,
       'language_code', n.language_code, 'name_type', n.name_type, 'site', u.name, 'site_key', u.name_normalized)
  FROM unified_site_names n JOIN unified_sites u ON u.id = n.site_id
 WHERE u.source_id = 'ancient_nerds' AND n.name_type IN ('wikidata_alias', 'wikipedia_title')
   AND n.site_id::text IN (SELECT split_part(row_pk, '/', 1) FROM remediation_change_log
        WHERE table_name = 'site_external_ids' AND row_pk LIKE '%/wikidata_qid')
 ORDER BY n.id;"""
LISTED_SQL = """
SELECT json_build_object('id', n.id, 'site_id', n.site_id, 'name', n.name, 'name_normalized', n.name_normalized,
       'language_code', n.language_code, 'name_type', n.name_type, 'site', u.name)
  FROM unified_site_names n JOIN unified_sites u ON u.id = n.site_id
 WHERE u.source_id = 'ancient_nerds' AND n.name_type IN ('wikidata_alias', 'wikipedia_title', 'alias')
   AND n.site_id IN ({sites}) ORDER BY n.id;"""
ITEMS_SQL = """
SELECT json_build_object('site_id', split_part(l.row_pk, '/', 1), 'old', l.old_value, 'new', l.new_value,
       'now', (SELECT e.value FROM site_external_ids e WHERE e.site_id::text = split_part(l.row_pk, '/', 1)
                AND e.kind = 'wikidata_qid'))
  FROM remediation_change_log l
 WHERE l.table_name = 'site_external_ids' AND l.row_pk LIKE '%/wikidata_qid' ORDER BY l.id;"""


def rows(sql: str) -> list[dict]:
    done = PW.send(sql, rows=True)
    if done.returncode:
        raise SystemExit(f"read failed: {done.stderr[-500:]}")
    return [json.loads(line) for line in PW.jsonl_lines(done.stdout) if line.strip()]


def asserted(qids: list[str]) -> dict[str, set[str]]:
    """Every name each item carries today, in all languages; one unanswered item stops the plan."""
    out: dict[str, set[str]] = {}
    for start in range(0, len(qids), B.IDS_PER_REQUEST):
        batch = qids[start : start + B.IDS_PER_REQUEST]
        data = B._http_json(
            {"action": "wbgetentities", "ids": "|".join(batch), "props": "labels|aliases|sitelinks", "format": "json"}
        )
        if data.get("error"):
            raise SystemExit(f"Wikidata: {data['error']}")
        for key, entity in data["entities"].items():
            asked = (entity.get("redirects") or {}).get("from", key)
            names = {v["value"].strip() for v in (entity.get("labels") or {}).values()}
            names |= {a["value"].strip() for many in (entity.get("aliases") or {}).values() for a in many}
            names |= {v["title"].strip() for v in (entity.get("sitelinks") or {}).values()}
            out[asked] = out[key] = {n[:500] for n in names}
        time.sleep(B.PACE_SECONDS)
    missing = [q for q in qids if q not in out]
    if missing:
        raise SystemExit(f"Wikidata did not answer for {missing}")
    return out


def is_qid(value: str | None) -> bool:
    return bool(value) and value[0] == "Q" and value[1:].isdigit()


def command_plan(run: Path) -> None:
    former: dict[str, set[str]] = defaultdict(set)
    now: dict[str, str | None] = {}
    for item in rows(ITEMS_SQL):
        former[item["site_id"]] |= {q for q in (item["old"], item["new"]) if is_qid(q)}
        now[item["site_id"]] = item["now"] if is_qid(item["now"]) else None
    for site, qid in now.items():
        former[site].discard(qid)
    stored = [r for r in rows(ROWS_SQL) if former[r["site_id"]]]
    qids = sorted({q for r in stored for q in former[r["site_id"]]} | {now[r["site_id"]] for r in stored if now[r["site_id"]]})
    names = asserted(qids)
    gone, tally = [], Counter()
    for r in stored:
        current = names[now[r["site_id"]]] if now[r["site_id"]] else set()
        holders = sorted(q for q in former[r["site_id"]] if r["name"] in names[q])
        if r["name"] in current:
            tally["kept: the item it has now carries it"] += 1
        elif not holders:
            tally["kept: no item it had carries it today"] += 1
        elif r["name_normalized"] == r["site_key"]:
            tally["kept: the site's own name"] += 1
        else:
            tally["removed"] += 1
            gone.append({**r, "former": holders, "now": now[r["site_id"]]})
    write_plans(run, gone, dict(tally))


def write_plans(run: Path, gone: list[dict], tally: dict) -> None:
    """One plan per 100 sites."""
    sites = sorted({r["site_id"] for r in gone})
    print(f"PLAN {run.name}: {len(gone)} rows at {len(sites)} sites | {tally}")
    for number, start in enumerate(range(0, len(sites), SITES_PER_STEP), 1):
        mine = set(sites[start : start + SITES_PER_STEP])
        part = [r for r in gone if r["site_id"] in mine]
        body = {"rows": part, "sites": len(mine)}
        body["sha256"] = hashlib.sha256(json.dumps(part, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        step = run.with_name(f"{run.name}-{number}")
        step.mkdir(parents=True, exist_ok=True)
        (step / "PLAN.json").write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{step.name}: {len(part)} rows at {len(mine)} sites")


def command_plan_listed(run: Path, listed: Path) -> None:
    """The rows of names two independent looks call another thing's, each with its quote."""
    said = {x["site_id"]: x for x in json.loads(listed.read_text(encoding="utf-8"))["remove"]}
    stored = rows(LISTED_SQL.replace("{sites}", ", ".join(f"{PW.sql_literal(s)}::uuid" for s in sorted(said))))
    gone = [{**r, "former": [f"{said[r['site_id']]['why']} - {said[r['site_id']]['quote']} ({said[r['site_id']]['source']})"], "now": None}
            for r in stored if r["name"] in said[r["site_id"]]["names"] and r["name"] != r["site"]]  # fmt: skip
    held = {(r["site_id"], r["name"]) for r in gone}
    lost = [(s, n) for s, x in said.items() for n in x["names"] if (s, n) not in held]
    write_plans(run, gone, {"removed": len(gone), "not_stored": len(lost)})


def values(plan: list[dict]) -> str:
    lit = PW.sql_literal
    return ",\n".join(
        f"({r['id']}, " + ", ".join(lit(r[c]) + ("::uuid" if c == "site_id" else "::text") for c in COLUMNS)
        + f", {lit(json.dumps({'former_items': r['former'], 'item_now': r['now']}))}::jsonb)"
        for r in plan
    )


def apply_sql(plan: dict, stamp: str, end: str) -> str:
    same = " AND ".join(f"n.{c}{'' if c == 'site_id' else '::text'} IS NOT DISTINCT FROM p.{c}" for c in COLUMNS)
    journal = "\n UNION ALL ".join(
        f"SELECT id, site_id, evidence, '{c}'::text AS col, {c}::text AS old FROM _gone WHERE {c} IS NOT NULL"
        for c in COLUMNS
    )
    return f"""\\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '10s'; SET LOCAL statement_timeout = '300s';
-- plan sha256 {plan['sha256']}
CREATE TEMP TABLE _gone (id integer PRIMARY KEY, site_id uuid, name text, name_normalized text,
  language_code text, name_type text, evidence jsonb) ON COMMIT DROP;
INSERT INTO _gone VALUES
{values(plan['rows'])};
DO $$ DECLARE bad integer; n integer; BEGIN
  IF EXISTS (SELECT 1 FROM remediation_change_log WHERE run_stamp = {PW.sql_literal(stamp)}) THEN
    RAISE EXCEPTION 'the stamp has journal rows already'; END IF;
  SELECT count(*) INTO bad FROM _gone p LEFT JOIN unified_site_names n ON n.id = p.id AND {same}
    LEFT JOIN unified_sites u ON u.id = p.site_id AND u.source_id = 'ancient_nerds'
   WHERE n.id IS NULL OR u.id IS NULL OR p.name_type NOT IN ('wikidata_alias', 'wikipedia_title', 'alias');
  IF bad > 0 THEN RAISE EXCEPTION '% planned row(s) are not what the plan read', bad; END IF;
  INSERT INTO remediation_change_log (run_stamp, test_id, table_name, column_name, row_pk, old_value, new_value,
      change_key, confidence, evidence, site_id_ref)
  SELECT {PW.sql_literal(stamp)}, 'stale-names', 'unified_site_names', j.col, j.id::text, j.old, NULL,
      {PW.sql_literal(stamp)} || ':' || j.id || ':' || j.col, 'high', j.evidence, j.site_id FROM (
  {journal}) j;
  DELETE FROM unified_site_names n USING _gone p WHERE n.id = p.id;
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n <> {len(plan['rows'])} THEN RAISE EXCEPTION 'removed % rows, planned {len(plan['rows'])}', n; END IF;
END $$;
SELECT 'removed', count(*) FROM _gone;
{end};
"""


def rollback_sql(plan: dict, stamp: str, end: str) -> str:
    return f"""\\set ON_ERROR_STOP on
BEGIN;
INSERT INTO unified_site_names (id, site_id, name, name_normalized, language_code, name_type)
SELECT v.id, v.site_id, v.name, v.name_normalized, v.language_code, v.name_type FROM (VALUES
{values(plan['rows'])}) AS v(id, site_id, name, name_normalized, language_code, name_type, evidence);
DELETE FROM remediation_change_log WHERE run_stamp = {PW.sql_literal(stamp)};
SELECT 'put back', count(*) FROM unified_site_names WHERE id IN ({', '.join(str(r['id']) for r in plan['rows'])});
{end};
"""


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "rehearse", "apply", "verify", "rehearse-rollback"))
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--listed", type=Path)
    a = ap.parse_args()
    if a.step == "plan":
        command_plan_listed(a.run, a.listed) if a.listed else command_plan(a.run)
        return 0
    plan = json.loads((a.run / "PLAN.json").read_text(encoding="utf-8"))
    stamp = f"stale-names-{a.run.name}"
    total = len(plan["rows"])
    if a.step == "verify":
        ids = ", ".join(str(r["id"]) for r in plan["rows"])
        found = rows(
            f"SELECT json_build_object('left', (SELECT count(*) FROM unified_site_names WHERE id IN ({ids})), "
            f"'journal', (SELECT count(DISTINCT row_pk) FROM remediation_change_log WHERE run_stamp = {PW.sql_literal(stamp)}), "
            f"'differ', (SELECT count(*) FROM remediation_change_log WHERE run_stamp = {PW.sql_literal(stamp)} AND new_value IS NOT NULL));"
        )[0]
        ok = found == {"left": 0, "journal": total, "differ": 0}
        print(f"VERIFY {'OK' if ok else 'FAILED'}: {found}, planned {total}")
        return 0 if ok else 5
    if a.step == "rehearse-rollback":
        sql = rollback_sql(plan, stamp, "ROLLBACK")
    else:
        sql = apply_sql(plan, stamp, "COMMIT" if a.step == "apply" else "ROLLBACK")
    done = PW.send(sql)
    print(f"{a.step.upper()} rc {done.returncode}: {done.stdout.strip()[-400:]} {done.stderr.strip()[-600:]}")
    return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())
