"""Distances and directions a text or card states, measured against the stored point (goal rule 4, class "distance or direction wrong").

    distances.py --snapshot SNAPSHOT.jsonl --geonames allCountries.zip --out DIR     # DIR/DISTANCES.jsonl, prints the counts

Reads "3 km south of X", "north-west of X" and coordinates out of the live texts and cards, looks X up in the GeoNames dump (offline,
CC BY 4.0) and among our own sites, and measures. A claim that no place of that name near the site fits is a row with
"fits": false. It is no finding: the point may be wrong instead of the text, or X another place; an agent reads the pages for it.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from pathlib import Path

from on_town import key, km, rows

POINTS = {"north": 0, "northeast": 45, "east": 90, "southeast": 135, "south": 180, "southwest": 225, "west": 270, "northwest": 315}
DIR = r"(?:north|south)[- ]?(?:north|south)?[- ]?(?:east|west)(?:ern)?|north|south|east|west"
UNIT = {"km": 1.0, "kilometre": 1.0, "kilometer": 1.0, "mile": 1.609, "mi": 1.609, "m": 0.001, "metre": 0.001, "meter": 0.001}
NUMBER = r"(?P<n>\d+(?:,\d{3})*(?:\.\d+)?|half a|a|one|two|three|four|five|six|seven|eight|nine|ten)"
WORDS = {"half a": 0.5, "a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
HEAD = r"(?:the\s+)?(?:(?:modern|present-day|modern-day|nearby|current|old|ancient|small|centre|center)\s+)*(?:of\s+)?(?:(?:town|city|village|hamlet|municipality|settlement|port|capital|district|commune)(?:\s+(?:centre|center))?\s+(?:of\s+)?)?(?:the\s+)?"  # fmt: skip
PLACE = r"(?P<x>[^\W\d_a-z][\w'’\-]*(?:\s+(?:(?:de|del|di|da|do|la|le|el|al|of|the|sur|am|an|der|upon|on)\s+)*[^\W\d_a-z][\w'’\-]*){0,3})"
FAR = re.compile(rf"{NUMBER}[\s-]*(?P<u>kilomet(?:re|er)s?|km|miles?|mi|met(?:re|er)s?|m)\b(?:\s*\([^)]*\))?\s*(?:(?:to\s+the|due)\s+)?(?P<d>{DIR})?\s*(?:of|from|outside)\s+{HEAD}{PLACE}")
SIDE = re.compile(rf"\b(?P<d>{DIR})\s+of\s+{HEAD}{PLACE}")
DEGREES = re.compile(r"\d{1,3}\s*°\s*\d{0,2}|\b-?\d{1,2}\.\d{3,}\s*,\s*-?\d{1,3}\.\d{3,}")


def bearing(a: float, b: float, c: float, d: float) -> float:
    return math.degrees(math.atan2(math.radians(d - b) * math.cos(math.radians((a + c) / 2)), math.radians(c - a))) % 360


def claims(text: str) -> list[dict]:
    made = []
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", re.sub(r"\s*\[\d+\]", "", text)):
        taken = set()
        for m in [*FAR.finditer(sentence), *SIDE.finditer(sentence)]:
            if m.start("x") in taken:
                continue
            taken.add(m.start("x"))
            g = m.groupdict()
            side = re.sub(r"[- ]|ern$", "", g["d"] or "")
            if side and side not in POINTS:
                side = {"northnorth": "north", "southsouth": "south"}.get(side[:10], side[5:] if side[5:] in POINTS else "")
            far = None
            if g.get("n"):
                unit = g["u"].removesuffix("s") if g["u"] not in ("m",) else "m"
                far = (WORDS.get(g["n"]) or float(g["n"].replace(",", ""))) * UNIT[unit]
            made.append({"sentence": sentence, "place": g["x"], "km": far, "side": side or None})
    return made


def fits(claim: dict, d: float, angle: float, town: bool) -> bool:
    slack = 1.5 if town else 0.7
    if claim["km"] is not None and not (claim["km"] * 0.7 - slack <= d <= claim["km"] * 1.3 + slack):
        return False
    if claim["side"] and d > (1.5 if town else 0.3):
        off = abs((angle - POINTS[claim["side"]] + 180) % 360 - 180)
        if off > (70 if d > 3 else 90):
            return False
    return claim["km"] is not None or d <= 60


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--geonames", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    sites = {r["site_id"]: r for r in rows(a.snapshot) if r["lat"] is not None}
    asked, wanted, degrees = [], defaultdict(set), []
    for r in sites.values():
        for part in ("description", "card"):
            text = r.get(part) or ""
            if DEGREES.search(text):
                degrees.append({"site_id": r["site_id"], "part": part, "found": DEGREES.findall(text)})
            for c in claims(text):
                wanted[key(c["place"])].add(len(asked))
                asked.append({"site_id": r["site_id"], "name": r["name"], "country": r["country"], "part": part, **c, "near": []})

    def offer(names: set[str], lat: float, lon: float, what: str, town: bool, own: str | None = None) -> None:
        for n in {n for name in names for n in wanted.get(key(name), ())}:
            c = asked[n]
            s = sites[c["site_id"]]
            if own == c["site_id"]:
                continue
            d = km(lat, lon, s["lat"], s["lon"])
            if d <= max(60.0, 3 * (c["km"] or 0)):
                angle = bearing(lat, lon, s["lat"], s["lon"])
                c["near"].append({"what": what, "km": round(d, 2), "bearing": round(angle), "fits": fits(c, d, angle, town)})

    for r in sites.values():
        offer({r["name"], *(r.get("aliases") or [])}, r["lat"], r["lon"], f"our site {r['name']}", False, r["site_id"])
    with zipfile.ZipFile(a.geonames) as z, z.open("allCountries.txt") as raw:
        for line in io.TextIOWrapper(raw, encoding="utf-8", newline="\n"):
            f = line.split("\t")
            offer({f[1], f[2], *f[3].split(",")}, float(f[4]), float(f[5]), f"{f[1]} ({f[7]}, {f[14]})", f[6] in "PA")
    for c in asked:
        c["near"].sort(key=lambda p: (not p["fits"], p["km"]))
        c["fits"] = c["near"][0]["fits"] if c["near"] else None
        c["near"] = c["near"][:4]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "DISTANCES.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in asked), encoding="utf-8", newline="\n")
    (a.out / "DEGREES.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in degrees), encoding="utf-8", newline="\n")
    count = {str(w): sum(c["fits"] is w for c in asked) for w in (True, False, None)}
    print(json.dumps({"claims": len(asked), "sites": len({c["site_id"] for c in asked}), "fits": count, "with_coordinates_in_text": len(degrees)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
