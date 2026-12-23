"""Our points held against every printed point there is: the articles of all languages and the same-named records of the registers in our
own database (Vici, Pleiades, OpenStreetMap, Historic England, ToposText, Arachne, DARE, Mycenaean Atlas, UNESCO) (P11, points).

    compare_points.py --snapshot S --articles ARTICLE_POINTS.jsonl --registers same_name.csv --ledger LEDGER.jsonl --out FAR.jsonl

A site is a suspect when some other point lies more than 1.5 km from ours. `agree` counts the points within 1 km of ours: with none, the
others stand against ours alone. The rows are for a reader; none is a finding.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from on_town import km, rows  # noqa: E402

ENTITIES = Path("output/remediation/fields/harvest/entities")
SKIPPED = {"list_inscriptions", "geonames"}  # points of the place name; the GeoNames comparison was geo-1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("snapshot", "articles", "registers", "ledger", "out"):
        ap.add_argument(f"--{name}", type=Path, required=True)
    a = ap.parse_args()
    printed = {(r["lang"], r["title"]): (r["lat"], r["lon"]) for r in rows(a.articles) if r["lat"] is not None}
    named = defaultdict(list)
    with a.registers.open(encoding="utf-8", newline="") as f:
        for sid, source, name, lat, lon, kind, url, _country in csv.reader(f):
            if source not in SKIPPED:
                named[sid].append({"from": source, "name": name, "lat": float(lat), "lon": float(lon), "kind": kind, "url": url})
    last = {(r["site_id"], r["aspect"]): r["outcome"] for r in rows(a.ledger)}
    made, tally = [], Counter()
    for s in rows(a.snapshot):
        if s["lat"] is None:
            continue
        points = []
        for q in s.get("qids") or []:
            path = ENTITIES / f"{q if isinstance(q, str) else q.get('qid')}.json"
            if not path.exists():
                continue
            entity = json.loads(path.read_text(encoding="utf-8"))
            for c in (entity.get("claims") or {}).get("P625", [])[:1]:
                v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if v:
                    points.append({"from": "wikidata", "name": entity["id"], "lat": v["latitude"], "lon": v["longitude"], "url": f"https://www.wikidata.org/wiki/{entity['id']}"})
            for wiki, link in (entity.get("sitelinks") or {}).items():
                lang = wiki.removesuffix("wiki").replace("_", "-")
                if (lang, link["title"]) in printed:
                    lat, lon = printed[lang, link["title"]]
                    points.append({"from": f"{lang}.wikipedia", "name": link["title"], "lat": lat, "lon": lon, "url": f"https://{lang}.wikipedia.org/wiki/{link['title'].replace(' ', '_')}"})
        points += named[s["site_id"]]
        for p in points:
            p["km"] = round(km(s["lat"], s["lon"], p["lat"], p["lon"]), 2)
        far, near = [p for p in points if p["km"] > 1.5], [p for p in points if p["km"] <= 1.0]
        tally["points"] += len(points)
        tally["with_points"] += bool(points)
        if not far:
            continue
        tally["against_ours_alone" if not near else "some_agree"] += 1
        outcome = last.get((s["site_id"], "location"))
        made.append({"site_id": s["site_id"], "name": s["name"], "country": s["country"], "site_type": s["site_type"], "lat": s["lat"], "lon": s["lon"], "closed": outcome,
                     "agree": [f"{p['from']} {p['km']}" for p in near], "far": sorted(far, key=lambda p: p["km"])})  # fmt: skip
    a.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in made), encoding="utf-8", newline="\n")
    print(json.dumps({**tally, "closed": Counter(str(r["closed"]) for r in made if not r["agree"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
