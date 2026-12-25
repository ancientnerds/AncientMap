"""aliases.py WAVE: the old names of the sites renamed by D170 stay searchable: their `label` rows become `alias` rows (chunk writer, lane name-clean-alias-<wave>).
'Menhirs of Sardinia' is left out: it names all menhirs of the island, not the three of Brentoni."""
import json, sys, pathlib
REPO = pathlib.Path("C:/PythonProjects/AncientMap")
for p in ("", "scripts/remediation", "output/remediation/tools"): sys.path.insert(0, str(REPO / p))
from gallery_audit import chunk_writer as CW
from identity import name_write as NW
W = pathlib.Path(__file__).parent; wave = sys.argv[1]
live = {json.loads(l)["id"][:8]: json.loads(l) for l in open(W / "LIVE.jsonl", encoding="utf-8")}
ROWS = {"2026-12-25a": {"0fb3b6cd": 3584535, "3f170e16": 3580395, "5f3d80f4": 3580574, "c74cd952": 3581651},
        "2026-12-25d": {"aaeb620b": 3580935, "3199f739": 3617367, "c5d05e95": 3581952}}
rows = ROWS[wave]
values = {json.loads(l)["site_id"][:8]: json.loads(l) for l in open(W / f"VALUES-{wave}.jsonl", encoding="utf-8")}
changes = []
for sid, row in rows.items():
    v = values[sid]
    changes.append(CW.Change(table="unified_site_names", column="name_type", row_key=str(row), site_id=live[sid]["id"], old_value=NW.LABEL, new_value=NW.ALIAS,
        rule="d170-owner-value", reason=f"{v['stored']['name']!r} stays searchable after the rename to {v['set']['name']!r}", evidence=[dict(e) for e in v["evidence"]]))
print(CW.emit_chunks(REPO / "output/remediation/mechanical_names/name-clean" / wave / "alias", CW.chunk_changes(NW.alias_lane("name-clean", wave), changes)))
if wave == "2026-12-25a": json.dump({"remove": [{"site_id": live["33d852f7"]["id"], "why": "former name of the modern village, not of the ancient site the entry is linked to now",
    "quote": "It was called Καλύβια Γεωργίτσι Kalivia Georgitsi until it was renamed after a nearby ancient city in 1932", "source": "https://en.wikipedia.org/wiki/Pellana",
    "names": ["Georgitsanika Kalyvia", "Kalyvia", "Γεωργιτσάνικα Καλύβια", "Καλύβια Λακωνίας"]}]}, open(W / "LISTED-pellana.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
