"""RUN/DESC.jsonl: the text findings of the second look for the sites of RUN/REPLACE.txt, each site's newest row.

    desc_only.py RUN

`site_review/run.py findings` takes the first row of a round, but the second look appends newer rows of the same round
(spot checks, the review of the agents' remarks); the last row of a site counts here, as in goal_status.py.
"""

import json
import sys
from pathlib import Path

run, X = Path(sys.argv[1]), Path("output/remediation/final-2026-12-21")
ids = set((run / "REPLACE.txt").read_text(encoding="utf-8").split())
last = {}
for line in (X / "second/REVIEW.jsonl").open(encoding="utf-8"):
    row = json.loads(line)
    last[row["site_id"]] = row
out = []
for sid in sorted(ids & set(last)):
    row, entry = last[sid], last[sid]["aspects"].get("description")
    if entry and entry["status"] in ("wrong", "unclear"):
        bad = [s for s in entry.get("sentences", []) if s["status"] != "ok"]
        out.append({"site_id": sid, "name": row["name"], "round": row["round"], "at": row["at"], "aspect": "description", "status": entry["status"],
                    "coherent": entry.get("coherent"), "detail": entry.get("detail"), "findings": bad or [entry]})  # fmt: skip
(run / "DESC.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
print(len(ids), len(out))
