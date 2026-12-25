"""close_owner.py OUT: closing rows `fixed` for every point of the owner list that D170 has written.

A row is made for a site and an aspect whose last closing says `owner` and whose columns one of the run stamps of D170
wrote (journal, read-only). `goal_status.py close --from OUT` proves and appends them.
"""
import json, subprocess, sys
from datetime import UTC, datetime
from pathlib import Path
ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts" / "remediation")]
import goal_status as G
STAMP = "run_stamp LIKE '2026-12-25%' OR run_stamp LIKE 'wb-teaser-card-s15_' OR run_stamp LIKE 'wb-teaser-card-s16_' OR run_stamp LIKE 'phase4wc:p4wc-51%'"
sql = f"""SET default_transaction_read_only = on;
SELECT json_build_object('s', site_id_ref, 't', table_name, 'c', column_name, 'r', run_stamp, 'i', id) FROM remediation_change_log
WHERE applied_at > '2026-12-25 07:30' AND ({STAMP}) ORDER BY id;"""
done = subprocess.run(["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -q -A -t"], input=sql.encode(), capture_output=True, check=True)
wrote = [json.loads(l) for l in done.stdout.decode().splitlines() if l.startswith("{")]
last = {}
for l in open(ROOT / G.CAMPAIGN_SUBDIR / "LEDGER.jsonl", encoding="utf-8"):
    r = json.loads(l); last[(r["site_id"], r["aspect"])] = r
now, rows = datetime.now(UTC).isoformat(timespec="seconds"), {}
for w in wrote:
    for aspect, columns in G.ASPECT_COLUMNS.items():
        key = (w["s"], aspect)
        if (w["t"], w["c"]) in {tuple(c) for c in columns} and last.get(key, {}).get("outcome") == "owner":
            rows[key] = {"site_id": w["s"], "aspect": aspect, "outcome": "fixed", "evidence": {"run_stamp": w["r"]}, "by": "owner-yes", "at": now}
Path(sys.argv[1]).write_text("".join(json.dumps(r) + "\n" for r in rows.values()), encoding="utf-8", newline="\n")
print(len(wrote), "journal rows;", len(rows), "closings")
