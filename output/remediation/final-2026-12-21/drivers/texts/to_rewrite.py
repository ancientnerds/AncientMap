"""What a sentence run (flow C) cannot settle goes to the rewriting flow: texts that lost every sentence, texts whose doubted
sentence was kept, texts with an unsupported sentence, and texts the reading check failed.

    to_rewrite.py --run RUN --coherence coh.json --out ALSO.json      # adds them to RUN/HOLD.txt, writes start_wn.sh's list; then build again
"""

import argparse
import json
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--run", type=Path, required=True)
ap.add_argument("--coherence", type=Path, required=True)
ap.add_argument("--out", type=Path, required=True)
a = ap.parse_args()
summary = json.loads((a.run / "SUMMARY.json").read_text(encoding="utf-8"))
final = {r["site_id"]: r for r in map(json.loads, (a.run / "FINAL.jsonl").read_text(encoding="utf-8").splitlines())}
planned = {o["site_id"] for line in (a.run / "WC4.jsonl").read_text(encoding="utf-8").splitlines() for o in json.loads(line)["outcomes"]}
why: dict[str, list[str]] = {}
for row in json.loads(a.coherence.read_text(encoding="utf-8")):
    why.setdefault(row["site_id"], []).append("with the wrong sentences taken out the text no longer reads as one: " + row["reason"])
for sid, kept in summary["defects_kept"].items():
    why.setdefault(sid, []).append("a doubted sentence stands on one page and is contradicted elsewhere, say both or leave it out: " + "; ".join(f"sentence {k['sentence']}: {k['claim']}" for k in kept))
for sid, row in final.items():
    if row["cleared"]:
        why.setdefault(sid, []).append("no sentence was left after the check")
    if "UNSUPPORTED" in json.dumps(row["verification"]):
        why.setdefault(sid, []).append("a sentence is on no page that was read")
    if sid not in planned and sid not in why:
        why[sid] = ["the shortened text was refused by the build"]
hold = a.run / "HOLD.txt"
held = hold.read_text(encoding="utf-8").split() if hold.exists() else []
hold.write_text("".join(s + "\n" for s in dict.fromkeys([*held, *(s for s in why if s in planned)])), encoding="utf-8", newline="\n")
a.out.write_text(json.dumps([{"site_id": s, "reason": "; ".join(w)} for s, w in sorted(why.items())], ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({"sites": len(final), "planned": len(planned), "rewrite": len(why), "left_in_plan": len(planned - set(why))}))
