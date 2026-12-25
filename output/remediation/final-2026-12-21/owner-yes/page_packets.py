"""PAGES/page-<n>.json: every changed page as it stands now, with what the owner's yes changed on it, for the fresh page check.

page_packets.py NOW.jsonl SIZE [--only id8,...] [--skip id8,...] [--prefix page]
"""
import argparse, json, pathlib
W = pathlib.Path(__file__).parent
a = argparse.ArgumentParser(); a.add_argument("now"); a.add_argument("size", type=int); a.add_argument("--only", default=""); a.add_argument("--skip", default=""); a.add_argument("--prefix", default="page")
o = a.parse_args()
load = lambda p: [json.loads(l) for l in open(W / p, encoding="utf-8") if l.strip()]
LINKS = {"33d852f7": "Wikidata link is new (Q38281449)", "f523b5df": "Wikidata link and article link are new (Q2751387)"}
only, skip = (set(filter(None, x.split(","))) for x in (o.only, o.skip))
evidence, changes = {}, {}
for f in sorted(W.glob("VALUES-*.jsonl")):
    for r in load(f.name):
        changes.setdefault(r["site_id"], {}).update({k: {"was": r["stored"].get(k), "is": v} for k, v in r["set"].items()})
        evidence.setdefault(r["site_id"], []).extend(e for e in r["evidence"] if e["url"])
KEYS = ("name", "country", "lat", "lon", "type", "start", "period", "source_url", "scope", "parent", "thumb", "description", "card", "ids")
pages, retired = [], []
for r in load(o.now):
    if (only and r["id"][:8] not in only) or r["id"][:8] in skip: continue
    changed = dict(changes.get(r["id"], {}))
    if r["id"][:8] in LINKS: changed["links"] = LINKS[r["id"][:8]]
    if r["scope"] == "retired": retired.append((r["id"], r["name"], r["reason"], r["parent"])); continue
    if not changed: continue
    pages.append({"site_id": r["id"], "page": {k: r[k] for k in KEYS} | {"names": r["names"], "period_end": r["end"]}, "changed": changed, "evidence_used": evidence.get(r["id"], [])})
(W / "PAGES").mkdir(exist_ok=True)
for n, i in enumerate(range(0, len(pages), o.size), 1):
    (W / "PAGES" / f"{o.prefix}-{n}.json").write_text(json.dumps(pages[i:i + o.size], ensure_ascii=False, indent=1), encoding="utf-8")
print(len(pages), "pages,", len(retired), "retired"); [print(" ", *x) for x in retired]
