"""The geography suspects as packets for one reader each (goal rule 4: points on a modern town, distances and directions).

    triage_packets.py --run X/geo-1 --out HANDOFF_DIR/geo-1-packets --size 110

Takes ON_TOWN and ELSEWHERE (on_town.py), DISTANCES (distances.py) and the harvested Wikidata points more than 1.5 km from ours,
leaves out the points the ledger has settled already (a stated distance is asked even then), and writes one text file per packet.
The answers go to RUN/web/<packet>.jsonl in the form of a spot check, so that `second/spot_findings.py` imports them.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from on_town import km, rows  # noqa: E402

HARVEST = Path("output/remediation/fields/harvest/entities")
LEDGER = Path("output/remediation/final-2026-12-21/LEDGER.jsonl")
PLACE_WORDS = re.compile(r"\b(km|kilomet\w+|miles?|north|south|east|west|near|village|town|city|municipality|district|province|outside|between|located|lies|stands|suburb|hill|river)\b", re.I)
HEAD = """You are reader {packet} of a geography check of a curated map of ancient sites (ancientnerds.com, never cite it). This file holds {n} sites. For each a
program noticed something about the place; most notices are harmless. You decide which are real errors. Work on this file and on web pages only; never grep or find
over output/remediation, read no ledger or report. No WebSearch, no search page of any site.

The notices:
- TOWN: our point lies within 300 m of the point of a place that exists today. Harmless when the site is in, under or beside that place (a Roman town under a modern
  one, a church in the village). An error when the site lies elsewhere and our point is only the town's: a cave, a fort on a hill, a cemetery "3 km from X".
- WIKIDATA / REGISTER: another data source has a point far from ours. Either one may be right. Points of theirs given in whole minutes are only good to 2 km.
- DISTANCE: a distance or direction in our text or card does not fit our point. Three cases: the text is wrong or gives road kilometres as if they were the
  distance ("47 km east of X" where 13 km lie between); our point is wrong; or the program misread the sentence (then it is harmless).

How to work, sparing:
1. Read the file once. Settle most sites from what is printed here and what is plainly so. Do not open pages for these.
2. For the rest open pages, many in one call:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 900
     E
   The site's own article (all languages), a register, a museum, a paper. At most 45 pages for the file. Wikidata: https://www.wikidata.org/wiki/Special:EntityData/Q….json
   A page that refuses is no finding.
3. Write one JSON object a line, with one script, into {answers}
   {{"site_id": "<full id>", "aspect": "location"|"description"|"card", "claim": "<our point, or the words of our text>", "result": "error"|"unclear"|"ok",
     "url": "<page>", "quote": "<its words, verbatim>", "detail": "<one sentence: what is right instead; for a point the right one as decimals, and how far it is off>"}}
   One line for EVERY site of the file. For the harmless ones "ok" with empty url and quote and three to eight words as detail.
How to count:
- error (point): a page, quoted, shows that the site lies more than about 1 km from our point (for a large or long site: outside it). Give the right point when a page
  prints one for this very site; else say where the page puts it.
- error (text or card): the sentence is false on the map: more than a third off, or the wrong side. The measured numbers are printed below, so the quote may be the page's
  own wording ("by road", or a figure that agrees with the map); without such a page quote our sentence itself and put the measured distance in the detail, url empty.
- unclear: two pages of the same weight disagree and nothing decides.
- Doubt you cannot settle is "unclear", not "error". A point within about 1 km is ok.
Report at the end only: how many error, unclear, ok, and anything that stopped you.
"""


def side(a: float, b: float, c: float, d: float) -> str:
    angle = math.degrees(math.atan2((d - b) * math.cos(math.radians((a + c) / 2)), c - a)) % 360
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[round(angle / 45) % 8]


def wikidata(site: dict) -> list[str]:
    made = []
    for q in site.get("qids") or []:
        qid = q if isinstance(q, str) else q.get("qid")
        path = HARVEST / f"{qid}.json"
        if not path.exists():
            continue
        entity = json.loads(path.read_text(encoding="utf-8"))
        for claim in (entity.get("entity", entity).get("claims") or {}).get("P625") or []:
            value = (claim.get("mainsnak", claim).get("datavalue") or {}).get("value")
            if not value:
                continue
            d = km(site["lat"], site["lon"], value["latitude"], value["longitude"])
            if d <= 1.5:
                return []  # one of the item's points is ours
            made.append(f"WIKIDATA: {qid} has {value['latitude']:.5f}, {value['longitude']:.5f}, {d:.1f} km {side(site['lat'], site['lon'], value['latitude'], value['longitude'])} of our point")
    return made


def coarse(place: dict) -> bool:
    return all(abs(v * 60 - round(v * 60)) < 0.01 for v in (place["lat"], place["lon"]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=110)
    a = ap.parse_args()
    sites = {r["site_id"]: r for r in rows(a.run / "SNAPSHOT-1.jsonl")}
    settled = {r["site_id"] for r in rows(LEDGER) if r["aspect"] == "location"}
    notices: dict[str, list[str]] = defaultdict(list)
    for r in rows(a.run / "ON_TOWN.jsonl"):
        t = r["towns"][0]
        notices[r["site_id"]].append(f"TOWN: {t['name']} ({t['population']} people), {round(t['km'] * 1000)} m from our point")
    for r in rows(a.run / "ELSEWHERE.jsonl"):
        p = next((p for p in r["places"] if p["code"] not in ("RSTN", "RSTNQ", "AIRP", "AIRF", "AIRQ", "HTL", "CMPRF", "PSTB", "MSQE", "FRM", "EST", "SWT", "HSP")), None)
        if p and not (coarse(p) and p["km"] < 4):
            notices[r["site_id"]].append(f"REGISTER: GeoNames has {p['name']} ({p['code']}) at {p['lat']}, {p['lon']}, {p['km']} km from our point")
    for sid, r in sites.items():
        if r["lat"] is not None:
            notices[sid] += wikidata(r)
    for sid in settled:
        notices.pop(sid, None)
    for r in rows(a.run / "DISTANCES.jsonl"):
        if r["fits"] is False:
            near = "; ".join(f"{p['what']} {p['km']} km off, our point lies at bearing {p['bearing']}° from it" for p in r["near"][:2])
            notices[r["site_id"]].append(f"DISTANCE ({'card' if r['part'] == 'card' else 'text'}): \"{r['sentence'][:400]}\" | measured: {near}")
    order = sorted((s for s in notices if notices[s]), key=lambda s: (sites[s]["country"] or "", s))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.run / "web").mkdir(exist_ok=True)
    names = []
    for k in range(0, len(order), a.size):
        packet, part = f"p{k // a.size + 1:02d}", order[k : k + a.size]
        answers = f"C:/PythonProjects/AncientMap/{(a.run / 'web' / packet).as_posix()}.jsonl"
        text = [HEAD.format(packet=packet, n=len(part), answers=answers)]
        for sid in part:
            r = sites[sid]
            said = re.sub(r"\s*\[\d+\]", "", r["description"] or "")
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", said)
            kept = [s for i, s in enumerate(sentences) if i == 0 or PLACE_WORDS.search(s)][:4]
            urls = list(dict.fromkeys(u for u in [r["source_url"], *(c.get("url") for c in r["citations"] or [])] if u))[:4]
            text.append("\n".join([f"\n## {sid} | {r['name']} | {r['country']} | {r['site_type']} | our point {r['lat']:.5f}, {r['lon']:.5f}", *notices[sid],
                                   "text: " + " ".join(kept)[:520], "pages: " + " ".join(urls)]))  # fmt: skip
        (a.out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
        names.append([packet, len(part), sum(map(len, text))])
    print(json.dumps({"sites": len(order), "settled_before": len(settled), "packets": names}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
