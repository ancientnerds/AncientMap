"""Sites whose stored point is a modern settlement's point, and sites a register of place names puts elsewhere (goal rule 4).

    on_town.py --snapshot SNAPSHOT.jsonl --geonames allCountries.zip --out DIR   # DIR/ON_TOWN.jsonl, DIR/ELSEWHERE.jsonl

Reads the GeoNames dump (https://download.geonames.org/export/dump/, CC BY 4.0) offline, once, about two minutes.
ON_TOWN: a populated place that still exists lies within 300 m of the stored point. ELSEWHERE: a ruin, mound, castle or cave of
exactly the site's name (or one of its other names) lies 1.5 to 40 km from the stored point and none of that name nearer.
Neither is a finding: whether the site lies in that town, or which point is right, is what an agent reads the pages for.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path

GONE = {"PPLH", "PPLQ", "PPLW", "PPLCH"}  # historical, abandoned, destroyed places
OLD = {"ANS", "ARCH", "RUIN", "CSTL", "HSTS", "TMB", "MNMT", "CAVE", "PYR", "PYRS", "TMPL", "THTR", "AMTH", "FT", "MND", "TRIG", "RSTNQ", "PAL", "SHRN", "GRVE", "PPLH", "PPLQ", "PPLW"}  # fmt: skip
TOWN_KM, NEAR_KM, FAR_KM = 0.3, 1.5, 40.0


def key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.casefold())
    return re.sub(r"[^\w]", "", "".join(c for c in text if not unicodedata.combining(c)))


def km(a: float, b: float, c: float, d: float) -> float:
    x = math.radians(d - b) * math.cos(math.radians((a + c) / 2))
    return 6371.0 * math.hypot(x, math.radians(c - a))


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--snapshot", type=Path, required=True)
    ap.add_argument("--geonames", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    sites = [r for r in rows(a.snapshot) if r["lat"] is not None]
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)  # 0.02 degrees, the site's cell and its neighbours
    names: dict[str, set[int]] = defaultdict(set)
    for n, r in enumerate(sites):
        y, x = round(r["lat"] / 0.02), round(r["lon"] / 0.02)
        for dy in (-1, 0, 1):
            for dx in (-2, -1, 0, 1, 2):
                cells[y + dy, x + dx].append(n)
        for name in [r["name"], *(r.get("aliases") or [])]:
            if len(key(name)) >= 5:
                names[key(name)].add(n)
    towns: dict[int, list[dict]] = defaultdict(list)
    same: dict[int, list[dict]] = defaultdict(list)
    read = 0
    with zipfile.ZipFile(a.geonames) as z, z.open("allCountries.txt") as raw:
        for line in io.TextIOWrapper(raw, encoding="utf-8", newline="\n"):
            read += 1
            f = line.split("\t")
            cls, code = f[6], f[7]
            if cls == "P" and code not in GONE:
                lat, lon = float(f[4]), float(f[5])
                for n in cells.get((round(lat / 0.02), round(lon / 0.02)), ()):
                    d = km(sites[n]["lat"], sites[n]["lon"], lat, lon)
                    if d <= TOWN_KM:
                        towns[n].append({"name": f[1], "code": code, "population": int(f[14] or 0), "km": round(d, 3), "geoname": int(f[0])})
            if code in OLD or cls == "S":
                hit = {n for name in {f[1], f[2], *f[3].split(",")} for n in names.get(key(name), ())}
                lat, lon = float(f[4]), float(f[5])
                for n in hit:
                    d = km(sites[n]["lat"], sites[n]["lon"], lat, lon)
                    if d <= FAR_KM:
                        same[n].append({"name": f[1], "code": code, "km": round(d, 2), "lat": lat, "lon": lon, "geoname": int(f[0])})
    head = ("site_id", "name", "country", "site_type", "lat", "lon", "source_url")
    on = [{**{k: sites[n][k] for k in head}, "towns": sorted(t, key=lambda p: p["km"])} for n, t in sorted(towns.items())]
    off = [{**{k: sites[n][k] for k in head}, "places": sorted(p, key=lambda q: q["km"])} for n, p in sorted(same.items()) if min(q["km"] for q in p) > NEAR_KM]
    a.out.mkdir(parents=True, exist_ok=True)
    for name, made in (("ON_TOWN", on), ("ELSEWHERE", off)):
        (a.out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in made), encoding="utf-8", newline="\n")
    print(json.dumps({"sites": len(sites), "places_read": read, "on_a_town": len(on), "named_place_near": len(same) - len(off), "named_place_elsewhere": len(off)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
