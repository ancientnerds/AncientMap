"""links.py WAVE: the owner's links (D170) as one link step of lane ids: `qid_repair` changes built from the second reader's findings,
written by the lane's own chain (run.py --lane ids step ...). Read-only on production here."""
import json, sys, pathlib
from datetime import UTC, datetime
REPO = pathlib.Path("C:/PythonProjects/AncientMap")
for p in ("", "scripts/remediation", "output/remediation/tools"): sys.path.insert(0, str(REPO / p))
from identity import common, ids_plan as IP, retarget_plan as RP
import qid_repair as QR
W = pathlib.Path(__file__).parent
live = {json.loads(l)["id"][:8]: json.loads(l) for l in open(W / "LIVE.jsonl", encoding="utf-8")}
OWNER = "owner decision D170 (2026-12-25) on the owner list of 2026-12-21, confirmed by a second reader (claude-opus-5-6)"
#: one row a line: [first 8 characters of the site id, kind, new value, the words that prove it]
WANT = [json.loads(l) for l in open(W / f"LINKS-{sys.argv[1]}.jsonl", encoding="utf-8")]
plan = RP.LinkPlan()
for sid8, kind, new, why in WANT:
    s = live[sid8]; have = dict(map(tuple, s["ids"] or []))
    old = s["source_url"] if kind == "source_url" else have.get(kind)
    table = QR.SITES_TABLE if kind == QR.URL_COLUMN else QR.TABLE; test = f"IDS/{kind}"
    plan.links.append(QR.Change(site_id=s["id"], name=s["name"], kind=kind, old_value=old, new_value=new, test_id=test, confidence=RP.CONFIDENCE,
        evidence=(f"{kind} -> {new}: {OWNER}", why), change_key=QR.change_key(s["id"], kind, old, new, test, table=table), table=table))
    print(s["name"], kind, old, "->", new)
run = REPO / "output/remediation/final-2026-10-08/identity"
print(IP.write_links(run, sys.argv[1], plan, datetime.now(UTC).isoformat()))
