"""Links the site's own Wikidata item contradicts: the plan of one link step of the ids lane.

    ./.venv/Scripts/python.exe -X utf8 output/remediation/final-2026-12-21/drivers/ids/sitelinks.py --run DIR --wave W

DIR/ROWS.jsonl: the proposals of the machine reading (`site_id`, `kind`, `old`, `new`, `old_page_item`, `old_page_says`,
`own_item`); DIR/CHECK.jsonl: the second reader's verdict per row, with a page and its words. Only rows both agree on
are planned, against a fresh read of production. The write is the lane's own: `identity/run.py --lane ids step ... --wave W`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
for p in (ROOT, ROOT / "scripts/remediation", ROOT / "output/remediation/tools"):
    sys.path.insert(0, str(p))

import qid_repair as QR  # noqa: E402
from identity import ids_plan, retarget_plan  # noqa: E402

LANE_RUN = ROOT / "output/remediation/final-2026-10-08/identity"


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def live(site_ids: list[str]) -> dict[tuple[str, str], str]:
    ids = ",".join(f"'{i}'" for i in site_ids)
    sql = (f"select site_id, kind, value from site_external_ids where site_id in ({ids}) "
           f"union all select id, 'source_url', source_url from unified_sites where id in ({ids})")  # fmt: skip
    out = subprocess.run(
        ["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t"],
        input=sql, capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout  # fmt: skip
    return {(a, k): v for a, k, v in (line.split("|", 2) for line in out.splitlines() if line)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--wave", required=True)
    args = ap.parse_args()
    asked = rows(args.run / "ROWS.jsonl")
    said = {(d["site_id"], d["kind"]): d for d in rows(args.run / "CHECK.jsonl")}
    now, plan = live(sorted({r["site_id"] for r in asked})), retarget_plan.LinkPlan()
    for r in asked:
        key, second = (r["site_id"], r["kind"]), said[(r["site_id"], r["kind"])]
        if second["verdict"] != "right" or second["new"] != r["new"] or now.get(key) != r["old"]:
            plan.skipped.append({"site_id": r["site_id"], "name": r["name"], "reason": second["verdict"],
                                 "note": f"live {now.get(key)!r}; second reader: {second['why']}"})  # fmt: skip
            continue
        test_id = f"IDS/{r['kind']}"
        table = QR.SITES_TABLE if r["kind"] == QR.URL_COLUMN else QR.TABLE
        plan.links.append(
            QR.Change(
                site_id=r["site_id"], name=r["name"], kind=r["kind"], old_value=r["old"], new_value=r["new"],
                test_id=test_id, confidence=retarget_plan.CONFIDENCE,
                evidence=(
                    f"{r['kind']} -> {r['new'] or '(removed)'}: the stored value is item {r['old_page_item']} "
                    f"(\"{r['old_page_says']}\"), the site's own item is {r['own_item']}",
                    f"second reader: {second['why']}",
                    f"{second['url']}: \"{second['quote']}\"",
                ),
                change_key=QR.change_key(r["site_id"], r["kind"], r["old"], r["new"], test_id, table=table),
                table=table,
            )
        )  # fmt: skip
    out = ids_plan.write_links(LANE_RUN, args.wave, plan, datetime.now(UTC).isoformat())
    print(json.dumps({"planned": len(plan.links), "skipped": plan.skipped, "step": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
