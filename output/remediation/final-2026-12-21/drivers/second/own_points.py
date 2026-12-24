"""P10, points on our own pages' sources: every coordinate a page cited by a site prints, against the stored point.

    own_points.py SNAPSHOT.jsonl OUT.jsonl [--fetch]

Check 5 (2026-12-24) found a site 5 km off the area its own cited law gives (Kuntur Amaya), and two whose cited source puts them 10 and
20 km away. `points-1` had held the points against Wikipedia, Wikidata and Commons only. This reads the pages the site itself cites (source
link and citations, no Wikipedia) from the page store and keeps every site for which such a page prints a point and none lies within 1 km.
Without --fetch only stored pages are read; the rest is counted.
"""

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402
from fields import grids  # noqa: E402

NUM = r"\d{1,3}(?:[.,]\d+)?"
DMS = re.compile(rf"(?<![\d.,])(-?{NUM})\s*[°º˚]\s*(?:({NUM})\s*['′’´‘]\s*)?(?:({NUM})\s*(?:[\"″”“]|['′’´]{{2}})\s*)?\s*(?:de\s+)?(?:(lat|long?|N|S|E|W|O|Nord|Sud|Sur|Norte|Este|Oeste|Est|Ouest|Ost|North|South|East|West)\w*)?", re.I)
LABEL = re.compile(r"lat(?:itude?|itud|\.)?[^\d\-−N S]{0,12}([\-−]?\d{1,2}[.,]\d{3,})\s*([NS])?.{0,40}?lon(?:gitude?|gitud|g|\.)?[^\d\-−]{0,12}([\-−]?\d{1,3}[.,]\d{3,})\s*([EWO])?", re.I | re.S)
PAIR = re.compile(r"(?<![\d.])([\-−]?\d{1,2}\.\d{4,})\s*[°]?\s*([NS])?\s*[,;/ ]\s*([\-−]?\d{1,3}\.\d{4,})\s*[°]?\s*([EWO])?")
SOUTH, WEST = {"s", "sud", "sur", "south"}, {"w", "west", "ouest", "oeste"}


def number(s):
    return float(s.replace("−", "-").replace(",", "."))


def km(a, b, c, d):
    return math.hypot((d - b) * 111.32 * math.cos(math.radians(a)), (c - a) * 110.57)


def degree(m):
    v = abs(number(m[1])) + (number(m[2]) / 60 if m[2] else 0) + (number(m[3]) / 3600 if m[3] else 0)
    return v, (m[4] or "").lower(), m[1].startswith("-")


def points(text, lat, lon):
    """Every pair the text prints. A missing or doubtful hemisphere takes the side of the stored point: this looks for distance, not for signs."""
    out = []
    found = [m for m in DMS.finditer(text) if m[2]]
    for one, two in zip(found, found[1:]):
        if two.start() - one.end() > 60:
            continue
        a, b = degree(one)[0], degree(two)[0]
        for x, y in ((a, b), (b, a)):
            if x <= 90 and y <= 180:
                out.append((math.copysign(x, lat), math.copysign(y, lon), text[one.start() : two.end()]))
    for m in [*LABEL.finditer(text), *PAIR.finditer(text)]:
        x, y = abs(number(m[1])), abs(number(m[3]))
        for u, v in ((x, y), (y, x)):
            if u <= 90 and v <= 180:
                out.append((math.copysign(u, lat), math.copysign(v, lon), m[0][:120]))
    out += [(a, b, f"grid reference, {step:.0f} m") for a, b, step in grids._osgb(text) if lat > 49 and -9 < lon < 2 and step <= 1000]
    return out


def main():
    snapshot, out = Path(sys.argv[1]), Path(sys.argv[2])
    client = WS.StoreClient()
    store = client.store
    count, rows = Counter(), []
    for line in snapshot.open(encoding="utf-8"):
        s = json.loads(line)
        urls = [u for u in dict.fromkeys([s["source_url"], *(c.get("url") for c in s["citations"] or [])]) if u and "wikipedia.org" not in u and "wikidata.org" not in u]
        near, seen = None, []
        for u in urls:
            page = store.load(u)
            if page is None:
                count["not stored"] += 1
                if "--fetch" not in sys.argv:
                    continue
                try:
                    answer = client.get(u, timeout=60)
                except Exception as e:  # a page that cannot be reached is counted, not read
                    count[type(e).__name__] += 1
                    continue
                if answer.status_code != 200:
                    count[answer.status_code] += 1
                    continue
                page = store.load(u)
                if page is None:
                    continue
            count["pages"] += 1
            try:
                source = WS.page_text(page.response().headers["Content-Type"], page.body)
                text = source.texts[0][1] if source.texts else ""
            except Exception as e:
                count["unreadable " + type(e).__name__] += 1
                continue
            for a, b, what in points(text, s["lat"], s["lon"]):
                d = km(s["lat"], s["lon"], a, b)
                seen.append((round(d, 2), round(a, 5), round(b, 5), " ".join(what.split())[:120], u))
        if not seen:
            continue
        count["sites with a printed point"] += 1
        seen.sort()
        if seen[0][0] > 1.0:
            rows.append({"site_id": s["site_id"], "name": s["name"], "country": s["country"], "type": s["site_type"], "lat": s["lat"], "lon": s["lon"], "nearest": seen[:3], "points": len(seen)})
    rows.sort(key=lambda r: r["nearest"][0][0])
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(dict(count), "suspects", len(rows))


if __name__ == "__main__":
    main()
