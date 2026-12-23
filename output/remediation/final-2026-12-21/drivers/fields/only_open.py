"""Keep of a field list only what goal_status calls open and a review names (the list also holds what the owner or `no-source` settled).

    only_open.py LIST.jsonl OPEN.jsonl OUT.jsonl    # OPEN from `goal_status.py --out`; prints the open points the list does not ask
"""

import json
import sys

listing, opened, out = sys.argv[1:]
FIELD = {"location": "coordinates", "period": "period_start", "site_type": "site_type", "country": "country", "source_url": "source_url"}
why = {r["site_id"]: r["reason"] for r in map(json.loads, open(listing, encoding="utf-8"))}
keep, left = {}, []
for r in map(json.loads, open(opened, encoding="utf-8")):
    if r["package"] != "P5":
        continue
    reason = why.get(r["site_id"], "")
    if r["aspect"] in FIELD and (f"{FIELD[r['aspect']]}: review" in reason or "country: review" in reason):
        keep[r["site_id"]] = reason
    else:
        left.append(f"{r['site_id'][:8]} {r['name']} {r['aspect']}: {reason or 'not in the list'}")
with open(out, "w", encoding="utf-8", newline="\n") as f:
    f.writelines(json.dumps({"reason": keep[s], "site_id": s}, ensure_ascii=False) + "\n" for s in sorted(keep))
print(f"asked {len(keep)}, open but not asked {len(left)}: " + "; ".join(left))
