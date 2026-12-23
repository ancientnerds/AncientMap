"""Closing rows for an accepted write: every open finding of one aspect on a site the run stamp wrote.

    close_writes.py --stamp S --aspect A [--sites FILE] [--by LANE]   prints the rows' file; then
    goal_status.py close --from FILE proves and appends them

A finding is taken only when the latest look at the aspect (site review or second look) calls it wrong or unclear and no closing row is later.
"""
import argparse, json, subprocess, sys
from datetime import UTC, datetime
from pathlib import Path
root = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(root), str(root / "scripts" / "remediation")]
import goal_status as G
p = argparse.ArgumentParser(); p.add_argument("--stamp", required=True); p.add_argument("--aspect", required=True)
p.add_argument("--sites", type=Path); p.add_argument("--by", default="orchestrator"); a = p.parse_args()
folder = root / G.CAMPAIGN_SUBDIR
columns = ", ".join(f"('{table}', '{column}')" for table, column in G.ASPECT_COLUMNS[a.aspect])
sql = (f"SELECT DISTINCT site_id_ref FROM remediation_change_log WHERE run_stamp = '{a.stamp}' "
       f"AND (table_name, column_name) IN ({columns})")  # a write of the evidence alone changes nothing of the aspect
out = subprocess.run(["ssh", "ancientnerds", "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t"], input=sql.encode(), capture_output=True, check=True)
wrote = set(out.stdout.decode().split())
if a.sites: wrote &= set(a.sites.read_text(encoding="utf-8").split())
campaign = G.read_campaign(folder); reviews = G.standing(campaign.review, campaign.second); done = G.closing_rows(campaign.ledger)
rows, kinds = [], {}
now = datetime.now(UTC).isoformat(timespec="seconds")
for s in sorted(wrote):
    r = reviews.get(s); st = (r or {}).get("aspects", {}).get(a.aspect, {}).get("status")
    kinds[st] = kinds.get(st, 0) + 1
    if st in ("wrong", "unclear") and ((s, a.aspect) not in done or G.moment(done[(s, a.aspect)]["at"]) < G.moment(G.judged_at(r, a.aspect))):
        rows.append({"site_id": s, "aspect": a.aspect, "outcome": "fixed", "evidence": {"run_stamp": a.stamp}, "by": a.by, "at": now})
f = folder / "closings" / f"{a.stamp.replace(':', '_')}-{a.aspect}.jsonl"; f.parent.mkdir(exist_ok=True)
f.write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
print(json.dumps({"wrote": len(wrote), "review_says": {str(k): v for k, v in kinds.items()}, "rows": len(rows), "file": str(f.relative_to(root))}))
