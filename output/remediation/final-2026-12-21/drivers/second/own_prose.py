"""P10: what the pages cited by a site say in words about where it lies ("20 km au nord-ouest de Volubilis"), against the stored point.

    own_prose.py SNAPSHOT.jsonl GEONAMES_DIR OUT.jsonl

Check 5 (2026-12-24): Sidi Said's own source puts it 20 km from the city our point lies beside. The own text had been held against the
town list before (geo-1), the cited pages not. A statement counts when the sentence, or the one before it, names the site; the place is
looked up among the towns and our own sites within 150 km, and the statement is a suspect when no place of that name lies at that distance.
"""

import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
import web_store as WS  # noqa: E402

UNIT = r"(?:km|kilom[eèé]t\w*|quil[oô]met\w*|chilometr\w*|kilometr\w*|miles?|mi)\b"
SAID = re.compile(rf"(?<![\d.,])(\d{{1,3}}(?:[.,]\d+)?)\s*{UNIT}(?P<between>[^.;:()\d]{{0,60}}?)\b(?P<of>of|from|de|du|d['’]|da|di|del|von|vom|to)\s+(?:the\s+(?:town|city|village)\s+of\s+|la\s+ville\s+de\s+|la\s+ciudad\s+de\s+|the\s+)?(?P<place>(?:[A-ZÀ-ÞŠŽČĆĐİŞĞÇÖÜ][\w'’\-]+)(?:\s+(?:de|la|el|del|di|sur|le|les|al|and|of)?\s*[A-ZÀ-ÞŠŽČĆĐİŞĞÇÖÜ][\w'’\-]+){{0,2}})")
GENERIC = set("temple roman castle fort hill cave caves tomb tombs stone stones circle site archaeological ancient villa church tower wall walls bridge mound barrow cairn village town city north south east west great little saint santa castro monte tell park museum necropolis cemetery theatre archeological camp ring long king house ruins complex national dolmen menhir hillfort pyramid aqueduct mosaic baths amphitheatre standing chambered burial group valley river mount island".split())


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c)).replace("ı", "i").replace("’", "'")


def km(a, b, c, d):
    return math.hypot((d - b) * 111.32 * math.cos(math.radians((a + c) / 2)), (c - a) * 110.57)


def main():
    snapshot, geo, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    sites = [json.loads(line) for line in snapshot.open(encoding="utf-8")]
    places = defaultdict(list)
    for line in (geo / "cities500.txt").open(encoding="utf-8"):
        c = line.split("\t")
        for name in {fold(n) for n in (c[1], c[2], *c[3].split(",")) if len(n) > 2}:
            places[name].append((float(c[4]), float(c[5])))
    for s in sites:
        for name in {fold(n) for n in (s["name"], *(s["aliases"] if isinstance(s["aliases"], list) else [])) if n}:
            places[name].append((s["lat"], s["lon"]))
    store, count, rows = WS.StoreClient().store, Counter(), []
    for s in sites:
        tokens = {t for t in re.findall(r"\w{4,}", fold(s["name"]))} - GENERIC
        urls = [u for u in dict.fromkeys([s["source_url"], *(c.get("url") for c in s["citations"] or [])]) if u and "wikipedia.org" not in u and "wikidata.org" not in u]
        said = []
        for u in urls:
            page = store.load(u)
            if page is None or not tokens:
                continue
            source = WS.page_text(page.response().headers["Content-Type"], page.body)
            text = source.texts[0][1] if source.texts else ""
            if len(text) > 1_500_000:
                count["too long"] += 1
                continue
            for m in SAID.finditer(text):
                before = fold(text[max(0, m.start() - 260) : m.end() + 40])
                if not any(t in before for t in tokens):
                    continue
                n = float(m[1].replace(",", ".")) * (1.609 if re.match(r"\d[\d.,]*\s*mi", m[0]) else 1)
                name = m["place"]
                found = []
                while name and not found:
                    found = [km(s["lat"], s["lon"], *p) for p in places.get(fold(name), []) if km(s["lat"], s["lon"], *p) < 150]
                    name = " ".join(name.split()[:-1])
                if not found or n < 1.5:
                    continue
                count["statements"] += 1
                d = min(found, key=lambda x: abs(x - n))
                fits = abs(d - n) <= max(3.0, 0.4 * n)
                said.append((fits, round(n, 1), m["place"], round(d, 1), " ".join(text[max(0, m.start() - 140) : m.end() + 60].split()), u))
        if not said:
            continue
        count["sites"] += 1
        if any(x[0] for x in said) and sum(1 for x in said if not x[0]) <= sum(1 for x in said if x[0]):
            continue
        bad = [x for x in said if not x[0]]
        rows.append({"site_id": s["site_id"], "name": s["name"], "country": s["country"], "type": s["site_type"], "lat": s["lat"], "lon": s["lon"], "bad": bad[:3], "fits": len(said) - len(bad)})
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(dict(count), "suspects", len(rows))


if __name__ == "__main__":
    main()
