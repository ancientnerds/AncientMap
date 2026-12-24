"""Check 5's two classes, asked of a specialist's own knowledge: starts that sit on the edge of a band and were never proven by a quote,
and points whose neighbourhood does not fit what is known of the place. Writes the packets of `known-1`.

    known_build.py SNAPSHOT.jsonl GEONAMES_DIR HANDOFF_DIR
"""

import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

X = Path("output/remediation/final-2026-12-21")
PERIOD_PACKETS, POINT_PACKETS = 24, 16

PERIOD = """You are a specialist for ancient sites. This is one packet of a class search: {COUNT} sites whose period was imported as a band and never proven by a quote.
Your own knowledge is asked here; do NOT search the web and do not open any other file.

What the page shows is the band of the START: the year the site's own construction, foundation or first occupation begins. The bands are
< 4500 BC | 4500 - 3000 BC | 3000 - 1500 BC | 1500 - 500 BC | 500 BC - 1 AD | 1 - 500 AD | 500 - 1000 AD | 1000 - 1500 AD.
Rules: an epoch word dates by its BEGINNING in that region (Bronze Age: Britain and Ireland from about 2500/2200 BC, so 3000 - 1500 BC; Aegean and Near East from about 3000 BC; Iron Age: Britain from 800 BC,
Near East from 1200 BC, so 1500 - 500 BC; Neolithic: Britain from 4000 BC; Hellenistic: 323 BC; Roman: by the region's conquest or the building's own date, "Augustan" is 27 BC - 14 AD and begins BEFORE 1 AD, so 500 BC - 1 AD).
A Middle or Late Bronze Age date stays where it belongs (from 1500 BC on: 1500 - 500 BC). When a site has older phases that belong to the same place (a settlement below the later town, a fort before the villa), the start is the oldest secured one.

For each site decide: does the band shown hold the start? Judge by the text given AND by what you know of the excavations, inscriptions and building history. Name a site only when you have a reason
you could point to (a dated phase, an excavator, a ruler, a type of monument with a firm regional date); a mere possibility is no reason. A start close to the edge counts when it is known to lie on the other side.

Write one JSON line for each site you name, and nothing for the others, into the file
  C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/known-1/web/{K}.jsonl   (use the Write tool; an empty file with one empty line if you name none)
  {"site_id": "...", "aspect": "period", "shown": "1 - 500 AD", "start": -29, "band": "500 BC - 1 AD", "sure": "high|medium|low", "why": "at most 40 words: phase, excavator or ruler", "lead": "the publication, register or article where it should stand"}
Read every site, also the last ones. Your final answer: one line with how many you read and how many you named (by high, medium, low).

THE SITES
"""

POINT = """You are a specialist for ancient sites and for geography. This is one packet of a class search: {COUNT} sites of a map. For each you see its name, type, country, the first words of its text,
and WHERE ITS POINT LIES, told by the nearest towns (distance and direction from the town to the point). Your own knowledge is asked here; do NOT search the web and do not open any other file.

Question: does the point lie where this site is? Name a site when the text or your knowledge puts it clearly somewhere else: another district, valley, island or side of a river, a namesake in another
province, more than about 2 km off when you know the place well, or when the text names a village, town or distance that does not fit the towns shown. Places you do not know and whose text fits are not named.
Roads, frontiers and regions have one point somewhere on them: name them only when the point is not on them at all.

Write one JSON line for each site you name, and nothing for the others, into the file
  C:/PythonProjects/AncientMap/output/remediation/final-2026-12-21/known-1/web/{K}.jsonl   (use the Write tool; an empty file with one empty line if you name none)
  {"site_id": "...", "aspect": "location", "sure": "high|medium|low", "why": "at most 40 words: where it really is and how you know", "lead": "the publication, register or article that should print the place or point"}
The ids are the first eight characters; write them so. Read every site, also the last ones. Your final answer: one line with how many you read and how many you named (by high, medium, low).

THE SITES
"""


def plain(text):
    return re.sub(r"\s*\[\d+\]", "", text or "").replace("\n", " ").strip()


def km(a, b, c, d):
    return math.hypot((d - b) * 111.32 * math.cos(math.radians((a + c) / 2)), (c - a) * 110.57)


def side(a, b, c, d):
    angle = math.degrees(math.atan2((d - b) * math.cos(math.radians(a)), c - a)) % 360
    return "N NE E SE S SW W NW".split()[round(angle / 45) % 8]


def main():
    snapshot, geo, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    sites = [json.loads(line) for line in snapshot.open(encoding="utf-8")]
    ledger = defaultdict(dict)
    for line in (X / "LEDGER.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        ledger[r["site_id"]][r["aspect"]] = r["outcome"]
    sites.sort(key=lambda s: (s["country"] or "", s["name"]))

    dated = [s for s in sites if s["period_start"] is not None and "period" not in ledger[s["site_id"]] and "period_start" not in (s["field_evidence"] or {})]
    # Stapeley Hill's kind too: closed as without a source, although the band can be judged
    dated += [s for s in sites if s["period_start"] is not None and ledger[s["site_id"]].get("period") == "no-source"]
    size = Counter()
    for i in range(PERIOD_PACKETS):
        part, k = dated[i::PERIOD_PACKETS], f"d{i + 1:02d}"
        body = "\n".join(
            f"### {s['site_id']}\n{s['name']} | {s['country']} | {s['site_type']} | SHOWN {s['band']}\n{plain(s['description']) or plain(s['card']) or '(no text)'}\n" for s in part
        )
        text = PERIOD.replace("{K}", k).replace("{COUNT}", str(len(part))) + body
        (out / f"{k}.txt").write_text(text, encoding="utf-8", newline="\n")
        size["period"] += len(text)

    admin = {line.split("\t")[0]: line.split("\t")[1] for line in (geo / "admin1.txt").open(encoding="utf-8")}
    grid = defaultdict(list)
    for line in (geo / "cities500.txt").open(encoding="utf-8"):
        c = line.rstrip("\n").split("\t")
        if c[7] in ("PPLX", "PPLQ", "PPLW", "PPLH"):
            continue
        lat, lon = float(c[4]), float(c[5])
        grid[int(lat), int(lon)].append((lat, lon, c[1], admin.get(f"{c[8]}.{c[10]}", c[8]), int(c[14] or 0)))

    asked = [s for s in sites if ledger[s["site_id"]].get("location") not in ("owner", "fixed", "confirmed") and "lat" not in (s["field_evidence"] or {})]
    for i in range(POINT_PACKETS):
        part, k, body = asked[i::POINT_PACKETS], f"g{i + 1:02d}", []
        for s in part:
            a, b = s["lat"], s["lon"]
            near = [c for x in (-1, 0, 1) for y in (-1, 0, 1) for c in grid[int(a) + x, int(b) + y]]
            near.sort(key=lambda c: km(a, b, c[0], c[1]))
            shown = near[:2] + sorted((c for c in near[2:60] if c[4] >= 15000), key=lambda c: km(a, b, c[0], c[1]))[:1]
            where = "; ".join(f"{km(a, b, c[0], c[1]):.1f} km {side(c[0], c[1], a, b)} of {c[2]} ({c[3]})" for c in shown) or f"no town within 100 km ({a:.2f}, {b:.2f})"
            words = plain(s["description"]) or plain(s["card"])
            body.append(f"{s["site_id"][:8]} | {s['name']} | {s['site_type']} | {s['country']} | {' '.join(words.split()[:38])} | POINT: {where}")
        text = POINT.replace("{K}", k).replace("{COUNT}", str(len(part))) + "\n".join(body) + "\n"
        (out / f"{k}.txt").write_text(text, encoding="utf-8", newline="\n")
        size["point"] += len(text)
    print(len(dated), "periods,", len(asked), "points,", dict(size))


if __name__ == "__main__":
    main()
