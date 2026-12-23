"""The point suspects of compare_points.py as packets, 60 sites a reader (P11, points).

    point_packets.py --far FAR.jsonl --run RUN --out HANDOFF_DIR --size 60      # answers: RUN/web/<packet>.jsonl in the form of a spot check

A far point counts when it belongs to the site itself (an article or item linked to it, UNESCO, Pleiades), at any distance, or when a register
has the very name within 15 km. Roads, walls and landscapes have no one point and are left out.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from on_town import rows  # noqa: E402

LONG = {"Road/avenue/trackway", "Wall", "Natural feature", "Geological interest", "Reservoir/aqueduct/canal", "Aqueduct", "Shipwreck"}
HEAD = """You are reader {packet} of a point check of a curated map of ancient sites (ancientnerds.com, never cite it). {n} sites. For each: our stored point, the points that lie within 1 km of
it (AGREE), and points printed elsewhere for the same site or the same name more than 1.5 km from ours (FAR, with the distance). Most are harmless: the far point is that of a modern
municipality, of another place of the same name, or simply a coarse one. But articles and Wikidata copy each other, so many points that agree may all be wrong together. You decide which
of OUR points are wrong. Work on this file and on web pages only; never grep or find over output/remediation, read no ledger or report. No WebSearch, no search page of any site.

How to work:
1. Read the file once. Settle what is plainly harmless from what is printed here.
2. For the rest open pages that say where the site lies (the FAR record's own page, the article in the country's language, a register, a museum, a paper), many in one call, at most 60 pages for the file:
     cd C:/PythonProjects/AncientMap; ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py batch <<'E'
     --url '<url>' --find '<words>' '<other words>' --max 700
     E
   Decide by what the pages say of the place ("on the hill north of the village", "2 km south-west of X", a grid reference, the point of a photograph), not by counting sources.
3. Write one JSON object a line, with one script FILE of your own under C:/tmp/new/, into {answers}
   {{"site_id": "<full id>", "aspect": "location", "claim": "<our point>", "result": "error"|"unclear"|"ok", "url": "<page>", "quote": "<its words, verbatim>",
     "detail": "<one sentence: why, and for an error the right point as decimal degrees with where it is printed>", "proposed": "<lat, lon as printed or converted, or empty>"}}
   one line for every site; for a harmless one "result": "ok" with url and quote empty and the reason in a few words.
- error: a page, quoted, shows that our point is not at the site (more than about 1 km off, for a large site outside it).
- unclear: good sources put the site at different places and none settles it.
Report at the end only: how many error, unclear, ok, and anything that stopped you.
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--far", type=Path, required=True)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=60)
    a = ap.parse_args()
    chosen = []
    for r in rows(a.far):
        if r["site_type"] in LONG:
            continue
        far = [p for p in r["far"] if re.search(r"wikipedia|^unesco$|^pleiades$", p["from"]) or (p["from"] == "wikidata" and "/wiki/" in p.get("url", "")) or p["km"] <= 15]
        if far:
            chosen.append({**r, "far": far})
    chosen.sort(key=lambda r: (r["country"] or "", r["lat"]))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.run / "web").mkdir(parents=True, exist_ok=True)
    made = []
    for k in range(0, len(chosen), a.size):
        packet, part = f"g{1 + k // a.size:02d}", chosen[k : k + a.size]
        text = [HEAD.format(packet=packet, n=len(part), answers=f"C:/PythonProjects/AncientMap/{(a.run / 'web' / packet).as_posix()}.jsonl")]
        for r in part:
            seen, far = set(), []
            for p in r["far"]:
                spot = (round(p["lat"], 2), round(p["lon"], 2))
                if spot in seen or len(far) >= 6:
                    continue
                seen.add(spot)
                same = sorted({q["from"] for q in r["far"] if (round(q["lat"], 2), round(q["lon"], 2)) == spot})
                far.append(f"  FAR {p['km']} km: {p['lat']:.5f}, {p['lon']:.5f} | {', '.join(same)} | {p['name']} {p.get('kind') or ''} | {p.get('url') or ''}")
            text.append(f"\n## {r['site_id']} | {r['name']} | {r['country']} | {r['site_type']} | OUR POINT {r['lat']:.5f}, {r['lon']:.5f}\n  AGREE: {', '.join(r['agree'][:7]) or 'none'}\n" + "\n".join(far))
        (a.out / f"{packet}.txt").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
        made.append([packet, len(part), sum(map(len, text))])
    print(json.dumps({"sites": len(chosen), "packets": made}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
