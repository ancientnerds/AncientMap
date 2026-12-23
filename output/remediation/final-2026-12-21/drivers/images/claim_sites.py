"""W0 of an INSERT wave (playbook 6.1): the targets another lane has not moved since the run read its population.

    $PY $DRV/claim_sites.py --run-dir $C --out $T/CLAIM_SITES.txt

Kept is a target whose site is still shown, still has no live picture and still has the name of that read. A name the
names lane (D23) wrote since is the same place under its proper name, so such a target stays; any other new name drops it.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

SQL = """SELECT u.id, u.name, coalesce((SELECT string_agg(l.old_value, E'\\x1f') FROM remediation_change_log l
  WHERE l.table_name = 'unified_sites' AND l.column_name = 'name' AND l.row_pk::text LIKE '%' || u.id || '%' AND l.run_stamp LIKE '%mechanical-name-clean'), '')
  FROM unified_sites u WHERE u.scope_status IS DISTINCT FROM 'retired'
   AND NOT EXISTS (SELECT 1 FROM wiki_images w WHERE w.site_id = u.id AND NOT w.is_excluded) AND u.id IN ({ids});"""


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    names = {r["site_id"]: r["name"] for r in rows(args.run_dir / "POPULATION.jsonl")}
    ids = [r["site_id"] for r in rows(args.run_dir / "TARGETS.jsonl")]
    if not ids:
        raise SystemExit("no target: no INSERT wave for this run")
    done = subprocess.run(
        ["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t -F $'\\t'"],
        input=SQL.format(ids=", ".join(f"'{i}'" for i in ids)), capture_output=True, text=True, encoding="utf-8", check=True,
    )
    live = {p[0]: (p[1], p[2].split("\x1f")) for p in (line.split("\t") for line in done.stdout.splitlines() if line)}
    kept = [i for i in ids if i in live and (live[i][0] == names[i] or names[i] in live[i][1])]
    for i in ids:
        if i not in kept:
            print("dropped", i, names[i], "->", live.get(i, ("retired, merged or pictured since",))[0])
    args.out.write_text("".join(i + "\n" for i in kept), encoding="utf-8", newline="\n")
    print(f"targets kept {len(kept)} of {len(ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
